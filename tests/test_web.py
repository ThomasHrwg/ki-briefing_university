import re
from datetime import timedelta

from sqlalchemy import select

from conftest import csrf_from, make_source, make_story
from kibriefing.models import Bookmark, Feedback, Subscriber, utcnow


def _register(client, email="a@hs.de", areas=("lehre",), consent="yes"):
    page = client.get("/")
    data = {"csrf": csrf_from(page.text), "email": email, "areas": list(areas), "language": "de",
            "frequency": "daily", "send_hour": "7", "consent": consent}
    return client.post("/register", data=data)


def _confirm(client, outbox):
    link = re.search(r"(http://testserver/confirm\?token=\S+)", outbox[-1]["text"]).group(1)
    page = client.get(link.replace("http://testserver", ""))
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    r = client.post("/confirm", data={"csrf": csrf_from(page.text), "token": token}, follow_redirects=False)
    return r.headers["location"].split("?")[0]


def test_security_headers(client):
    r = client.get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "server" not in {k.lower() for k in r.headers if k.lower() == "x-powered-by"}


def test_register_requires_csrf(client):
    r = client.post("/register", data={"email": "a@hs.de", "areas": ["lehre"], "consent": "yes"})
    assert r.status_code == 403


def test_register_requires_consent_and_area(client, outbox):
    assert _register(client, consent="").status_code == 400
    assert _register(client, areas=()).status_code == 400
    assert _register(client, email="kaputt").status_code == 400
    assert outbox == []


