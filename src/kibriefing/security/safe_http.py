"""Sicherer Abruf fremder Webseiten.

Schützt vor Server-Side Request Forgery (SSRF): Eine eingetragene Quelle darf nie auf interne Systeme
der Hochschule zeigen. Dazu wird jeder Hostname selbst aufgelöst, jede Zieladresse geprüft und die
Verbindung genau zu der geprüften IP aufgebaut (kein zweites DNS-Lookup, damit kein DNS-Rebinding).
Weiterleitungen werden einzeln verfolgt und erneut geprüft. Antwortgröße und Zeit sind begrenzt.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {None, 80, 443}
MAX_REDIRECTS = 4
INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home.arpa")


class UnsafeURLError(ValueError):
    """Die Adresse ist nicht erlaubt (Schema, Port oder Ziel im internen Netz)."""


class FetchError(RuntimeError):
    """Abruf fehlgeschlagen (Netzwerk, Status, Größe)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def validate_url(url: str) -> tuple[str, str, int | None]:
    """Prüft Schema, Host und Port. Gibt (scheme, host, port) zurück."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError(f"Ungültige URL: {url!r}") from exc
    if parts.scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError("Nur http und https sind erlaubt")
    if not parts.hostname:
        raise UnsafeURLError("URL ohne Host")
    if parts.username or parts.password:
        raise UnsafeURLError("Zugangsdaten in URLs sind nicht erlaubt")
    if port not in ALLOWED_PORTS:
        raise UnsafeURLError("Nur die Standard-Ports 80 und 443 sind erlaubt")
    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(INTERNAL_SUFFIXES) or "." not in host and ":" not in host:
        raise UnsafeURLError("Interne Hostnamen sind nicht erlaubt")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and not _is_public(literal):
        raise UnsafeURLError("Ziel liegt in einem internen oder reservierten Netz")
    return parts.scheme, host, port


def resolve_public_ip(host: str) -> str:
    """Löst den Host auf und gibt eine öffentliche IP zurück. Wirft, wenn irgendeine Adresse intern ist."""
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_public(literal):
            raise UnsafeURLError("Ziel liegt in einem internen oder reservierten Netz")
        return str(literal)
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f"Host nicht auflösbar: {host}") from exc
    ips = {ipaddress.ip_address(info[4][0]) for info in infos}
    if not ips:
        raise FetchError(f"Host nicht auflösbar: {host}")
    # Alle Adressen müssen öffentlich sein, sonst könnte ein Angreifer eine interne untermischen.
    if not all(_is_public(ip) for ip in ips):
        raise UnsafeURLError("Ziel liegt in einem internen oder reservierten Netz")
    return str(sorted(ips, key=lambda i: i.version)[0])  # IPv4 bevorzugen


def _pinned_request(client: httpx.Client, url: str, user_agent: str, max_bytes: int) -> httpx.Response:
    scheme, host, port = validate_url(url)
    ip = resolve_public_ip(host)
    parts = urlsplit(url)
    ip_host = f"[{ip}]" if ":" in ip else ip
    netloc = ip_host if port is None else f"{ip_host}:{port}"
    pinned = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
    host_header = host if port is None else f"{host}:{port}"
    request = client.build_request(
        "GET",
        pinned,
        headers={"Host": host_header, "User-Agent": user_agent, "Accept": "*/*"},
        # TLS-Zertifikat wird gegen den echten Hostnamen geprüft, nicht gegen die IP.
        extensions={"sni_hostname": host},
    )
    response = client.send(request, stream=True)
    try:
        if response.is_redirect:
            response.read()
            return response
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > max_bytes:
                raise FetchError(f"Antwort größer als {max_bytes} Bytes")
            chunks.append(chunk)
        response._content = b"".join(chunks)  # noqa: SLF001 - Inhalt für .content bereitstellen
        return response
    finally:
        response.close()


def safe_get(
    url: str,
    *,
    user_agent: str,
    timeout: float = 15.0,
    max_bytes: int = 3_000_000,
    transport: httpx.BaseTransport | None = None,
) -> FetchResult:
    """GET mit SSRF-Schutz, Weiterleitungsprüfung, Größen- und Zeitlimit."""
    current = url
    # trust_env=False: keine Proxy-Variablen, damit die geprüfte IP wirklich das Ziel ist.
    with httpx.Client(
        timeout=timeout, follow_redirects=False, trust_env=False, transport=transport, verify=True
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                response = _pinned_request(client, current, user_agent, max_bytes)
            except httpx.HTTPError as exc:
                raise FetchError(f"Abruf fehlgeschlagen: {type(exc).__name__}") from exc
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise FetchError("Weiterleitung ohne Ziel")
                current = urljoin(current, location)
                continue
            if response.status_code >= 400:
                raise FetchError(f"HTTP-Status {response.status_code}", status=response.status_code)
            return FetchResult(
                url=current,
                status=response.status_code,
                content_type=response.headers.get("content-type", ""),
                body=response.content,
            )
    raise FetchError("Zu viele Weiterleitungen")
