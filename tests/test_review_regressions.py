"""Tests zu Funden aus dem eigenen Review-Durchlauf."""
import json

import httpx
import pytest
from sqlalchemy import select

from conftest import csrf_from, make_source, make_story
from kibriefing.delivery import render_briefing
from kibriefing.models import Item, Story, Subscriber, utcnow
from kibriefing.pipeline.ingest import cluster_items, ingest_all, validate_source_entry
from kibriefing.pipeline.llm import draft_story
from kibriefing.security import safe_http
from kibriefing.sources.adapters import RawItem, RobotsCache


def test_fallback_with_very_short_title(db, settings):
    src = make_source(db)
    story = Story(areas=["leitung"])
    db.add(story)
    db.flush()
    db.add(Item(source_id=src.id, url="https://s1/en", title="EN", story_id=story.id))
    db.commit()
    draft_story(story, settings, None)
    assert story.headline == "Meldung von Quelle 1"


class Broken:
    def __init__(self, exc):
        self.exc = exc

    def complete_json(self, system, user):
        raise self.exc


@pytest.mark.parametrize("exc", [TypeError("null content"), IndexError("no choices"), RuntimeError("x")])
def test_any_llm_error_falls_back(db, settings, exc):
    src = make_source(db)
    story = Story(areas=["leitung"])
    db.add(story)
    db.flush()
    db.add(Item(source_id=src.id, url="https://s1/a", title="Titel der Meldung", story_id=story.id))
    db.commit()
    draft_story(story, settings, Broken(exc))
    assert story.headline == "Titel der Meldung" and not story.ai_generated


def test_bad_selector_rejected_and_isolated(db, settings):
    with pytest.raises(ValueError):
        validate_source_entry({"key": "x", "name": "x", "url": "https://ex.org", "kind": "html",
                               "category": "fachmedium", "selectors": {"item": "div["}})
    make_source(db, "s1")
    make_source(db, "s2")

    def fetcher(src, *_):
        if src.key == "s1":
            raise Exception("SelectorSyntaxError")  # noqa: TRY002
        return [RawItem("https://s2/x", "Titel", "", utcnow())]

    assert ingest_all(db, settings, fetcher=fetcher) == 1


def test_plaintext_mail_not_html_escaped(db, settings):
    src = make_source(db)
    story = make_story(db, [src], headline='Tom\'s "KI" & mehr')
    story.items[0].url = "https://x.de/a?id=1&lang=de"
    db.commit()
    sub = Subscriber(email="p@hs.de", areas=["leitung"], confirmed=True)
    db.add(sub)
    db.commit()
    _, text, html = render_briefing(settings, sub, [story])
    assert "https://x.de/a?id=1&lang=de" in text and 'Tom\'s "KI" & mehr' in text
    assert "&amp;" in html


def test_approved_story_areas_not_widened(db, settings):
    s1 = make_source(db, "s1", areas=("lehre",))
    s2 = make_source(db, "s2", areas=("recht",))
    story = make_story(db, [s1], title="Neue Leitlinie zu KI in Prüfungen veröffentlicht", areas=("lehre",))
    db.add(Item(source_id=s2.id, url="https://s2/x", title="Neue Leitlinie zu KI in Prüfungen veröffentlicht"))
    db.commit()
    cluster_items(db, settings)
    db.refresh(story)
    assert story.areas == ["lehre"] and story.confirmed


def test_pending_signup_settings_not_overwritten(client, outbox, db):
    def reg(areas):
        page = client.get("/")
        return client.post("/register", data={"csrf": csrf_from(page.text), "email": "a@hs.de", "areas": areas,
                                              "language": "de", "frequency": "daily", "send_hour": "7",
                                              "consent": "yes"})
    reg(["lehre"])
    reg(["recht"])
    sub = db.scalar(select(Subscriber))
    assert sub.areas == ["lehre"] and len(outbox) == 2
    assert "48 Stunden" in outbox[0]["text"]


def test_robots_403_disallows(monkeypatch):
    monkeypatch.setattr(safe_http.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    real = safe_http.safe_get

    def fake_get(url, **kw):
        return real(url, **kw, transport=httpx.MockTransport(lambda r: httpx.Response(403)))

    monkeypatch.setattr("kibriefing.sources.adapters.safe_get", fake_get)
    assert RobotsCache("ua", 5).allowed("https://news.example.org/list") is False


def test_feed_strips_xml_control_chars(client, db):
    src = make_source(db)
    make_story(db, [src], headline="Kaputt\x08er Titel")
    r = client.get("/feed.xml")
    assert "\x08" not in r.text and "Kaputter Titel" in r.text
    import xml.etree.ElementTree as ET  # noqa: S405 - eigener, vertrauenswürdiger Inhalt im Test
    ET.fromstring(r.content)  # noqa: S314


def test_llm_payload_json(db, settings):
    from kibriefing.pipeline.llm import build_messages
    src = make_source(db)
    story = make_story(db, [src], status="neu")
    _, user = build_messages(story, settings)
    assert json.loads(user.split("\n")[1])["quellen"][0]["quelle"] == "Quelle 1"
