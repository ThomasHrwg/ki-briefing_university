from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from conftest import make_source, make_story
from kibriefing.delivery import deliver_due, render_briefing, select_stories
from kibriefing.models import Delivery, Feedback, SourceExclusion, Subscriber

TZ = ZoneInfo("Europe/Berlin")
MONDAY_7 = datetime(2026, 11, 30, 7, 0, tzinfo=TZ)


def _sub(db, areas=("leitung", "recht"), **kw):
    sub = Subscriber(email="p@hs.de", areas=list(areas), confirmed=True, send_hour=7, **kw)
    db.add(sub)
    db.commit()
    return sub


def test_story_in_two_areas_delivered_once(db, settings):
    src = make_source(db, areas=("leitung", "recht"))
    make_story(db, [src], areas=("leitung", "recht"))
    sub = _sub(db)
    sent = []
    assert deliver_due(db, settings, MONDAY_7, sender=lambda *a, **k: sent.append(a)) == 1
    assert len(db.scalars(select(Delivery)).all()) == 1
    # Eine Stunde später: nichts Neues, nichts doppelt
    assert deliver_due(db, settings, MONDAY_7.replace(hour=8), sender=lambda *a, **k: sent.append(a)) == 0
    assert select_stories(db, sub) == []


def test_only_approved_and_matching_areas(db, settings):
    src = make_source(db)
    make_story(db, [src], title="Entwurf", status="neu")
    make_story(db, [src], title="Andere", areas=("studierende",))
    ok = make_story(db, [src], title="Passt", areas=("leitung",))
    assert select_stories(db, _sub(db)) == [ok]


def test_excluded_source(db, settings):
    s1 = make_source(db, "s1")
    s2 = make_source(db, "s2")
    only_s1 = make_story(db, [s1], title="Nur Quelle 1")
    both = make_story(db, [s1, s2], title="Beide")
    sub = _sub(db)
    db.add(SourceExclusion(subscriber_id=sub.id, source_id=s1.id))
    db.commit()
    picked = select_stories(db, sub)
    assert both in picked and only_s1 not in picked


def test_feedback_personalisation(db, settings):
    src = make_source(db)
    a = make_story(db, [src], title="Recht A", areas=("recht",))
    b = make_story(db, [src], title="Leitung B", areas=("leitung",))
    sub = _sub(db)
    for _ in range(4):
        old = make_story(db, [src], title="alt", areas=("recht",))
        db.add(Feedback(subscriber_id=sub.id, story_id=old.id, value=1))
        db.add(Delivery(subscriber_id=sub.id, story_id=old.id))
    db.commit()
    picked = select_stories(db, sub)
    assert picked.index(a) < picked.index(b)


def test_not_due_on_weekend_or_wrong_hour(db, settings):
    src = make_source(db)
    make_story(db, [src])
    _sub(db)
    send = lambda *a, **k: None  # noqa: E731
    assert deliver_due(db, settings, datetime(2026, 12, 5, 7, tzinfo=TZ), sender=send) == 0  # Samstag
    assert deliver_due(db, settings, MONDAY_7.replace(hour=9), sender=send) == 0


def test_mail_escapes_and_has_unsubscribe(db, settings):
    src = make_source(db)
    story = make_story(db, [src], headline="<img src=x onerror=alert(1)>")
    sub = _sub(db)
    subject, text, html = render_briefing(settings, sub, [story])
    assert "<img src=x" not in html and "&lt;img" in html
    assert "/m/" in html and "/m/" in text
    assert "unbestätigt" in html
