"""Design: Hausfarbe, Logo, farbige Tags, Übersicht, Emojis und Umfang pro Person."""
import pytest
from sqlalchemy import select

from conftest import csrf_from, make_source, make_story
from kibriefing.branding import (
    AREA_COLORS,
    CONFIRMED_COLORS,
    HIGHLIGHT,
    RELEVANCE_COLORS,
    UNCONFIRMED_COLORS,
    contrast,
    make_brand,
    normalize_color,
    read_logo,
)
from kibriefing.delivery import render_briefing
from kibriefing.models import Subscriber

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.mark.parametrize("color", ["#4f46e5", "#ffcc00", "#00a0e3", "#e30613", "#ffffff", "#000000", "#7fff00"])
def test_brand_color_always_readable(color):
    brand = make_brand(color, "")
    assert contrast(brand.primary, "#ffffff") >= 4.5
    assert contrast(brand.primary, brand.soft) >= 4.5
    assert contrast(brand.dark, "#ffffff") >= 10 and contrast(brand.dark, HIGHLIGHT) >= 4.5


def test_fixed_palettes_meet_wcag():
    for fg, bg in RELEVANCE_COLORS.values():
        assert contrast(fg, bg) >= 4.5
    assert contrast(UNCONFIRMED_COLORS[0], UNCONFIRMED_COLORS[1]) >= 4.5
    assert contrast(*AREA_COLORS) >= 4.5 and contrast(*CONFIRMED_COLORS) >= 4.5


@pytest.mark.parametrize("bad", ["red", "#fff", "#12345g", "#000000;}body{x:y", "", "url(x)"])
def test_invalid_colors_fall_back(bad):
    assert normalize_color(bad) == "#4f46e5"


def test_logo_validation(tmp_path):
    good = tmp_path / "logo.png"
    good.write_bytes(PNG)
    assert read_logo(str(good))[1] == "image/png"
    svg = tmp_path / "logo.svg"
    svg.write_text("<svg onload=alert(1)></svg>")
    assert read_logo(str(svg)) is None
    big = tmp_path / "big.png"
    big.write_bytes(PNG + b"\x00" * 400_000)
    assert read_logo(str(big)) is None
    assert read_logo(str(tmp_path / "fehlt.png")) is None


def test_brand_routes(client, settings, tmp_path):
    css = client.get("/brand.css")
    assert css.status_code == 200 and "--accent:#4f46e5" in css.text
    assert client.get("/brand/logo").status_code == 404
    logo = tmp_path / "logo.png"
    logo.write_bytes(PNG)
    settings.logo_file = str(logo)
    r = client.get("/brand/logo")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"


def _sub(db, **kw):
    sub = Subscriber(email="d@hs.de", areas=["leitung"], confirmed=True, send_hour=7, **kw)
    db.add(sub)
    db.commit()
    return sub


def test_mail_overview_tags_and_emojis(db, settings):
    a, b = make_source(db, key="a"), make_source(db, key="b")
    confirmed = make_story(db, [a, b], title="Bestätigte Meldung", relevance="hoch")
    single = make_story(db, [a], title="Einzelmeldung")
    _, text, html = render_briefing(settings, _sub(db), [confirmed, single])
    assert "Auf einen Blick" in html and f'href="#story-{single.id}"' in html and f'id="story-{single.id}"' in html
    assert "dashed" in html and "⚠" in html  # unbestätigt hebt sich ab
    assert "🔴" in html and "🏛️" in html
    assert "Auf einen Blick" in text
    _, _, html = render_briefing(settings, _set(db, emojis=False), [confirmed])
    assert "🔴" not in html and "🏛️" not in html and "🤖" not in html


def _set(db, **kw):
    sub = db.scalar(select(Subscriber))
    for k, v in kw.items():
        setattr(sub, k, v)
    db.commit()
    return sub


def test_short_layout_hides_summary(db, settings):
    src = make_source(db)
    story = make_story(db, [src])
    sub = _sub(db, layout="short")
    _, text, html = render_briefing(settings, sub, [story])
    assert "Kurzfassung der Meldung." not in html and "Kurzfassung der Meldung." not in text
    assert "Bedeutung für uns." in html and "Bedeutung für uns." in text


def test_style_preferences_registration(client, db):
    page = client.get("/")
    assert 'name="emojis"' in page.text and 'name="layout"' in page.text
    data = {"csrf": csrf_from(page.text), "email": "s@hs.de", "areas": ["lehre"], "language": "de",
            "frequency": "daily", "send_hour": "7", "consent": "yes", "layout": "short"}
    assert client.post("/register", data=data).status_code == 200
    sub = db.scalar(select(Subscriber))
    assert sub.layout == "short" and sub.emojis is False
    data["layout"] = "riesig"
    data["email"] = "t@hs.de"
    assert client.post("/register", data=data).status_code == 400


def test_landing_page_sections_and_preview(client, db):
    src = make_source(db)
    make_story(db, [src], title="Freigegebene Meldung")
    make_story(db, [src], title="Geheimer Entwurf", status="neu")
    page = client.get("/").text
    for anchor in ('id="anmelden"', 'id="so-gehts"', "Häufige Fragen", 'href="#anmelden"'):
        assert anchor in page
    assert "Freigegebene Meldung" in page and "Geheimer Entwurf" not in page
    en = client.get("/?lang=en").text
    assert "How it works" in en and "Subscribe for free" in en
