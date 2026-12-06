from datetime import timedelta

from sqlalchemy import select

from conftest import csrf_from, make_source, make_story
from kibriefing.models import Item, Story, utcnow
from kibriefing.pipeline.ingest import MAX_NEW_PER_RUN, ingest_all
from kibriefing.sources.adapters import RawItem, parse_html_list

PAGE = b"""<html><body>
<header><a href="/ueber-uns/kontakt-und-anfahrt-zur-hochschule">Kontakt und Anfahrt zur Hochschule</a></header>
<nav><a href="/presse/archiv-aller-pressemitteilungen">Archiv aller Pressemitteilungen ansehen</a></nav>
<main>
  <div><time datetime="2026-12-01">1.12.2026</time>
    <a href="/presse/2026/ki-leitlinien-fuer-hochschulen">Neue KI-Leitlinien fuer Hochschulen veroeffentlicht</a></div>
  <div><a href="/presse/2026/gutachten-zu-pruefungen">Gutachten zu Pruefungen und generativer KI erschienen</a></div>
  <a href="/presse/2026/gutachten-zu-pruefungen">Gutachten zu Pruefungen und generativer KI erschienen</a>
  <a href="/presse/2026/kurz">Mehr</a>
  <a href="https://andere-seite.example/artikel/lang-genug-fuer-einen-titel">Externer Artikel mit langem Titel hier</a>
  <a href="/presse/?page=2">Weitere Pressemitteilungen auf Seite zwei</a>
  <a href="javascript:alert(1)">Gefaehrlicher Link mit ausreichend langem Text</a>
</main>
<footer><a href="/impressum-und-datenschutzerklaerung">Impressum und Datenschutzerklaerung lesen</a></footer>
</body></html>"""


def test_auto_detect_finds_only_news_links():
    items = parse_html_list(PAGE, "https://www.example.org/presse/", {"item": "auto"})
    urls = [i.url for i in items]
    assert urls == ["https://www.example.org/presse/2026/ki-leitlinien-fuer-hochschulen",
                    "https://www.example.org/presse/2026/gutachten-zu-pruefungen"]
    assert items[0].published_at.date().isoformat() == "2026-12-01"


def test_selectors_without_hits_fall_back_to_auto():
    items = parse_html_list(PAGE, "https://www.example.org/presse/", {"item": ".gibt-es-nicht"})
    assert len(items) == 2


def test_ingest_limits_per_run_and_age(db, settings):
    make_source(db)
    now = utcnow()
    raw = [RawItem(f"https://s1/n{i}", f"Meldung Nummer {i}", "", now) for i in range(MAX_NEW_PER_RUN + 5)]
    raw.append(RawItem("https://s1/alt", "Alte Meldung", "", now - timedelta(days=60)))
    assert ingest_all(db, settings, fetcher=lambda *_: raw) == MAX_NEW_PER_RUN
    assert ingest_all(db, settings, fetcher=lambda *_: raw) == 5  # Rest im nächsten Lauf
    assert db.scalar(select(Item).where(Item.url == "https://s1/alt")) is None


def _login(client):
    page = client.get("/admin/login")
    client.post("/admin/login", data={"csrf": csrf_from(page.text), "username": "redaktion",
                                       "password": "ein-sicheres-passwort"})


def test_reject_all_needs_confirmation_and_csrf(client, admin, db):
    src = make_source(db)
    make_story(db, [src], title="Eins", status="neu")
    make_story(db, [src], title="Zwei", status="neu")
    keep = make_story(db, [src], title="Drei", status="freigegeben")
    _login(client)
    page = client.get("/admin")
    assert "Alle verwerfen" in page.text
    csrf = csrf_from(page.text)
    assert client.post("/admin/reject-all", data={"csrf": "x", "confirm": "ja"}).status_code == 403
    assert client.post("/admin/reject-all", data={"csrf": csrf}).status_code == 400
    r = client.post("/admin/reject-all", data={"csrf": csrf, "confirm": "ja"}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert {s.status for s in db.scalars(select(Story)) if s.id != keep.id} == {"verworfen"}
    assert db.get(Story, keep.id).status == "freigegeben"


def test_reject_all_requires_login(client):
    r = client.post("/admin/reject-all", data={"csrf": "x", "confirm": "ja"}, follow_redirects=False)
    assert r.status_code in (303, 401, 403)
