"""Adapter für Quellen: RSS/Atom-Feeds und News-Listen auf HTML-Seiten.

Alle Inhalte fremder Seiten gelten als nicht vertrauenswürdig: HTML wird zu reinem Text bereinigt,
Links werden nur übernommen, wenn sie http(s) sind.
"""

from __future__ import annotations

import calendar
import re
import urllib.robotparser
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import feedparser
import nh3
from bs4 import BeautifulSoup

from kibriefing.security.safe_http import FetchError, UnsafeURLError, safe_get

MAX_TITLE = 300
MAX_SUMMARY = 1500


@dataclass
class RawItem:
    url: str
    title: str
    summary: str
    published_at: datetime


def clean_text(value: str | None, limit: int) -> str:
    """Entfernt sämtliches HTML und normalisiert Leerraum."""
    if not value:
        return ""
    text = nh3.clean(value, tags=set(), attributes={})
    text = BeautifulSoup(text, "html.parser").get_text(" ")
    text = " ".join(text.split())
    return text[:limit]


def safe_link(base: str, href: str | None) -> str | None:
    if not href:
        return None
    url = urljoin(base, href.strip())
    if urlsplit(url).scheme not in {"http", "https"}:
        return None
    return url[:1000]


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            for fmt in ("%d.%m.%Y", "%d.%m.%y"):
                try:
                    dt = datetime.strptime(value, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


_MONTHS = {
    "jan": 1, "januar": 1, "january": 1, "feb": 2, "februar": 2, "february": 2, "mär": 3, "märz": 3, "mar": 3,
    "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6, "juni": 6, "june": 6, "jul": 7, "juli": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dez": 12, "dezember": 12, "dec": 12, "december": 12,
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_PATTERNS = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})\b"), ("d", "m", "y")),
    (re.compile(rf"\b(\d{{1,2}})\.?\s+({_MONTH_RE})\.?\s+(\d{{4}})\b", re.I), ("d", "M", "y")),
    (re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I), ("M", "d", "y")),
)


def date_in_text(text: str) -> tuple[datetime, str] | None:
    """Sucht das letzte Datum in einem Text (deutsch/englisch). Gibt Datum und Fundstelle zurück."""
    found: list[tuple[int, datetime, str]] = []
    for pattern, order in _DATE_PATTERNS:
        for m in pattern.finditer(text[:600]):
            parts = dict(zip(order, m.groups(), strict=True))
            try:
                month = _MONTHS[parts["M"].lower()] if "M" in parts else int(parts["m"])
                dt = datetime(int(parts["y"]), month, int(parts["d"]), tzinfo=UTC)
            except (KeyError, ValueError):
                continue
            if 1990 <= dt.year <= 2100:
                found.append((m.end(), dt, m.group(0)))
    if not found:
        return None
    _, dt, raw = max(found, key=lambda f: f[0])
    return dt, raw


def _strip_trailing_date(title: str, raw: str) -> str:
    """Entfernt ein angehängtes Datum aus Link-Texten wie "Titel ... 1 July 2026"."""
    if title.endswith(raw) and len(title) - len(raw) >= 20:
        return title[: -len(raw)].rstrip(" ,-|·–")
    return title


def parse_feed(body: bytes, base_url: str) -> list[RawItem]:
    parsed = feedparser.parse(body)
    items: list[RawItem] = []
    now = datetime.now(UTC)
    for entry in parsed.entries:
        link = safe_link(base_url, entry.get("link"))
        title = clean_text(entry.get("title"), MAX_TITLE)
        if not link or not title:
            continue
        published = None
        struct = entry.get("published_parsed") or entry.get("updated_parsed")
        if struct:
            published = datetime.fromtimestamp(calendar.timegm(struct), tz=UTC)
        items.append(
            RawItem(
                url=link,
                title=title,
                summary=clean_text(entry.get("summary"), MAX_SUMMARY),
                published_at=min(published or now, now),
            )
        )
    return items


_SKIP_CONTAINERS = ("nav", "header", "footer", "aside", "script", "style", "form", "noscript")


def _same_site(a: str, b: str) -> bool:
    ha, hb = urlsplit(a).hostname or "", urlsplit(b).hostname or ""
    return ha.removeprefix("www.") == hb.removeprefix("www.")


