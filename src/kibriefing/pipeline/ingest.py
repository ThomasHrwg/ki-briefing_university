"""Quellen laden, abrufen, Meldungen speichern und zu Stories bündeln."""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from pathlib import Path

import soupsieve
import yaml
from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from kibriefing.config import AREAS, Settings
from kibriefing.models import Item, Source, Story, utcnow
from kibriefing.security.safe_http import FetchError, safe_get, validate_url
from kibriefing.sources.adapters import RawItem, RobotsCache, parse_feed, parse_html_list

log = logging.getLogger(__name__)

VALID_KINDS = {"rss", "html"}
VALID_CATEGORIES = {"offiziell", "netzwerk", "wissenschaft", "preprint", "fachmedium", "anbieter"}


def load_sources_file(path: Path) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("sources", [])
    for entry in entries:
        validate_source_entry(entry)
    return entries


def validate_source_entry(entry: dict) -> None:
    for field in ("key", "name", "url", "kind", "category"):
        if not entry.get(field):
            raise ValueError(f"Quelle ohne Pflichtfeld '{field}': {entry}")
    if entry["kind"] not in VALID_KINDS:
        raise ValueError(f"Unbekannte Art '{entry['kind']}' bei {entry['key']}")
    if entry["category"] not in VALID_CATEGORIES:
        raise ValueError(f"Unbekannte Kategorie '{entry['category']}' bei {entry['key']}")
    unknown = set(entry.get("areas", [])) - set(AREAS)
    if unknown:
        raise ValueError(f"Unbekannte Bereiche {unknown} bei {entry['key']}")
    validate_url(entry["url"])
    selectors = entry.get("selectors") or {}
    if entry["kind"] == "html" and not selectors.get("item"):
        raise ValueError(f"HTML-Quelle {entry['key']} braucht selectors.item")
    for name, css in selectors.items():
        try:
            soupsieve.compile(css)
        except Exception as exc:  # noqa: BLE001 - soupsieve wirft eigene Fehlertypen
            raise ValueError(f"Ungültiger CSS-Selektor '{name}' bei {entry['key']}") from exc


def sync_sources(db: Session, entries: list[dict]) -> None:
    """Übernimmt die kuratierte Liste. Eigene Quellen der Hochschule und Abschaltungen bleiben erhalten.

    Kuratierte Quellen, die nicht mehr in der Liste stehen, werden stillgelegt (nicht gelöscht,
    damit bisherige Meldungen ihre Herkunft behalten)."""
    existing = {s.key: s for s in db.scalars(select(Source))}
    listed = {entry["key"] for entry in entries}
    for src in existing.values():
        if not src.custom and src.key not in listed:
            src.enabled, src.retired = False, True
    for entry in entries:
        src = existing.get(entry["key"])
        if src is None:
            src = Source(key=entry["key"], enabled=entry.get("enabled", True))
            db.add(src)
        elif src.custom:
            continue
        src.retired = False
        src.name = entry["name"]
        src.url = entry["url"]
        src.kind = entry["kind"]
        src.category = entry["category"]
        src.areas = list(entry.get("areas", []))
        src.selectors = dict(entry.get("selectors") or {})
        src.language = entry.get("language", "de")
        src.ai_focus = bool(entry.get("ai_focus", False))
    db.commit()


MAX_AGE_DAYS = 21


def keyword_matcher(keywords: str):
    """Baut aus der Stichwortliste eine Prüfung. Kurze Wörter (bis 3 Zeichen, z. B. KI, AI) nur als ganzes Wort."""
    words = [w.strip() for w in keywords.split(",") if w.strip()]
    if not words:
        return lambda _text: True
    parts = [rf"\b{re.escape(w)}\b" if len(w) <= 3 else rf"\b{re.escape(w)}" for w in words]
    short = re.compile("|".join(p for p, w in zip(parts, words, strict=True) if len(w) <= 3))
    long = re.compile("|".join(p for p, w in zip(parts, words, strict=True) if len(w) > 3), re.IGNORECASE)

    def matches(text: str) -> bool:
        # Kurze Abkürzungen nur in Großschreibung (KI, AI, LLM), sonst träfe "ai" auch "Mai"-Varianten u. Ä.
        return bool((short.pattern and short.search(text)) or (long.pattern and long.search(text)))

    return matches