def test_full_subscription_flow(client, outbox, db):
    r = _register(client)
    assert r.status_code == 200 and len(outbox) == 1
    sub = db.scalar(select(Subscriber))
    assert not sub.confirmed and sub.confirm_token_hash and "token" not in sub.confirm_token_hash
    # GET auf den Link bestätigt noch nicht (Schutz vor Link-Scannern)
    link = re.search(r"(/confirm\?token=\S+)", outbox[0]["text"]).group(1)
    client.get(link)
    db.refresh(sub)
    assert not sub.confirmed
    manage = _confirm(client, outbox)
    db.refresh(sub)
    assert sub.confirmed and sub.consent_at and sub.confirm_token_hash is None
    page = client.get(manage)
    assert page.status_code == 200 and "a@hs.de" in page.text
    assert page.headers["cache-control"] == "no-store"
    # Einstellungen ändern
    r = client.post(manage, data={"csrf": csrf_from(page.text), "areas": ["recht", "lehre"], "language": "en",
                                  "frequency": "weekly", "send_hour": "9"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(sub)
    assert sub.areas == ["recht", "lehre"] and sub.language == "en" and sub.send_hour == 9
    # Export
    export = client.get(manage + "/export").json()
    assert export["email"] == "a@hs.de"
    # Löschen
    page = client.get(manage)
    r = client.post(manage + "/delete", data={"csrf": csrf_from(page.text)})
    assert r.status_code == 200
    db.expire_all()
    assert db.scalar(select(Subscriber)) is None
    assert client.get(manage).status_code == 404


def test_confirm_link_single_use_and_expiry(client, outbox, db):
    _register(client)
    _confirm(client, outbox)
    link = re.search(r"(/confirm\?token=\S+)", outbox[0]["text"]).group(1)
    assert client.get(link).status_code == 400
    _register(client, email="b@hs.de")
    sub = db.scalar(select(Subscriber).where(Subscriber.email == "b@hs.de"))
    sub.confirm_token_expires = utcnow() - timedelta(minutes=1)
    db.commit()
    link = re.search(r"(/confirm\?token=\S+)", outbox[-1]["text"]).group(1)
    assert client.get(link).status_code == 400


def test_no_enumeration_of_existing_subscribers(client, outbox):
    _register(client)
    _confirm(client, outbox)
    first = _register(client)
    assert first.status_code == 200
    assert len(outbox) == 1  # keine neue Mail an bestätigte Adresse, aber gleiche Antwort
    assert "Fast geschafft" in first.text


def test_rate_limit(client, settings):
    for _ in range(settings.register_rate_per_hour):
        _register(client, email="x@hs.de")
    assert _register(client, email="x@hs.de").status_code == 429


def test_manage_token_tampering(client, outbox, db):
    _register(client)
    manage = _confirm(client, outbox)
    assert client.get(manage + "x").status_code == 404
    sub = db.scalar(select(Subscriber))
    sub.manage_nonce = "neu"
    db.commit()
    assert client.get(manage).status_code == 404


def test_feedback_and_bookmark(client, outbox, db):
    src = make_source(db)
    story = make_story(db, [src])
    _register(client)
    manage = _confirm(client, outbox)
    page = client.get(manage)
    csrf = csrf_from(page.text)
    client.post(f"{manage}/story/{story.id}", data={"csrf": csrf, "action": "up"})
    client.post(f"{manage}/story/{story.id}", data={"csrf": csrf, "action": "down"})
    client.post(f"{manage}/story/{story.id}", data={"csrf": csrf, "action": "bookmark"})
    assert [f.value for f in db.scalars(select(Feedback))] == [-1]
    assert db.scalar(select(Bookmark)) is not None
    unapproved = make_story(db, [src], title="Entwurf", status="neu")
    assert client.post(f"{manage}/story/{unapproved.id}", data={"csrf": csrf, "action": "up"}).status_code == 404


def _login(client, password="ein-sicheres-passwort"):
    page = client.get("/admin/login")
    return client.post("/admin/login", data={"csrf": csrf_from(page.text), "username": "redaktion",
                                             "password": password}, follow_redirects=False)


def test_admin_requires_login(client):
    r = client.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/login"


def test_admin_lockout(client, admin, settings):
    for _ in range(settings.login_max_attempts):
        assert _login(client, "falsch").status_code == 401
    assert _login(client).status_code == 401  # gesperrt, trotz richtigem Passwort


def test_admin_approve_and_xss_escaped(client, admin, db):
    src = make_source(db)
    story = make_story(db, [src], status="neu", headline="<script>alert(1)</script>")
    assert _login(client).status_code == 303
    page = client.get("/admin")
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;" in page.text
    r = client.post(f"/admin/story/{story.id}", data={
        "csrf": csrf_from(page.text), "action": "approve", "headline": "Saubere Überschrift",
        "summary": "S", "impact": "I", "relevance": "hoch", "areas": ["lehre", "boese"]}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(story)
    assert story.status == "freigegeben" and story.areas == ["lehre"] and story.reviewed_by == "redaktion"
    feed = client.get("/feed.xml")
    assert "Saubere Überschrift" in feed.text and feed.headers["content-type"].startswith("application/rss+xml")


def test_admin_add_source_rejects_internal(client, admin, db):
    _login(client)
    page = client.get("/admin/sources")
    r = client.post("/admin/sources", data={"csrf": csrf_from(page.text), "name": "Intern",
                                            "url": "http://192.168.0.10/", "kind": "rss",
                                            "category": "fachmedium"}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    r = client.post("/admin/sources", data={"csrf": csrf_from(page.text), "name": "Gute Quelle",
                                            "url": "https://news.example.org/feed", "kind": "rss",
                                            "category": "fachmedium", "areas": ["lehre"]}, follow_redirects=False)
    assert r.headers["location"] == "/admin/sources"


def test_admin_story_rejects_without_csrf(client, admin, db):
    src = make_source(db)
    story = make_story(db, [src], status="neu")
    _login(client)
    r = client.post(f"/admin/story/{story.id}", data={"action": "approve", "headline": "x", "areas": ["lehre"]})
    assert r.status_code == 403
    db.refresh(story)
    assert story.status == "neu"


def test_manage_page_shows_next_briefing_without_mail(client, outbox, db):
    src = make_source(db)
    make_story(db, [src], title="Passt zum Abo", areas=("lehre",))
    make_story(db, [src], title="Anderer Bereich", areas=("forschung_transfer",))
    make_story(db, [src], title="Noch Entwurf", status="neu", areas=("lehre",))
    _register(client)
    page = client.get(_confirm(client, outbox)).text
    assert "Neu für Sie" in page and "Passt zum Abo" in page
    assert "Noch Entwurf" not in page and "Anderer Bereich" not in page


def test_admin_reader_view(client, admin, db):
    src = make_source(db)
    make_story(db, [src], title="Leitung freigegeben", areas=("leitung",))
    make_story(db, [src], title="Lehre freigegeben", areas=("lehre",))
    make_story(db, [src], title="Lehre Entwurf", status="neu", areas=("lehre",))
    assert client.get("/admin/leseransicht", follow_redirects=False).status_code in (303, 401, 403)
    _login(client)
    page = client.get("/admin/leseransicht").text
    assert "Leitung freigegeben" in page and "Lehre freigegeben" in page and "Lehre Entwurf" not in page
    page = client.get("/admin/leseransicht?bereich=lehre&bereich=<script>").text
    assert "Lehre freigegeben" in page and "Leitung freigegeben" not in page
    from kibriefing.models import Subscriber as Sub
    assert db.scalar(select(Sub)) is None  # Vorschau speichert nichts