def auto_detect_items(soup: BeautifulSoup, base_url: str, limit: int = 30) -> list[RawItem]:
    """Findet Meldungen ohne Selektoren: Links mit aussagekräftigem Text im Hauptbereich derselben Website.

    Navigation, Kopf- und Fußzeile werden ignoriert. Die Redaktion sortiert Unpassendes aus.
    """
    for tag in soup.find_all(_SKIP_CONTAINERS):
        tag.decompose()
    root = soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    now = datetime.now(UTC)
    base_path = urlsplit(base_url).path.rstrip("/")
    seen: set[str] = set()
    items: list[RawItem] = []
    for a in root.find_all("a", href=True):
        link = safe_link(base_url, a.get("href"))
        title = clean_text(a.get_text(" "), MAX_TITLE)
        if not link or link in seen or not 25 <= len(title) <= 250 or not _same_site(link, base_url):
            continue
        path = urlsplit(link).path.rstrip("/")
        if path in ("", base_path) or "page=" in link or "/tag/" in path or "/kategorie/" in path:
            continue
        seen.add(link)
        published = None
        parent = a
        for _ in range(4):
            parent = parent.parent
            if parent is None:
                break
            time_node = parent.find("time")
            if time_node is not None:
                published = _parse_date(time_node.get("datetime") or time_node.get_text(" "))
                break
        if published is None:
            # Kein <time>-Element: Datum im Link-Text oder direkt daneben suchen (aussortieren alter Meldungen)
            # Umgebung nur nutzen, wenn sie zu genau dieser Meldung gehört (nicht ein Container mit vielen Links)
            own_block = a.parent is not None and len(a.parent.find_all("a", href=True)) <= 2
            hit = date_in_text(title) or (date_in_text(clean_text(a.parent.get_text(" "), 600)) if own_block else None)
            if hit:
                published = hit[0]
                title = _strip_trailing_date(title, hit[1])
        items.append(RawItem(url=link, title=title, summary="", published_at=min(published or now, now)))
        if len(items) >= limit:
            break
    return items


def parse_html_list(body: bytes, base_url: str, selectors: dict) -> list[RawItem]:
    """Liest eine News-Liste. selectors: item (Pflicht), title, link, date, summary (CSS-Selektoren).

    item: "auto" oder Selektoren, die nichts finden -> automatische Erkennung.
    """
    item_sel = selectors.get("item")
    if not item_sel:
        raise ValueError("HTML-Quelle braucht mindestens den Selektor 'item'")
    soup = BeautifulSoup(body, "html.parser")
    if item_sel == "auto":
        return auto_detect_items(soup, base_url)
    now = datetime.now(UTC)
    items: list[RawItem] = []
    for node in soup.select(item_sel)[:50]:
        title_node = node.select_one(selectors["title"]) if selectors.get("title") else node
        link_node = node.select_one(selectors.get("link", "a")) if node.name != "a" else node
        if title_node is None or link_node is None:
            continue
        link = safe_link(base_url, link_node.get("href"))
        title = clean_text(title_node.get_text(" "), MAX_TITLE)
        if not link or not title:
            continue
        published = None
        if selectors.get("date"):
            date_node = node.select_one(selectors["date"])
            if date_node is not None:
                published = _parse_date(date_node.get("datetime") or date_node.get_text(" "))
                if published is None:
                    hit = date_in_text(clean_text(date_node.get_text(" "), 200))
                    published = hit[0] if hit else None
        if published is None:
            hit = date_in_text(clean_text(node.get_text(" "), 600))
            published = hit[0] if hit else None
        summary = ""
        if selectors.get("summary"):
            summary_node = node.select_one(selectors["summary"])
            if summary_node is not None:
                summary = clean_text(summary_node.get_text(" "), MAX_SUMMARY)
        items.append(RawItem(url=link, title=title, summary=summary, published_at=min(published or now, now)))
    if not items:
        return auto_detect_items(BeautifulSoup(body, "html.parser"), base_url)
    return items


class RobotsCache:
    """Respektiert robots.txt. Ist robots.txt nicht abrufbar, wird der Abruf erlaubt (übliche Praxis)."""

    def __init__(self, user_agent: str, timeout: float) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._cache:
            parser: urllib.robotparser.RobotFileParser | None = urllib.robotparser.RobotFileParser()
            try:
                result = safe_get(
                    origin + "/robots.txt", user_agent=self.user_agent, timeout=self.timeout, max_bytes=500_000
                )
                parser.parse(result.body.decode("utf-8", "replace").splitlines())
            except FetchError as exc:
                if exc.status in (401, 403):
                    # RFC 9309: Zugriff auf robots.txt verweigert -> alles gesperrt
                    parser = urllib.robotparser.RobotFileParser()
                    parser.disallow_all = True
                else:
                    parser = None
            except UnsafeURLError:
                parser = None
            self._cache[origin] = parser
        parser = self._cache[origin]
        return True if parser is None else parser.can_fetch(self.user_agent, url)
