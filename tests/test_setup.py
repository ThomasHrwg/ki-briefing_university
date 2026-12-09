"""Einrichtungsassistent: Einmal-Token, Speicherung der Einstellungen, Logo, Quellen."""
import os
import re
import stat

import pytest
from sqlalchemy import select

from conftest import csrf_from, make_source
from kibriefing.config import Settings, save_overrides
from kibriefing.models import AdminUser, Source

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _token(settings):
    url = (settings.data_dir / "setup-url.txt").read_text().strip()
    return re.search(r"token=([\w-]+)", url).group(1)


def _login(client):
    page = client.get("/admin/login")
    client.post("/admin/login", data={"csrf": csrf_from(page.text), "username": "redaktion",
                                       "password": "ein-sicheres-passwort"})


def _post_step(client, step, data, files=None):
    page = client.get(f"/admin/einrichtung/{step}")
    return client.post(f"/admin/einrichtung/{step}", data={"csrf": csrf_from(page.text), **data}, files=files,
                       follow_redirects=False)


def test_setup_needs_valid_token(client, settings, db):
    token = _token(settings)
    assert stat.S_IMODE(os.stat(settings.data_dir / "setup-url.txt").st_mode) == 0o600
    assert client.get("/setup").status_code == 404
    assert client.get("/setup?token=falsch").status_code == 404
    page = client.get(f"/setup?token={token}")
    assert page.status_code == 200
    data = {"csrf": csrf_from(page.text), "token": token, "username": "chef",
            "password": "kurz", "password2": "kurz"}
    assert client.post("/setup", data=data).status_code == 400
    data.update(password="ein-langes-passwort", password2="ein-langes-passwort")
    assert client.post("/setup", data={**data, "csrf": "x"}).status_code == 403
    r = client.post("/setup", data=data, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/einrichtung/1"
    assert db.scalar(select(AdminUser)).username == "chef"
    assert not (settings.data_dir / "setup-url.txt").exists()
    # Einmal-Link ist danach verbraucht
    assert client.get(f"/setup?token={token}").status_code == 404
    assert client.get("/admin/einrichtung/1").status_code == 200


def test_no_setup_when_admin_exists(settings, factory, admin, outbox):
    from fastapi.testclient import TestClient

    from kibriefing.web.app import create_app

    (settings.data_dir / "setup-url.txt").unlink(missing_ok=True)
    client = TestClient(create_app(settings, factory))
    assert not (settings.data_dir / "setup-url.txt").exists()
    assert client.get("/setup?token=egal").status_code == 404


def test_wizard_requires_login(client):
    assert client.get("/admin/einrichtung/1", follow_redirects=False).status_code == 303
    assert client.post("/admin/einrichtung/1", data={"csrf": "x"}, follow_redirects=False).status_code in (303, 403)


def test_step1_saves_and_persists(client, admin, settings):
    _login(client)
    r = _post_step(client, 1, {"institution_name": 'HS "Nord" \\ Test', "state": "Thüringen",
                               "profile": "Technik", "base_url": "https://briefing.hs-test.de/",
                               "default_language": "de"})
    assert r.status_code == 303
    assert settings.institution_name == 'HS "Nord" \\ Test' and settings.base_url == "https://briefing.hs-test.de"
    path = settings.data_dir / "settings.env"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    reloaded = Settings(_env_file=path)
    assert reloaded.institution_name == 'HS "Nord" \\ Test' and reloaded.state == "Thüringen"


@pytest.mark.parametrize("data", [
    {"state": "Atlantis"},
    {"base_url": "javascript:alert(1)"},
    {"institution_name": ""},
    {"institution_name": "Zeile1\nKIB_LLM_API_KEY=boese"},
])
def test_step1_rejects_bad_input(client, admin, settings, data):
    _login(client)
    base = {"institution_name": "HS", "state": "Bayern", "profile": "", "base_url": "https://x.de",
            "default_language": "de"}
    r = _post_step(client, 1, {**base, **data})
    assert r.status_code == 400
    path = settings.data_dir / "settings.env"
    assert not path.exists() or "boese" not in path.read_text()


def test_env_variable_wins(client, admin, settings, monkeypatch):
    monkeypatch.setenv("KIB_INSTITUTION_NAME", "Fest vorgegeben")
    settings.institution_name = "Fest vorgegeben"
    _login(client)
    assert "durch Server-Konfiguration festgelegt" in client.get("/admin/einrichtung/1").text
    _post_step(client, 1, {"institution_name": "Anders", "state": "", "profile": "", "base_url": "https://x.de",
                           "default_language": "de"})
    assert settings.institution_name == "Fest vorgegeben"


def test_logo_upload(client, admin, settings):
    _login(client)
    bad = _post_step(client, 2, {"brand_color": "#123456"}, files={"logo": ("x.svg", b"<svg onload=1>", "image/png")})
    assert bad.status_code == 400
    ok = _post_step(client, 2, {"brand_color": "#123456"}, files={"logo": ("logo.png", PNG, "image/png")})
    assert ok.status_code == 303 and settings.brand_color == "#123456"
    r = client.get("/brand/logo")
    assert r.status_code == 200 and r.content == PNG
    assert _post_step(client, 2, {"brand_color": "red"}).status_code == 400


def test_secrets_kept_when_blank(client, admin, settings):
    _login(client)
    _post_step(client, 3, {"llm_provider": "anthropic", "llm_model": "claude-opus-5-5", "llm_base_url": "",
                           "llm_api_key": "sk-ant-geheim"})
    assert settings.llm_api_key.get_secret_value() == "sk-ant-geheim"
    page = client.get("/admin/einrichtung/3").text
    assert "sk-ant-geheim" not in page and "gespeichert" in page
    _post_step(client, 3, {"llm_provider": "anthropic", "llm_model": "claude-opus-5-5", "llm_base_url": "",
                           "llm_api_key": ""})
    assert settings.llm_api_key.get_secret_value() == "sk-ant-geheim"
    assert _post_step(client, 3, {"llm_provider": "boese", "llm_model": ""}).status_code == 400


def test_sources_step_finishes_setup(client, admin, settings, db):
    a, b = make_source(db, key="a"), make_source(db, key="b")
    _login(client)
    assert "Einrichtung ist noch nicht abgeschlossen" in client.get("/admin").text
    r = _post_step(client, 5, {"enabled": [str(a.id)]})
    assert r.headers["location"].startswith("/admin/einrichtung/6")
    db.expire_all()
    assert db.get(Source, a.id).enabled and not db.get(Source, b.id).enabled
    assert settings.setup_done is True
    assert "Einrichtung ist noch nicht abgeschlossen" not in client.get("/admin").text


def test_testmail_reports_errors(client, admin, monkeypatch):
    def boom(*a, **k):
        raise OSError("Verbindung abgelehnt")

    monkeypatch.setattr("kibriefing.web.app.send_mail", boom)
    _login(client)
    page = client.get("/admin/einrichtung/4")
    r = client.post("/admin/einrichtung/testmail", data={"csrf": csrf_from(page.text), "to": "a@hs.de"})
    assert r.status_code == 400 and "Verbindung abgelehnt" in r.text


def test_save_overrides_rejects_unknown_field(settings):
    with pytest.raises(ValueError):
        save_overrides(settings, {"secret_key": "x"})


def test_large_uploads_rejected(client):
    r = client.post("/register", content=b"x" * 1_100_000, headers={"content-type": "application/octet-stream"})
    assert r.status_code == 413


def test_locked_fields_do_not_block_step(client, admin, settings, monkeypatch):
    monkeypatch.setenv("KIB_BRAND_COLOR", "#0b8fd6")
    settings.brand_color = "#0b8fd6"
    _login(client)
    r = _post_step(client, 2, {})  # Browser sendet gesperrte Felder nicht
    assert r.status_code == 303 and settings.brand_color == "#0b8fd6"
    page = client.get("/admin/einrichtung/5").text
    assert 'href="/admin/sources" aria-current' not in page


def test_fetch_button_runs_pipeline_once(client, admin, monkeypatch):
    import kibriefing.jobs as jobs

    calls = []
    monkeypatch.setattr(jobs, "run_pipeline", lambda db, s: calls.append(1) or {"items": 3, "stories": 2, "drafted": 2})
    _login(client)
    page = client.get("/admin")
    assert "Jetzt abrufen" in page.text
    assert client.post("/admin/fetch", data={"csrf": "x"}).status_code == 403
    r = client.post("/admin/fetch", data={"csrf": csrf_from(page.text)}, follow_redirects=False)
    assert r.status_code == 303
    for _ in range(50):
        if not jobs.PIPELINE_LOCK.locked() and calls:
            break
        import time
        time.sleep(0.05)
    assert calls == [1]
    assert "3 neue Meldungen" in client.get("/admin").text
    # Während ein Abruf läuft, startet kein zweiter
    jobs.PIPELINE_LOCK.acquire()
    try:
        assert jobs.run_pipeline_exclusive(None, None) is False
    finally:
        jobs.PIPELINE_LOCK.release()


def test_logo_replace_changes_url_and_wins_over_remove(client, admin, settings):
    import re as _re
    import time

    _login(client)
    _post_step(client, 2, {"brand_color": "#123456"}, files={"logo": ("a.png", PNG, "image/png")})
    first = _re.search(r'src="/brand/logo\?v=(\w+)"', client.get("/").text).group(1)
    time.sleep(0.01)
    other = PNG + b"\x01" * 10
    ok = _post_step(client, 2, {"brand_color": "#123456", "remove_logo": "yes"},
                    files={"logo": ("b.png", other, "image/png")})
    assert ok.status_code == 303
    page = client.get("/").text
    second = _re.search(r'src="/brand/logo\?v=(\w+)"', page).group(1)
    assert first != second
    assert f'href="/brand.css?v={second}"' in page
    assert client.get(f"/brand/logo?v={second}").content == other
    _post_step(client, 2, {"brand_color": "#123456", "remove_logo": "yes"})
    assert "/brand/logo" not in client.get("/").text


def test_llm_key_must_match_provider(client, admin, settings):
    _login(client)
    gemini = {"llm_model": "gemini-3.5-flash", "llm_api_key": "AIzaTestSchluessel"}
    r = _post_step(client, 3, {"llm_provider": "anthropic", "llm_base_url": "", **gemini})
    assert r.status_code == 400 and "nicht von Anthropic" in r.text
    r = _post_step(client, 3, {"llm_provider": "openai_compatible", "llm_base_url": "", **gemini})
    assert r.status_code == 400 and "Adresse" in r.text
    ok = _post_step(client, 3, {"llm_provider": "openai_compatible",
                                "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai", **gemini})
    assert ok.status_code == 303 and settings.llm_provider == "openai_compatible"
    r = _post_step(client, 3, {"llm_provider": "openai_compatible", "llm_model": "x",
                               "llm_base_url": "https://example.org/v1", "llm_api_key": "sk-ant-abc"})
    assert r.status_code == 400


def test_llm_presets_fill_address_and_model(client, admin, settings):
    _login(client)
    ok = _post_step(client, 3, {"llm_provider": "gemini", "llm_model": "Gemini", "llm_base_url": "",
                                "llm_api_key": "AIzaTestSchluessel"})
    assert ok.status_code == 303
    assert settings.llm_provider == "openai_compatible" and settings.llm_model == "gemini-3.5-flash"
    assert settings.llm_base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    page = client.get("/admin/einrichtung/3").text
    assert 'value="gemini" checked' in page
    bad = _post_step(client, 3, {"llm_provider": "openai", "llm_model": "", "llm_base_url": ""})
    assert bad.status_code == 400 and "passt nicht zu OpenAI" in bad.text
    # Google-Schlüssel gibt es in mehreren Formaten: nur sicher fremde Schlüssel ablehnen
    ok = _post_step(client, 3, {"llm_provider": "gemini", "llm_model": "gemini-flash-lite-latest", "llm_base_url": "",
                                "llm_api_key": "AQ.NeuesFormat123"})
    assert ok.status_code == 303 and settings.llm_model == "gemini-flash-lite-latest"
    bad = _post_step(client, 3, {"llm_provider": "gemini", "llm_model": "", "llm_base_url": "",
                                 "llm_api_key": "sk-proj-abc"})
    assert bad.status_code == 400 and "passt nicht zu Google Gemini" in bad.text
    ok = _post_step(client, 3, {"llm_provider": "anthropic", "llm_model": "gemini-3.5-flash", "llm_base_url": "",
                                "llm_api_key": "sk-ant-x"})
    assert ok.status_code == 303 and settings.llm_provider == "anthropic" and settings.llm_model == ""


def test_step5_saves_filter_settings_and_rejects_bad_numbers(client, admin, settings, db):
    from conftest import make_source

    src = make_source(db)
    _login(client)
    page = client.get("/admin/einrichtung/5").text
    assert 'name="filter_min_score"' in page and "Mindest-Relevanz" in page
    bad = _post_step(client, 5, {"enabled": [str(src.id)], "filter_min_score": "11"})
    assert bad.status_code == 400 and settings.filter_min_score == 6
    db.expire_all()
    bad = _post_step(client, 5, {"filter_min_score": "abc"})
    assert bad.status_code == 400
    ok = _post_step(client, 5, {"enabled": [str(src.id)], "filter_keywords": "KI,\nChatGPT, KI",
                                "filter_min_score": "8", "max_new_per_source": "3", "max_llm_per_run": "20"})
    assert ok.status_code == 303
    assert settings.filter_keywords == "KI, ChatGPT" and settings.filter_min_score == 8
    assert settings.max_new_per_source == 3 and settings.max_llm_per_run == 20
    stored = (settings.data_dir / "settings.env").read_text()
    assert "KIB_FILTER_MIN_SCORE" in stored


def test_static_files_are_cache_busted(client):
    page = client.get("/").text
    assert re.search(r'/static/style\.css\?v=[0-9a-f]{10}"', page)
    assert client.get(re.search(r'/static/style\.css\?v=[0-9a-f]{10}', page).group(0)).status_code == 200