def fetch_source(src: Source, settings: Settings, robots: RobotsCache) -> list[RawItem]:
    if not robots.allowed(src.url):
        raise FetchError("robots.txt verbietet den Abruf")
    result = safe_get(
        src.url,
        user_agent=settings.user_agent,
        timeout=settings.fetch_timeout_seconds,
        max_bytes=settings.fetch_max_bytes,
    )
    if src.kind == "rss":
        return parse_feed(result.body, result.url)
    return parse_html_list(result.body, result.url, src.selectors)


def ingest_all(db: Session, settings: Settings, fetcher=fetch_source) -> int:
    """Ruft alle aktiven Quellen ab. Fehler einer Quelle stoppen nie den ganzen Lauf."""
    robots = RobotsCache(settings.user_agent, settings.fetch_timeout_seconds)
    on_topic = keyword_matcher(settings.filter_keywords)
    new_count = 0
    for src in db.scalars(select(Source).where(Source.enabled.is_(True), Source.retired.is_(False))):
        try:
            raw_items = fetcher(src, settings, robots)
        except Exception as exc:  # noqa: BLE001 - eine kaputte Quelle darf die anderen nicht blockieren
            src.last_error = (str(exc) or type(exc).__name__)[:300]
            log.warning("Quelle %s: %s", src.key, exc)
            db.commit()
            continue
        known = set(db.scalars(select(Item.url).where(Item.source_id == src.id)))
        cutoff = utcnow() - timedelta(days=MAX_AGE_DAYS)
        added = 0
        for raw in raw_items:
            if raw.url in known or raw.published_at < cutoff:
                continue
            if not src.ai_focus and not on_topic(f"{raw.title} {raw.summary}"):
                continue  # kein KI-Bezug: gar nicht erst aufnehmen
            if added >= settings.max_new_per_source:
                break
            added += 1
            known.add(raw.url)
            db.add(
                Item(
                    source_id=src.id,
                    url=raw.url,
                    title=raw.title,
                    summary=raw.summary,
                    published_at=raw.published_at,
                )
            )
            new_count += 1
        src.last_ok_at = utcnow()
        src.last_error = None
        db.commit()
    return new_count


_NORMALIZE = re.compile(r"[^\w\s]", re.UNICODE)


def _norm(title: str) -> str:
    return " ".join(_NORMALIZE.sub(" ", title.lower()).split())


def cluster_items(db: Session, settings: Settings) -> int:
    """Ordnet neue Meldungen bestehenden Stories zu oder legt neue an. Gibt die Zahl neuer Stories zurück."""
    window_start = utcnow() - timedelta(hours=settings.cluster_window_hours)
    recent_stories = list(db.scalars(select(Story).where(Story.created_at >= window_start)))
    candidates: list[tuple[Story, str]] = [
        (story, _norm(item.title)) for story in recent_stories for item in story.items
    ]
    new_stories = 0
    for item in db.scalars(select(Item).where(Item.story_id.is_(None)).order_by(Item.published_at)):
        title = _norm(item.title)
        best: Story | None = None
        best_score = 0.0
        for story, other in candidates:
            # token_sort_ratio statt token_set_ratio: Teilmengen ("KI" vs. "KI-Gesetz beschlossen") sollen nicht passen.
            score = fuzz.token_sort_ratio(title, other)
            if score >= settings.cluster_similarity and score > best_score:
                best, best_score = story, score
        if best is None:
            best = Story(language=item.source.language, areas=list(item.source.areas))
            db.add(best)
            db.flush()
            new_stories += 1
        elif best.status == "neu":
            # Bereiche nur vor der Freigabe erweitern; freigegebene Stories ändert nur die Redaktion.
            best.areas = sorted(set(best.areas) | set(item.source.areas))
        item.story_id = best.id
        candidates.append((best, title))
    db.commit()
    return new_stories
