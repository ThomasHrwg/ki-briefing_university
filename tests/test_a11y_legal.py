"""Barrierefreiheit, einfache Sprache, KI-Kennzeichnung und Haftungshinweis."""
import re

import sqlalchemy as sa
from sqlalchemy import select

from conftest import csrf_from, make_source, make_story
from kibriefing.delivery import render_briefing, send_mail
from kibriefing.models import Subscriber, make_sessionmaker


def test_footer_disclaimer_and_a11y_controls(client):
    page = client.get("/").text
    assert "Claude, Anthropic" in page and "Ohne Gewähr" in page
    assert 'href="#main"' in page and 'id="main"' in page
    assert 'data-a11y="font-up"' in page and 'data-a11y="contrast"' in page
    assert 'href="/barrierefreiheit"' in page and 'href="/leichte-sprache"' in page
    assert 'name="easy_language"' in page
    # Kein Inline-Skript (CSP bleibt streng)
    assert not re.search(r"<script(?![^>]*\bsrc=)", page)


def test_accessibility_pages(client):
    r = client.get("/barrierefreiheit")
    assert r.status_code == 200 and "Schlichtungsverfahren" in r.text
    r = client.get("/leichte-sprache")
    assert r.status_code == 200 and "ein Mensch" in r.text
    assert client.get("/static/a11y.js").status_code == 200


def test_terms_contain_liability_and_ai_origin(client):
    text = client.get("/nutzungsbedingungen").text
    assert "Claude von Anthropic" in text and "Vorsatz und grobe Fahrlässigkeit" in text


def test_register_with_easy_language(client, db):
    page = client.get("/")
    data = {"csrf": csrf_from(page.text), "email": "e@hs.de", "areas": ["lehre"], "language": "de",
            "frequency": "daily", "send_hour": "7", "consent": "yes", "easy_language": "yes"}
    assert client.post("/register", data=data).status_code == 200
    assert db.scalar(select(Subscriber)).easy_language is True


def test_mail_shows_easy_version_and_disclaimer(db, settings):
    src = make_source(db)
    story = make_story(db, [src])
    story.summary_easy = "Ganz einfach erklärt."
    db.commit()
    sub = Subscriber(email="p@hs.de", areas=["leitung"], confirmed=True, send_hour=7, easy_language=True)
    db.add(sub)
    db.commit()
    _, text, html = render_briefing(settings, sub, [story])
    assert "Ganz einfach erklärt." in html and "Ganz einfach erklärt." in text
    assert "Claude, Anthropic" in html
    sub.easy_language = False
    _, text, html = render_briefing(settings, sub, [story])
    assert "Ganz einfach erklärt." not in html


def test_feed_marks_ai_content(client, db):
    src = make_source(db)
    story = make_story(db, [src])
    story.ai_generated = True
    db.commit()
    r = client.get("/feed.xml")
    assert "<category>ai-generated-summary</category>" in r.text


def test_mail_header_marks_ai(settings, monkeypatch):
    captured = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **k):
            pass

        def send_message(self, msg):
            captured["msg"] = msg

    monkeypatch.setattr("kibriefing.delivery.smtplib.SMTP", FakeSMTP)
    send_mail(settings, "x@hs.de", "Betreff", "Text")
    assert "reviewed by human" in captured["msg"]["X-AI-Generated"]


def test_migration_adds_new_columns(tmp_path):
    url = f"sqlite:///{tmp_path / 'alt.db'}"
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE subscribers (id INTEGER PRIMARY KEY, email VARCHAR(320))"))
        conn.execute(sa.text("INSERT INTO subscribers (id, email) VALUES (1, 'alt@hs.de')"))
    engine.dispose()
    make_sessionmaker(url)
    cols = {c["name"]: c for c in sa.inspect(sa.create_engine(url)).get_columns("subscribers")}
    assert "easy_language" in cols
    with sa.create_engine(url).connect() as conn:
        assert conn.execute(sa.text("SELECT easy_language FROM subscribers")).scalar() == 0
