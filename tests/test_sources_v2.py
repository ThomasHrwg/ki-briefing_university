import json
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


def test_bulk_approve_and_reject_selected(client, admin, db):
    src = make_source(db)
    a = make_story(db, [src], title="Eins", status="neu")
    b = make_story(db, [src], title="Zwei", status="neu")
    c = make_story(db, [src], title="Drei", status="neu")
    done = make_story(db, [src], title="Vier", status="verworfen")
    placeholder = make_story(db, [src], title="Fuenf", status="neu")  # ohne KI, unbearbeitet
    a.ai_generated = b.ai_generated = done.ai_generated = True
    db.commit()
    _login(client)
    page = client.get("/admin")
    assert "Ausgewählte freigeben" in page.text and 'form="bulk"' in page.text
    csrf = csrf_from(page.text)
    assert client.post("/admin/bulk", data={"csrf": "x", "action": "approve", "ids": [a.id]}).status_code == 403
    assert client.post("/admin/bulk", data={"csrf": csrf, "action": "loeschen", "ids": [a.id]}).status_code == 400
    ids = [str(a.id), str(b.id), str(done.id), str(placeholder.id), "1 OR 1=1", "²"]
    r = client.post("/admin/bulk", data={"csrf": csrf, "action": "approve", "ids": ids}, follow_redirects=False)
    assert r.status_code == 303 and "skipped=1" in r.headers["location"]
    assert "ohne KI-Aufbereitung" in client.get(r.headers["location"]).text
    client.post("/admin/bulk", data={"csrf": csrf, "action": "reject", "ids": [str(c.id)]})
    db.expire_all()
    assert [db.get(Story, x.id).status for x in (a, b, c, done)] == ["freigegeben", "freigegeben", "verworfen",
                                                                      "verworfen"]
    assert db.get(Story, a.id).reviewed_by == "redaktion"
    assert db.get(Story, placeholder.id).status == "neu"


def test_bulk_requires_login(client):
    r = client.post("/admin/bulk", data={"csrf": "x", "action": "approve", "ids": ["1"]}, follow_redirects=False)
    assert r.status_code in (303, 401, 403)


class _FakeLLM:
    def complete_json(self, system, user):
        return json.dumps({"headline": "Hybride Lehrräume: zehn Antworten",
                           "summary": "Deutsche Kurzfassung des Artikels.",
                           "impact": "Wichtig für die Raumplanung.", "summary_easy": "Ein Text über Räume.",
                           "relevance": "mittel", "areas": ["lehre"]})


def test_pipeline_redrafts_open_stories_without_ai(db, settings, monkeypatch):
    import kibriefing.jobs as jobs

    src = make_source(db)
    plain = make_story(db, [src], title="The Design of Hybrid Teaching", status="neu")
    edited = make_story(db, [src], title="Schon bearbeitet", status="neu")
    edited.edited = True
    approved = make_story(db, [src], title="Schon freigegeben", status="freigegeben")
    db.commit()
    monkeypatch.setattr(jobs, "ingest_all", lambda *_: 0)
    monkeypatch.setattr(jobs, "make_client", lambda *_: _FakeLLM())
    jobs.run_pipeline(db, settings)
    db.expire_all()
    assert db.get(Story, plain.id).headline == "Hybride Lehrräume: zehn Antworten"
    assert db.get(Story, plain.id).ai_generated
    assert db.get(Story, edited.id).headline == "Schon bearbeitet"
    assert db.get(Story, approved.id).headline == "Schon freigegeben"


def test_single_save_marks_story_as_edited(client, admin, db):
    src = make_source(db)
    s = make_story(db, [src], title="Eins", status="neu")
    _login(client)
    csrf = csrf_from(client.get("/admin").text)
    client.post(f"/admin/story/{s.id}", data={"csrf": csrf, "action": "save", "headline": "Neu", "relevance": "hoch",
                                              "areas": ["lehre"]})
    db.expire_all()
    assert db.get(Story, s.id).edited


def test_footer_links_to_editorial_area(client):
    assert 'href="/admin">Redaktion</a>' in client.get("/").text


def test_admin_hides_stories_still_being_drafted(client, admin, db):
    src = make_source(db)
    ready = make_story(db, [src], title="Fertige Meldung", status="neu")
    pending = make_story(db, [src], title="x", status="neu")
    pending.headline = ""
    db.commit()
    _login(client)
    page = client.get("/admin").text
    assert "Fertige Meldung" in page and f"/admin/story/{pending.id}" not in page
    assert "1 neue Meldung(en) werden gerade aufbereitet" in page
    assert ready.id


class _BrokenLLM:
    calls = 0

    def complete_json(self, system, user):
        _BrokenLLM.calls += 1
        raise TimeoutError("zu langsam")


def test_pipeline_stops_asking_llm_after_repeated_failures(db, settings, monkeypatch):
    import kibriefing.jobs as jobs

    src = make_source(db)
    for i in range(6):
        make_story(db, [src], title=f"Meldung {i}", status="neu")
    db.commit()
    _BrokenLLM.calls = 0
    monkeypatch.setattr(jobs, "ingest_all", lambda *_: 0)
    monkeypatch.setattr(jobs, "make_client", lambda *_: _BrokenLLM())
    result = jobs.run_pipeline(db, settings)
    assert _BrokenLLM.calls == jobs.MAX_LLM_FAILURES
    assert result["llm_failed"] is True


def test_date_in_text_and_old_unesco_style_links_are_dated():
    from kibriefing.sources.adapters import date_in_text

    assert date_in_text("Digital Learning Week, 2-5 September 2025, Paris 1 July 2026")[0].date().isoformat() \
        == "2026-07-01"
    assert date_in_text("Pressemitteilung vom 3. März 2026")[0].month == 3
    assert date_in_text("Stand: 05.11.2026")[0].day == 5
    assert date_in_text("December 2, 2026 update")[0].day == 2
    assert date_in_text("Version 3.5 von 2026") is None
    page = (b"<main><a href='/en/articles/dlw-2025'>Publication Digital Learning Week 2025: AI and the future of "
            b"education 1 July 2026</a></main>")
    item = parse_html_list(page, "https://www.unesco.org/en/digital-education", {"item": "auto"})[0]
    assert item.published_at.date().isoformat() == "2026-07-01"
    assert item.title == "Publication Digital Learning Week 2025: AI and the future of education"


def test_fallback_draft_does_not_repeat_headline(db, settings):
    from kibriefing.pipeline.llm import draft_story

    src = make_source(db)
    story = make_story(db, [src], title="Nur ein Titel ohne Text", status="neu")
    story.items[0].summary = "Nur ein Titel ohne Text 1 July 2026"
    draft_story(story, settings, None)
    assert story.summary.startswith("Noch keine Kurzfassung")
    assert not story.ai_generated


def test_auto_detect_ignores_dates_of_neighbouring_links():
    page = (b"<main><a href='/a/eins-ist-ein-langer-titel'>Eins ist ein langer Titel fuer die Meldung</a> "
            b"<a href='/a/zwei-alt'>Zwei ist eine alte Meldung mit Datum 1 July 2020</a> "
            b"<a href='/a/drei'>Drei ist noch eine weitere lange Meldung</a></main>")
    items = parse_html_list(page, "https://www.example.org/news", {"item": "auto"})
    dates = {i.url.rsplit("/", 1)[1]: i.published_at.year for i in items}
    assert dates["zwei-alt"] == 2020 and dates["eins-ist-ein-langer-titel"] >= 2026
