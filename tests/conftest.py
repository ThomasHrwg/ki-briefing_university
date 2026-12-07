import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from kibriefing.config import Settings
from kibriefing.models import AdminUser, Item, Source, Story, make_sessionmaker, utcnow
from kibriefing.security.auth import hash_password


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path,
        secret_key=SecretStr("test-secret-key-that-is-long-enough-123456"),
        cookie_secure=False,
        base_url="http://testserver",
        smtp_host="smtp.example.org",
        mail_from="briefing@example.org",
        institution_name="HAW Test",
        _env_file=None,
    )


@pytest.fixture
def factory(settings):
    return make_sessionmaker(settings.database_url)


@pytest.fixture
def db(factory):
    with factory() as session:
        yield session


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(settings, to, subject, text, html=None, list_unsubscribe=None):
        sent.append({"to": to, "subject": subject, "text": text, "html": html, "unsub": list_unsubscribe})

    monkeypatch.setattr("kibriefing.web.app.send_mail", fake_send)
    return sent


@pytest.fixture
def client(settings, factory, outbox):
    from kibriefing.web.app import create_app

    return TestClient(create_app(settings, factory))


@pytest.fixture
def admin(db):
    user = AdminUser(username="redaktion", password_hash=hash_password("ein-sicheres-passwort"))
    db.add(user)
    db.commit()
    return user


def make_source(db, key="s1", name="Quelle 1", category="offiziell", areas=("leitung",), ai_focus=True):
    # Standard: reine KI-Quelle, damit Tests ohne Stichwörter im Titel nicht vom Vorfilter abhängen
    src = Source(key=key, name=name, url=f"https://{key}.example.org/feed", kind="rss", category=category,
                 areas=list(areas), ai_focus=ai_focus)
    db.add(src)
    db.commit()
    return src


def make_story(db, sources, title="KI-Verordnung tritt in Kraft", status="freigegeben", areas=("leitung",),
               relevance="mittel", headline=None):
    story = Story(headline=headline or title, summary="Kurzfassung der Meldung.", impact="Bedeutung für uns.",
                  relevance=relevance, areas=list(areas), status=status,
                  reviewed_at=utcnow() if status == "freigegeben" else None)
    db.add(story)
    db.flush()
    for i, src in enumerate(sources):
        db.add(Item(source_id=src.id, url=f"https://{src.key}.example.org/{story.id}-{i}", title=title,
                    story_id=story.id))
    db.commit()
    return story


def csrf_from(html: str) -> str:
    import re

    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)
