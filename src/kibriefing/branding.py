"""Logo und Hausfarbe der Hochschule. Farben werden automatisch auf ausreichenden Kontrast (WCAG AA) gebracht."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_COLOR = "#4f46e5"
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LOGO_BYTES = 300_000
# Nur Rasterformate: SVG kann Skripte enthalten und wird in vielen Mailprogrammen nicht angezeigt.
LOGO_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}

# Bereichs-Emojis (abschaltbar pro Person)
AREA_EMOJI = {
    "leitung": "🏛️",
    "lehre": "🎓",
    "studierende": "🧑‍🎓",
    "recht": "⚖️",
    "it_datenschutz": "🔐",
    "didaktik": "🧩",
    "forschung_transfer": "🔬",
}
RELEVANCE_EMOJI = {"hoch": "🔴", "mittel": "🟠", "niedrig": "🟢"}
# Farben der Relevanz-Tags: Text/Hintergrund mit Kontrast >= 4,5:1 (geprüft in den Tests)
RELEVANCE_COLORS = {
    "hoch": ("#9b1c1c", "#fde8e8"),
    "mittel": ("#8a3c00", "#fff1d6"),
    "niedrig": ("#14532d", "#e3f5e8"),
}
UNCONFIRMED_COLORS = ("#7a3300", "#fffbeb", "#d97706")  # Text, Hintergrund, gestrichelter Rahmen
CONFIRMED_COLORS = ("#14532d", "#ffffff")
AREA_COLORS = ("#374151", "#eef0f4")
HIGHLIGHT = "#f4d06f"  # Akzent im dunklen Kopfbereich


def _channel(c: int) -> float:
    v = c / 255
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def luminance(color: str) -> float:
    r, g, b = (_channel(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _mix(color: str, other: str, share: float) -> str:
    """Mischt `share` Anteile von `other` in `color`."""
    ca, cb = _rgb(color), _rgb(other)
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(ca, cb, strict=True))


def accessible_on_white(color: str, minimum: float = 4.5) -> str:
    """Dunkelt eine Farbe so lange ab, bis sie auf Weiß lesbar ist (Text, Links, Buttons)."""
    share = 0.0
    result = color
    while contrast(result, "#ffffff") < minimum and share < 1:
        share += 0.05
        result = _mix(color, "#000000", share)
    return result


@dataclass(frozen=True)
class Brand:
    primary: str  # lesbar auf Weiß
    ink: str  # Textfarbe auf primary
    soft: str  # heller Hintergrund
    dark: str  # dunkler Hintergrund für den Kopfbereich der Startseite (weiße Schrift)
    has_logo: bool


def normalize_color(value: str) -> str:
    value = (value or "").strip()
    return value.lower() if HEX_RE.match(value) else DEFAULT_COLOR


def logo_type(data: bytes) -> str | None:
    for magic, mime in LOGO_TYPES.items():
        if data.startswith(magic):
            return mime
    return None


def read_logo(path: str) -> tuple[bytes, str] | None:
    """Liest das Logo, wenn es ein gültiges PNG/JPEG unter der Größengrenze ist, sonst None."""
    if not path:
        return None
    p = Path(path)
    try:
        if not p.is_file() or p.stat().st_size > MAX_LOGO_BYTES:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    mime = logo_type(data)
    return (data, mime) if mime else None


@lru_cache(maxsize=8)
def make_brand(color: str, logo_file: str) -> Brand:
    base = normalize_color(color)
    primary = accessible_on_white(base)
    soft = _mix(primary, "#ffffff", 0.92)
    share = 0.0
    # Auch auf dem hellen Hintergrund (Übersicht, Hinweise) muss die Hausfarbe lesbar sein.
    while contrast(primary, soft) < 4.5 and share < 1:
        share += 0.05
        primary = _mix(accessible_on_white(base), "#000000", share)
    dark, share = base, 0.0
    while contrast(dark, "#ffffff") < 10 and share < 1:
        share += 0.05
        dark = _mix(base, "#0b0f19", share)
    return Brand(primary=primary, ink="#ffffff", soft=soft, dark=dark, has_logo=read_logo(logo_file) is not None)


def brand_css(brand: Brand) -> str:
    # Nur geprüfte Hex-Werte, daher keine Injektion möglich.
    return (f":root{{--accent:{brand.primary};--accent-ink:{brand.ink};--accent-soft:{brand.soft};"
            f"--hero-bg:{brand.dark};}}\n")


def brand_version(color: str, logo_file: str) -> str:
    """Kurzer Fingerabdruck von Farbe und Logo. Hängt an den URLs, damit Browser Änderungen sofort sehen."""
    import hashlib
    from pathlib import Path

    stamp = ""
    if logo_file:
        try:
            st = Path(logo_file).stat()
            stamp = f"{st.st_mtime_ns}:{st.st_size}"
        except OSError:
            stamp = "missing"
    return hashlib.sha256(f"{color}|{logo_file}|{stamp}".encode()).hexdigest()[:10]
