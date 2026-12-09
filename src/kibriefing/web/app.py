"""Web-Oberfläche: Registrierung, persönliche Einstellungen, Redaktion, RSS-Feed."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

# escape dient nur zum Erzeugen von XML, nicht zum Parsen.
from xml.sax.saxutils import escape as xml_escape  # nosec B406

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from kibriefing.branding import (
    AREA_EMOJI,
    MAX_LOGO_BYTES,
    RELEVANCE_EMOJI,
    brand_css,
    brand_version,
    logo_type,
    make_brand,
    normalize_color,
    read_logo,
)
from kibriefing.config import (
    AREAS,
    LLM_PRESETS,
    SECRET_FIELDS,
    STATES,
    Settings,
    env_locked,
    get_settings,
    llm_choice,
    save_overrides,
)
from kibriefing.delivery import LOOKBACK_DAYS, MAX_STORIES_PER_MAIL, manage_link, select_stories, send_mail
from kibriefing.i18n import AREA_LABELS, lang_or_default, t
from kibriefing.models import (
    AdminUser,
    Bookmark,
    Delivery,
    Feedback,
    Source,
    SourceExclusion,
    Story,
    Subscriber,
    make_sessionmaker,
    utcnow,
)
from kibriefing.pipeline.ingest import validate_source_entry
from kibriefing.security.auth import (
    authenticate,
    client_bucket,
    csrf_token,
    csrf_valid,
    hash_password,
    new_token,
    rate_limited,
    read_manage_token,
    token_hash,
)

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
RELEVANCE_LEVELS = ("hoch", "mittel", "niedrig")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)


SETUP_URL_FILE = "setup-url.txt"
MAX_BODY_BYTES = 1_000_000


def _prepare_setup_token(settings: Settings, session_factory: sessionmaker) -> str | None:
    """Solange es keinen Redaktionszugang gibt, schützt ein Einmal-Token die Ersteinrichtung.

    So kann niemand, der den Server zufällig zuerst erreicht, den Zugang übernehmen.
    Die Adresse steht im Log und in data_dir/setup-url.txt (nur für den Eigentümer lesbar).
    """
    path = settings.data_dir / SETUP_URL_FILE
    with session_factory() as db:
        if db.scalar(select(AdminUser)) is not None:
            path.unlink(missing_ok=True)  # alter Link (z. B. Zugang per CLI angelegt) ist ungültig
            return None
    token = secrets.token_urlsafe(24)
    url = f"{settings.base_url}/setup?token={token}"
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(url + "\n")
    except OSError:
        pass
    log.warning("Ersteinrichtung: Bitte im Browser öffnen: %s", url)
    return token_hash(token)


def create_app(settings: Settings | None = None, session_factory: sessionmaker | None = None) -> FastAPI:
    settings = settings or get_settings()
    session_factory = session_factory or make_sessionmaker(settings.database_url)
    secret = settings.secret_key.get_secret_value()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret,
        session_cookie="kib_session",
        max_age=settings.session_max_age_seconds,
        same_site="strict",
        https_only=settings.cookie_secure,
    )
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    # Versionskennung der CSS/JS-Dateien: nach einem Update lädt der Browser sie neu statt aus dem Cache
    static_hash = hashlib.sha256()
    for path in sorted((HERE / "static").rglob("*")):
        if path.is_file():
            static_hash.update(path.name.encode() + path.read_bytes())
    static_v = static_hash.hexdigest()[:10]
    app.state.setup_token_hash = _prepare_setup_token(settings, session_factory)
    templates = Jinja2Templates(directory=str(HERE / "templates"))

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        # Formulare und Logo sind klein: große Uploads früh abweisen (Schutz vor Speicher-/Plattenfüllung)
        length = request.headers.get("content-length", "")
        if request.method == "POST" and (not length.isdigit() and "chunked" in request.headers.get(
                "transfer-encoding", "") or (length.isdigit() and int(length) > MAX_BODY_BYTES)):
            return Response("Anfrage zu groß", status_code=413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        # Verwaltungslinks enthalten ein Token: niemals als Referrer weitergeben.
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith(("/m/", "/admin", "/confirm")):
            response.headers["Cache-Control"] = "no-store"
        return response

    def get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def render(request: Request, name: str, lang: str, status_code: int = 200, **ctx) -> HTMLResponse:
        lang = lang_or_default(lang)
        base = {
            "lang": lang,
            "t": lambda key, **kw: t(lang, key, **kw),
            "area_labels": AREA_LABELS[lang],
            "all_areas": AREAS,
            "institution": settings.institution_name,
            "csrf": csrf_token(request.session),
            "has_logo": make_brand(settings.brand_color, settings.logo_file).has_logo,
            "brand_v": brand_version(settings.brand_color, settings.logo_file),
            "static_v": static_v,
            "setup_done": settings.setup_done,
            "rel_emoji": RELEVANCE_EMOJI,
            "area_emoji": AREA_EMOJI,
        }
        return templates.TemplateResponse(request, name, {**base, **ctx}, status_code=status_code)

    def require_csrf(request: Request, token: str | None) -> None:
        if not csrf_valid(request.session, token):
            raise HTTPException(status_code=403, detail="CSRF-Prüfung fehlgeschlagen")

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def pick_lang(request: Request, explicit: str | None = None) -> str:
        if explicit in ("de", "en"):
            return explicit
        accept = request.headers.get("accept-language", "")
        return "en" if accept.lower().startswith("en") else settings.default_language

    def parse_prefs(areas: list[str], language: str, frequency: str, send_hour: int, easy: str = "",
                    emojis: str = "", layout: str = "full") -> dict:
        clean_areas = [a for a in dict.fromkeys(areas) if a in AREAS]
        if not clean_areas or language not in ("de", "en") or frequency not in ("daily", "weekly"):
            raise ValueError("ungültige Einstellungen")
        if not 5 <= send_hour <= 20:
            raise ValueError("ungültige Uhrzeit")
        if layout not in ("full", "short"):
            raise ValueError("ungültiger Umfang")
        return {"areas": clean_areas, "language": language, "frequency": frequency, "send_hour": send_hour,
                "easy_language": easy == "yes", "emojis": emojis == "yes", "layout": layout}

    # ------------------------------------------------------------------ öffentlich

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, lang: str | None = None, db: Session = Depends(get_db)):
        # Vorschau: die neuesten freigegebenen Meldungen (sind ohnehin öffentlich im RSS-Feed)
        preview = list(db.scalars(
            select(Story).where(Story.status == "freigegeben").order_by(Story.reviewed_at.desc()).limit(3)
        ))
        return render(request, "index.html", pick_lang(request, lang), preview=preview, emojis=True)

    @app.post("/register", response_class=HTMLResponse)
    def register(
        request: Request,
        db: Session = Depends(get_db),
        csrf: str = Form(""),
        email: str = Form(""),
        areas: list[str] = Form(default_factory=list),
        language: str = Form("de"),
        frequency: str = Form("daily"),
        send_hour: int = Form(7),
        consent: str = Form(""),
        easy_language: str = Form(""),
        emojis: str = Form(""),
        layout: str = Form("full"),
    ):
        require_csrf(request, csrf)
        lang = lang_or_default(language)
        bucket = client_bucket(secret, "register", client_ip(request))
        if rate_limited(db, bucket, settings.register_rate_per_hour, timedelta(hours=1)):
            return render(request, "index.html", lang, 429, error=t(lang, "error_rate"))
        email = email.strip().lower()
        try:
            prefs = parse_prefs(areas, language, frequency, send_hour, easy_language, emojis, layout)
            if not EMAIL_RE.match(email) or consent != "yes":
                raise ValueError("ungültig")
        except ValueError:
            return render(request, "index.html", lang, 400, error=t(lang, "error_form"))

        sub = db.scalar(select(Subscriber).where(Subscriber.email == email))
        # Gleiche Antwort, egal ob die Adresse schon existiert: verrät nicht, wer abonniert hat.
        if sub is None or not sub.confirmed:
            if sub is None:
                sub = Subscriber(email=email)
                db.add(sub)
                # Nur bei neuer Anmeldung übernehmen: Dritte sollen offene Anmeldungen nicht umstellen können.
                for key, value in prefs.items():
                    setattr(sub, key, value)
            sub.created_at = utcnow()  # Aufräumfrist beginnt mit dem neuen Link
            raw, hashed = new_token()
            sub.confirm_token_hash = hashed
            sub.confirm_token_expires = utcnow() + timedelta(hours=settings.token_valid_hours)
            db.commit()
            link = f"{settings.base_url}/confirm?token={raw}"
            try:
                body = t(lang, "mail_confirm_body", link=link, hours=settings.token_valid_hours)
                send_mail(settings, email, t(lang, "mail_confirm_subject"), body)
            except Exception as exc:  # noqa: BLE001 - Mailfehler dürfen nicht nach außen dringen
                log.error("Bestätigungsmail konnte nicht gesendet werden: %s", type(exc).__name__)
        return render(request, "message.html", lang, message=t(lang, "check_mail", hours=settings.token_valid_hours))

    def _find_by_confirm_token(db: Session, token: str | None) -> Subscriber | None:
        if not token or len(token) > 100:
            return None
        sub = db.scalar(select(Subscriber).where(Subscriber.confirm_token_hash == token_hash(token)))
        if sub is None or sub.confirm_token_expires is None or sub.confirm_token_expires < utcnow():
            return None
        return sub

    @app.get("/confirm", response_class=HTMLResponse)
    def confirm_page(request: Request, token: str | None = None, db: Session = Depends(get_db)):
        # Bestätigung erst per Klick (POST), damit Link-Scanner in Mailprogrammen nichts auslösen.
        sub = _find_by_confirm_token(db, token)
        lang = sub.language if sub else pick_lang(request)
        if sub is None:
            return render(request, "message.html", lang, 400, message=t(lang, "invalid_link"))
        return render(request, "confirm.html", lang, token=token)

    @app.post("/confirm", response_class=HTMLResponse)
    def confirm(request: Request, token: str = Form(""), csrf: str = Form(""), db: Session = Depends(get_db)):
        require_csrf(request, csrf)
        sub = _find_by_confirm_token(db, token)
        if sub is None:
            lang = pick_lang(request)
            return render(request, "message.html", lang, 400, message=t(lang, "invalid_link"))
        sub.confirmed = True
        sub.consent_at = utcnow()
        sub.confirm_token_hash = None
        sub.confirm_token_expires = None
        db.commit()
        token = manage_link(settings, sub).rsplit("/m/", 1)[1]
        return RedirectResponse(f"/m/{token}?ok=1", 303)

    def subscriber_from_token(db: Session, token: str) -> Subscriber:
        parsed = read_manage_token(secret, token)
        sub = db.get(Subscriber, parsed[0]) if parsed else None
        if sub is None or parsed is None or sub.manage_nonce != parsed[1] or not sub.confirmed:
            raise HTTPException(status_code=404)
        return sub

    @app.get("/m/{token}", response_class=HTMLResponse)
    def manage(request: Request, token: str, ok: int = 0, q: str = "", db: Session = Depends(get_db)):
        sub = subscriber_from_token(db, token)
        sources = list(db.scalars(
            select(Source).where(Source.enabled.is_(True), Source.retired.is_(False)).order_by(Source.name)))
        excluded = set(db.scalars(select(SourceExclusion.source_id).where(SourceExclusion.subscriber_id == sub.id)))
        bookmarks = list(db.scalars(
            select(Story).join(Bookmark, Bookmark.story_id == Story.id).where(Bookmark.subscriber_id == sub.id)
        ))
        delivered = list(db.scalars(
            select(Story).join(Delivery, Delivery.story_id == Story.id)
            .where(Delivery.subscriber_id == sub.id).order_by(Delivery.sent_at.desc()).limit(20)
        ))
        upcoming = select_stories(db, sub)  # was das nächste Briefing enthielte: lesbar auch ohne Mail
        results: list[Story] = []
        q = q.strip()[:100]
        if q:
            like = f"%{q}%"
            results = list(db.scalars(
                select(Story).where(Story.status == "freigegeben")
                .where(or_(Story.headline.ilike(like), Story.summary.ilike(like), Story.impact.ilike(like)))
                .order_by(Story.reviewed_at.desc()).limit(30)
            ))
        return render(
            request, "manage.html", sub.language, sub=sub, token=token, easy=sub.easy_language, emojis=sub.emojis,
            sources=sources,
            excluded=excluded,
            bookmarks=bookmarks, delivered=delivered, results=results, q=q, upcoming=upcoming,
            message=t(sub.language, "confirmed") if ok == 1 else (t(sub.language, "saved") if ok == 2 else None),
        )

    @app.post("/m/{token}")
    def manage_save(
        request: Request,
        token: str,
        db: Session = Depends(get_db),
        csrf: str = Form(""),
        areas: list[str] = Form(default_factory=list),
        language: str = Form("de"),
        frequency: str = Form("daily"),
        send_hour: int = Form(7),
        exclude: list[int] = Form(default_factory=list),
        easy_language: str = Form(""),
        emojis: str = Form(""),
        layout: str = Form("full"),
    ):
        require_csrf(request, csrf)
        sub = subscriber_from_token(db, token)
        try:
            prefs = parse_prefs(areas, language, frequency, send_hour, easy_language, emojis, layout)
        except ValueError:
            return RedirectResponse(f"/m/{token}", 303)
        for key, value in prefs.items():
            setattr(sub, key, value)
        valid_sources = set(db.scalars(select(Source.id)))
        db.query(SourceExclusion).filter(SourceExclusion.subscriber_id == sub.id).delete()
        for source_id in set(exclude) & valid_sources:
            db.add(SourceExclusion(subscriber_id=sub.id, source_id=source_id))
        db.commit()
        return RedirectResponse(f"/m/{token}?ok=2", 303)

    @app.post("/m/{token}/story/{story_id}")
    def story_action(
        request: Request, token: str, story_id: int, action: str = Form(""), csrf: str = Form(""),
        db: Session = Depends(get_db),
    ):
        require_csrf(request, csrf)
        sub = subscriber_from_token(db, token)
        story = db.get(Story, story_id)
        if story is None or story.status != "freigegeben":
            raise HTTPException(status_code=404)
        if action in ("up", "down"):
            fb = db.scalar(select(Feedback).where(Feedback.subscriber_id == sub.id, Feedback.story_id == story_id))
            if fb is None:
                fb = Feedback(subscriber_id=sub.id, story_id=story_id, value=0)
                db.add(fb)
            fb.value = 1 if action == "up" else -1
        elif action == "bookmark":
            exists = db.scalar(select(Bookmark).where(Bookmark.subscriber_id == sub.id, Bookmark.story_id == story_id))
            if exists:
                db.delete(exists)
            else:
                db.add(Bookmark(subscriber_id=sub.id, story_id=story_id))
        else:
            raise HTTPException(status_code=400)
        db.commit()
        return RedirectResponse(f"/m/{token}", 303)

    @app.get("/m/{token}/export")
    def export(token: str, db: Session = Depends(get_db)):
        sub = subscriber_from_token(db, token)
        data = {
            "email": sub.email,
            "language": sub.language,
            "areas": sub.areas,
            "frequency": sub.frequency,
            "send_hour": sub.send_hour,
            "easy_language": sub.easy_language,
            "emojis": sub.emojis,
            "layout": sub.layout,
            "consent_at": sub.consent_at.isoformat() if sub.consent_at else None,
            "created_at": sub.created_at.isoformat(),
            "feedback": [
                {"story_id": f.story_id, "value": f.value}
                for f in db.scalars(select(Feedback).where(Feedback.subscriber_id == sub.id))
            ],
            "bookmarks": list(db.scalars(select(Bookmark.story_id).where(Bookmark.subscriber_id == sub.id))),
            "excluded_sources": list(
                db.scalars(select(SourceExclusion.source_id).where(SourceExclusion.subscriber_id == sub.id))
            ),
            "received_stories": list(db.scalars(select(Delivery.story_id).where(Delivery.subscriber_id == sub.id))),
        }
        return Response(
            json.dumps(data, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="meine-daten.json"'},
        )

    @app.post("/m/{token}/delete", response_class=HTMLResponse)
    def delete_me(request: Request, token: str, csrf: str = Form(""), db: Session = Depends(get_db)):
        require_csrf(request, csrf)
        sub = subscriber_from_token(db, token)
        lang = sub.language
        erase_subscriber(db, sub)
        return render(request, "message.html", lang, message=t(lang, "deleted"))

    @app.get("/datenschutz", response_class=HTMLResponse)
    def privacy(request: Request, lang: str | None = None):
        return render(request, "privacy.html", pick_lang(request, lang))

    @app.get("/nutzungsbedingungen", response_class=HTMLResponse)
    def terms(request: Request, lang: str | None = None):
        return render(request, "terms.html", pick_lang(request, lang))

    @app.get("/barrierefreiheit", response_class=HTMLResponse)
    def accessibility(request: Request):
        # Die Erklärung ist rechtlich auf Deutsch vorgeschrieben; lang="de" für Screenreader.
        return render(request, "accessibility.html", "de")

    @app.get("/leichte-sprache", response_class=HTMLResponse)
    def easy_read(request: Request):
        return render(request, "leichte_sprache.html", "de")

    @app.get("/brand.css")
    def brand_stylesheet():
        css = brand_css(make_brand(settings.brand_color, settings.logo_file))
        return Response(css, media_type="text/css; charset=utf-8", headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/brand/logo")
    def brand_logo():
        logo = read_logo(settings.logo_file)
        if logo is None:
            raise HTTPException(status_code=404)
        data, mime = logo
        return Response(data, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/feed.xml")
    def feed(db: Session = Depends(get_db)):
        """Offener RSS-Feed der freigegebenen Meldungen, z. B. für Teams, Mattermost oder Moodle."""
        stories = db.scalars(
            select(Story).where(Story.status == "freigegeben").order_by(Story.reviewed_at.desc()).limit(50)
        )
        title = f"{t(settings.default_language, 'title')} {settings.institution_name}"
        parts = [
            '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>',
            f"<title>{xml_text(title)}</title>",
            f"<link>{xml_text(settings.base_url)}/</link><description>KI-Briefing</description>",
        ]
        for s in stories:
            link = s.items[0].url if s.items else settings.base_url
            body = f"{s.summary}\n\n{s.impact}"
            parts.append(
                f"<item><title>{xml_text(s.headline)}</title><link>{xml_text(link)}</link>"
                f"<guid isPermaLink=\"false\">kib-{s.id}</guid><description>{xml_text(body)}</description>"
                + ("<category>ai-generated-summary</category>" if s.ai_generated else "")
                + "</item>"
            )
        parts.append("</channel></rss>")
        return Response("".join(parts), media_type="application/rss+xml; charset=utf-8")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    # ------------------------------------------------------------------ Redaktion

    def current_admin(request: Request, db: Session) -> AdminUser | None:
        uid = request.session.get("admin_id")
        return db.get(AdminUser, uid) if isinstance(uid, int) else None

    def require_admin(request: Request, db: Session = Depends(get_db)) -> AdminUser:
        admin = current_admin(request, db)
        if admin is None:
            raise HTTPException(status_code=303, headers={"Location": "/admin/login"})
        return admin

    @app.get("/admin/login", response_class=HTMLResponse)
    def login_page(request: Request):
        return render(request, "admin_login.html", settings.default_language)

    @app.post("/admin/login", response_class=HTMLResponse)
    def login(
        request: Request, username: str = Form(""), password: str = Form(""), csrf: str = Form(""),
        db: Session = Depends(get_db),
    ):
        require_csrf(request, csrf)
        bucket = client_bucket(secret, "login", client_ip(request))
        if rate_limited(db, bucket, 20, timedelta(hours=1)):
            return render(request, "admin_login.html", settings.default_language, 429, error="Zu viele Versuche.")
        user = authenticate(db, username.strip()[:120], password[:1000], settings.login_max_attempts,
                            settings.login_lock_minutes)
        if user is None:
            return render(request, "admin_login.html", settings.default_language, 401,
                          error="Anmeldung fehlgeschlagen.")
        request.session.clear()  # neue Sitzung gegen Session Fixation
        request.session["admin_id"] = user.id
        csrf_token(request.session)
        return RedirectResponse("/admin", 303)

    @app.post("/admin/logout")
    def logout(request: Request, csrf: str = Form("")):
        require_csrf(request, csrf)
        request.session.clear()
        return RedirectResponse("/admin/login", 303)

    @app.get("/admin", response_class=HTMLResponse)
    def admin_home(request: Request, status: str = "neu", skipped: int = 0, bereich: str = "", relevanz: str = "",
                   admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
        if status not in ("neu", "freigegeben", "verworfen", "aussortiert"):
            status = "neu"
        bereich = bereich if bereich in AREAS else ""  # nur bekannte Werte, alles andere = kein Filter
        relevanz = relevanz if relevanz in RELEVANCE_LEVELS else ""
        order = ((Story.score.is_(None)), Story.score.desc(), Story.created_at.desc()) \
            if status in ("neu", "aussortiert") else (Story.created_at.desc(),)
        query = select(Story).where(Story.status == status, Story.headline != "")
        if relevanz:
            query = query.where(Story.relevance == relevanz)
        # Bereiche liegen als JSON-Liste vor: in Python filtern, dafür etwas mehr laden
        stories = list(db.scalars(query.order_by(*order).limit(500 if bereich else 100)))
        if bereich:
            stories = [x for x in stories if bereich in (x.areas or [])][:100]
        # Neue Meldungen ohne Entwurf werden gerade aufbereitet und erst danach angezeigt
        in_progress = db.scalar(
            select(func.count()).select_from(Story).where(Story.status == "neu", Story.headline == "")
        ) if status == "neu" else 0
        from kibriefing.jobs import CANCEL, LAST_RUN

        return render(request, "admin_stories.html", settings.default_language, admin=admin, stories=stories,
                      cancelling=CANCEL.is_set() and bool(LAST_RUN.get("running")),
                      status=status, last_run=LAST_RUN, in_progress=in_progress, skipped=max(0, min(skipped, 500)),
                      min_score=settings.filter_min_score, bereich=bereich, relevanz=relevanz)

    @app.post("/admin/fetch")
    def admin_fetch(request: Request, csrf: str = Form(""), admin: AdminUser = Depends(require_admin)):
        import threading

        from kibriefing.jobs import PIPELINE_LOCK, run_pipeline_exclusive

        require_csrf(request, csrf)
        if not PIPELINE_LOCK.locked():
            threading.Thread(target=run_pipeline_exclusive, args=(session_factory, settings), daemon=True).start()
        return RedirectResponse("/admin?status=neu", 303)

    @app.post("/admin/fetch/cancel")
    def admin_fetch_cancel(request: Request, csrf: str = Form(""), admin: AdminUser = Depends(require_admin)):
        from kibriefing.jobs import CANCEL, PIPELINE_LOCK

        require_csrf(request, csrf)
        if PIPELINE_LOCK.locked():
            CANCEL.set()
        return RedirectResponse("/admin?status=neu", 303)

    @app.post("/admin/bulk")
    def admin_bulk(request: Request, csrf: str = Form(""), action: str = Form(""),
                   ids: list[str] = Form(default_factory=list), bereich: str = Form(""), relevanz: str = Form(""),
                   admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
        """Ausgewählte offene Meldungen gemeinsam freigeben oder verwerfen (Auswahl = Redaktionsentscheidung)."""
        require_csrf(request, csrf)
        if action not in ("approve", "reject"):
            raise HTTPException(status_code=400)
        # Filter nach der Aktion beibehalten; nur bekannte Werte gelangen in die Weiterleitung
        back = "/admin?status=neu" + (f"&bereich={bereich}" if bereich in AREAS else "") \
            + (f"&relevanz={relevanz}" if relevanz in RELEVANCE_LEVELS else "")
        story_ids = {int(i) for i in ids[:500] if i.isascii() and i.isdigit() and len(i) < 12}
        if not story_ids:
            return RedirectResponse(back, 303)
        now = utcnow()
        skipped = 0
        for story in db.scalars(select(Story).where(Story.status == "neu", Story.id.in_(story_ids))):
            # Entwürfe ohne KI und ohne Bearbeitung enthalten Platzhalter ("Noch nicht bewertet") -> einzeln prüfen
            if action == "approve" and not (story.headline.strip() and story.areas
                                            and (story.ai_generated or story.edited)):
                skipped += 1
                continue
            story.status = "freigegeben" if action == "approve" else "verworfen"
            story.reviewed_by = admin.username
            story.reviewed_at = now
        db.commit()
        return RedirectResponse(f"{back}&skipped={skipped}" if skipped else back, 303)

    @app.post("/admin/story/{story_id}")
    def admin_story(
        request: Request,
        story_id: int,
        admin: AdminUser = Depends(require_admin),
        db: Session = Depends(get_db),
        csrf: str = Form(""),
        action: str = Form(""),
        headline: str = Form(""),
        summary: str = Form(""),
        impact: str = Form(""),
        summary_easy: str = Form(""),
        relevance: str = Form("mittel"),
        areas: list[str] = Form(default_factory=list),
    ):
        require_csrf(request, csrf)
        story = db.get(Story, story_id)
        if story is None:
            raise HTTPException(status_code=404)
        if action == "restore":
            # Aus "Aussortiert" oder "Verworfen" zurück in die Freigabe; gilt als redaktionell entschieden
            came_from = story.status if story.status in ("aussortiert", "verworfen") else "neu"
            if came_from != "neu":
                story.status, story.edited = "neu", True
                db.commit()
            return RedirectResponse(f"/admin?status={came_from}", 303)  # weiter sichten, wo man war
        if action not in ("approve", "reject", "save"):
            raise HTTPException(status_code=400)
        clean_areas = [a for a in dict.fromkeys(areas) if a in AREAS]
        if action != "reject" and (not headline.strip() or not clean_areas or relevance not in ("hoch", "mittel",
                                                                                                    "niedrig")):
            raise HTTPException(status_code=400, detail="Überschrift, Relevanz und mindestens ein Bereich nötig")
        if action != "reject":
            story.edited = True
            story.headline = headline.strip()[:300]
            story.summary = summary.strip()[:2000]
            story.impact = impact.strip()[:2000]
            story.summary_easy = summary_easy.strip()[:2000]
            story.relevance = relevance
            story.areas = clean_areas
        if action in ("approve", "reject"):
            story.status = "freigegeben" if action == "approve" else "verworfen"
            story.reviewed_by = admin.username
            story.reviewed_at = utcnow()
        db.commit()
        return RedirectResponse("/admin", 303)

    @app.get("/admin/leseransicht", response_class=HTMLResponse)
    def admin_reader_view(request: Request, bereich: list[str] = Query(default_factory=list), einfach: str = "",
                          admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
        """Vorschau aus Sicht der Abonnierenden, auch ohne Mailversand (nichts wird gespeichert)."""
        picked = [a for a in dict.fromkeys(bereich[:20]) if a in AREAS] or list(AREAS)
        reader = Subscriber(areas=picked, easy_language=einfach == "1", emojis=True)  # nur im Speicher
        stories = select_stories(db, reader)
        return render(request, "admin_reader.html", settings.default_language, admin=admin, reader_view=True,
                      stories=stories, picked=picked, easy=reader.easy_language, emojis=True,
                      lookback=LOOKBACK_DAYS, max_stories=MAX_STORIES_PER_MAIL)

    @app.get("/admin/sources", response_class=HTMLResponse)
    def admin_sources(request: Request, admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db),
                      error: str = ""):
        sources = list(db.scalars(select(Source).where(Source.retired.is_(False)).order_by(Source.name)))
        return render(request, "admin_sources.html", settings.default_language, admin=admin, sources=sources,
                      error=error[:200])

    @app.post("/admin/sources/{source_id}/toggle")
    def admin_toggle_source(request: Request, source_id: int, csrf: str = Form(""),
                            admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
        require_csrf(request, csrf)
        src = db.get(Source, source_id)
        if src is None or src.retired:
            raise HTTPException(status_code=404)
        src.enabled = not src.enabled
        db.commit()
        return RedirectResponse("/admin/sources", 303)

    @app.post("/admin/sources")
    def admin_add_source(
        request: Request,
        admin: AdminUser = Depends(require_admin),
        db: Session = Depends(get_db),
        csrf: str = Form(""),
        name: str = Form(""),
        url: str = Form(""),
        kind: str = Form("rss"),
        category: str = Form("fachmedium"),
        areas: list[str] = Form(default_factory=list),
        item_selector: str = Form(""),
        title_selector: str = Form(""),
    ):
        require_csrf(request, csrf)
        key = "eigen-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
        entry = {
            "key": key, "name": name.strip()[:200], "url": url.strip(), "kind": kind, "category": category,
            "areas": [a for a in areas if a in AREAS],
            "selectors": {k: v for k, v in {"item": item_selector.strip()[:200],
                                            "title": title_selector.strip()[:200]}.items() if v},
        }
        try:
            validate_source_entry(entry)
            if db.scalar(select(Source).where(Source.key == key)):
                raise ValueError("Eine Quelle mit diesem Namen existiert bereits")
        except ValueError as exc:
            return RedirectResponse(f"/admin/sources?error={quote(str(exc)[:150])}", 303)
        db.add(Source(**entry, custom=True, language=settings.default_language))
        db.commit()
        return RedirectResponse("/admin/sources", 303)

    # ------------------------------------------------------------------ Einrichtung

    def setup_open(db: Session) -> bool:
        return app.state.setup_token_hash is not None and db.scalar(select(AdminUser)) is None

    def setup_token_ok(token: str | None) -> bool:
        expected = app.state.setup_token_hash
        return bool(token) and expected is not None and hmac.compare_digest(token_hash(token[:200]), expected)

    @app.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request, token: str | None = None, db: Session = Depends(get_db)):
        if not setup_open(db) or not setup_token_ok(token):
            raise HTTPException(status_code=404)
        return render(request, "setup_start.html", settings.default_language, token=token)

    @app.post("/setup", response_class=HTMLResponse)
    def setup_create_admin(
        request: Request, db: Session = Depends(get_db), csrf: str = Form(""), token: str = Form(""),
        username: str = Form(""), password: str = Form(""), password2: str = Form(""),
    ):
        require_csrf(request, csrf)
        if not setup_open(db) or not setup_token_ok(token):
            raise HTTPException(status_code=404)
        username = username.strip()
        error = None
        if not re.fullmatch(r"[A-Za-z0-9._-]{3,60}", username):
            error = "Benutzername: 3 bis 60 Zeichen, nur Buchstaben, Ziffern, Punkt, Binde- und Unterstrich."
        elif password != password2:
            error = "Die Passwörter stimmen nicht überein."
        else:
            try:
                pw_hash = hash_password(password[:1000])
            except ValueError as exc:
                error = str(exc)
        if error:
            return render(request, "setup_start.html", settings.default_language, 400, token=token, error=error)
        user = AdminUser(username=username, password_hash=pw_hash)
        db.add(user)
        db.commit()
        app.state.setup_token_hash = None
        (settings.data_dir / SETUP_URL_FILE).unlink(missing_ok=True)
        request.session.clear()
        request.session["admin_id"] = user.id
        csrf_token(request.session)
        return RedirectResponse("/admin/einrichtung/1", 303)

    def wizard_render(request: Request, step: int, admin: AdminUser, db: Session, status_code: int = 200, **ctx):
        order = ["offiziell", "netzwerk", "wissenschaft", "preprint", "fachmedium", "anbieter"]
        sources = sorted(db.scalars(select(Source).where(Source.retired.is_(False))), key=lambda x: (
            order.index(x.category) if x.category in order else 99, x.name.lower())) if step == 5 else []
        locked = {f: env_locked(f) for f in (
            "institution_name", "state", "profile", "base_url", "default_language", "brand_color", "logo_file",
            "llm_provider", "llm_model", "llm_base_url", "llm_api_key", "smtp_host", "smtp_port", "smtp_user",
            "smtp_password", "smtp_starttls", "mail_from", "filter_keywords", "filter_min_score",
            "max_new_per_source", "max_llm_per_run")}
        return render(request, "admin_setup.html", settings.default_language, status_code, admin=admin, step=step,
                      s=settings, states=STATES, locked=locked,
                      wizard_groups=[(c, [x for x in sources if x.category == c])
                                     for c in dict.fromkeys(x.category for x in sources)],
                      has_secret={f: bool(getattr(settings, f).get_secret_value()) for f in SECRET_FIELDS},
                      llm_choice=llm_choice(settings), **ctx)

    @app.get("/admin/einrichtung/{step}", response_class=HTMLResponse)
    def wizard(request: Request, step: int, admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db),
               ok: int = 0):
        if not 1 <= step <= 6:
            raise HTTPException(status_code=404)
        return wizard_render(request, step, admin, db, message="Gespeichert." if ok else None)

    @app.post("/admin/einrichtung/testmail", response_class=HTMLResponse)
    def wizard_testmail(request: Request, admin: AdminUser = Depends(require_admin), db: Session = Depends(get_db),
                        csrf: str = Form(""), to: str = Form("")):
        require_csrf(request, csrf)
        to = to.strip()
        if not EMAIL_RE.match(to):
            return wizard_render(request, 4, admin, db, 400, error="Bitte eine gültige Adresse für die Testmail.")
        try:
            send_mail(settings, to, f"Testmail · {t(settings.default_language, 'title')}",
                      "Der Mailversand des KI-Briefings funktioniert.")
        except Exception as exc:  # noqa: BLE001 - Fehler des Mailservers verständlich anzeigen
            log.warning("Testmail fehlgeschlagen: %s", type(exc).__name__)
            detail = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
            return wizard_render(request, 4, admin, db, 400, error=f"Testmail fehlgeschlagen: {detail}")
        return wizard_render(request, 4, admin, db, message=f"Testmail an {to} verschickt.")

    @app.post("/admin/einrichtung/{step}", response_class=HTMLResponse)
    async def wizard_save(request: Request, step: int, admin: AdminUser = Depends(require_admin),
                          db: Session = Depends(get_db), logo: UploadFile | None = File(None)):
        form = await request.form()
        require_csrf(request, str(form.get("csrf", "")))
        if not 1 <= step <= 5:
            raise HTTPException(status_code=404)

        def text(name: str) -> str:
            if env_locked(name):  # gesperrte Felder sendet der Browser nicht mit: aktuellen Wert nehmen
                value = getattr(settings, name, "")
                return str(value).lower() if isinstance(value, bool) else str(value)
            value = form.get(name, "")
            return value if isinstance(value, str) else ""

        updates: dict[str, object] = {}
        try:
            if step == 1:
                if text("state") and text("state") not in STATES:
                    raise ValueError("Unbekanntes Bundesland")
                if not text("institution_name").strip():
                    raise ValueError("Bitte den Namen der Hochschule angeben")
                if text("default_language") not in ("de", "en"):
                    raise ValueError("Unbekannte Sprache")
                updates = {"institution_name": text("institution_name"), "state": text("state"),
                           "profile": text("profile"), "base_url": text("base_url"),
                           "default_language": text("default_language")}
            elif step == 2:
                color = text("brand_color").strip().lower()
                if normalize_color(color) != color:
                    raise ValueError("Farbe bitte als Hex-Wert, z. B. #1a56b8")
                updates["brand_color"] = color
                # Neues Logo hat Vorrang vor "Logo entfernen" (beides angekreuzt = austauschen)
                if logo is not None and logo.filename:
                    data = await logo.read(MAX_LOGO_BYTES + 1)
                    mime = logo_type(data)
                    if len(data) > MAX_LOGO_BYTES or mime is None:
                        raise ValueError("Logo bitte als PNG oder JPEG, höchstens 300 KB")
                    target = settings.data_dir / ("logo.png" if mime == "image/png" else "logo.jpg")
                    target.write_bytes(data)
                    updates["logo_file"] = str(target)
                elif text("remove_logo") == "yes":
                    updates["logo_file"] = ""
            elif step == 3:
                choice = text("llm_provider")
                if choice not in ("none", "ollama", "openai_compatible", "anthropic", *LLM_PRESETS):
                    raise ValueError("Unbekannter Anbieter")
                if text("llm_model") and not re.fullmatch(r"[\w.:/@-]{1,100}", text("llm_model")):
                    raise ValueError("Modellname enthält ungültige Zeichen")
                llm_url = text("llm_base_url").strip()
                model = text("llm_model").strip()
                key = text("llm_api_key") or settings.llm_api_key.get_secret_value()
                if choice in LLM_PRESETS:
                    llm_url, default_model, prefixes, key_prefix = LLM_PRESETS[choice]
                    if not model.lower().startswith(prefixes):
                        model = default_model
                    if key and not key.startswith(key_prefix):
                        name = "Google Gemini" if choice == "gemini" else "OpenAI"
                        raise ValueError(f"Dieser Schlüssel passt nicht zu {name}. Bitte den Schlüssel neu einfügen "
                                         "oder den passenden Anbieter wählen.")
                    choice = "openai_compatible"
                elif choice == "anthropic" and not model.lower().startswith("claude"):
                    model = ""  # Standardmodell von Claude
                if llm_url and not llm_url.startswith(("http://", "https://")):
                    raise ValueError("Adresse des Sprachmodells muss mit http:// oder https:// beginnen")
                provider = choice
                if provider in ("ollama", "openai_compatible") and not llm_url:
                    raise ValueError("Für diesen Anbieter bitte die Adresse eintragen, "
                                     "z. B. https://generativelanguage.googleapis.com/v1beta/openai für Gemini")
                if provider == "anthropic" and key and not key.startswith("sk-ant-"):
                    raise ValueError("Dieser Schlüssel stammt nicht von Anthropic. Für Gemini, OpenAI oder eine "
                                     "Hochschul-KI bitte „Hochschul-KI oder kompatibler Dienst“ wählen.")
                if provider == "openai_compatible" and key.startswith("sk-ant-"):
                    raise ValueError("Das ist ein Anthropic-Schlüssel. Bitte „Claude (Anthropic)“ wählen.")
                updates = {"llm_provider": provider, "llm_model": model,
                           "llm_base_url": llm_url}
                if text("llm_api_key"):
                    updates["llm_api_key"] = text("llm_api_key")
            elif step == 4:
                mail_from = text("mail_from").strip()
                if mail_from and not EMAIL_RE.match(mail_from):
                    raise ValueError("Absenderadresse ist ungültig")
                host = text("smtp_host").strip()
                if host and not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
                    raise ValueError("Mailserver bitte als Hostname, z. B. smtp.hs-beispiel.de")
                updates = {"smtp_host": host, "smtp_port": int(text("smtp_port") or 587),
                           "smtp_user": text("smtp_user"), "smtp_starttls": text("smtp_starttls") == "yes",
                           "mail_from": mail_from}
                if text("smtp_password"):
                    updates["smtp_password"] = text("smtp_password")
            elif step == 5:
                def number(name: str, label: str) -> int:
                    raw = text(name).strip()
                    if not raw:  # leer gelassen = bisherigen Wert behalten
                        return int(getattr(settings, name))
                    if not (raw.isascii() and raw.isdigit() and len(raw) <= 3):
                        raise ValueError(f"{label}: bitte eine ganze Zahl eintragen")
                    return int(raw)

                keywords = text("filter_keywords") if "filter_keywords" in form else settings.filter_keywords
                updates = {"filter_keywords": keywords[:15000],
                           "filter_min_score": number("filter_min_score", "Mindest-Relevanz"),
                           "max_new_per_source": number("max_new_per_source", "Meldungen je Quelle"),
                           "max_llm_per_run": number("max_llm_per_run", "KI-Prüfungen je Abruf"),
                           "setup_done": True}
                enabled = {int(v) for v in form.getlist("enabled")
                           if isinstance(v, str) and v.isascii() and v.isdigit() and len(v) < 12}
                for src in db.scalars(select(Source).where(Source.retired.is_(False))):
                    src.enabled = src.id in enabled
            updates = {k: v for k, v in updates.items() if not env_locked(k)}
            if updates:
                save_overrides(settings, updates)
            db.commit()  # Quellen erst speichern, wenn auch die Einstellungen gültig sind
            make_brand.cache_clear()
        except ValueError as exc:
            db.rollback()
            message = str(exc).splitlines()[0][:200]
            if "validation error" in message:
                message = "Bitte die Eingaben prüfen: " + str(exc).splitlines()[-2].strip()[:150]
            return wizard_render(request, step, admin, db, 400, error=message)
        return RedirectResponse(f"/admin/einrichtung/{step + 1}?ok=1", 303)

    return app


_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def xml_text(value: str) -> str:
    """Escaped Text für XML und entfernt Steuerzeichen, die XML 1.0 verbietet."""
    return xml_escape(_XML_INVALID.sub("", value))


def erase_subscriber(db: Session, sub: Subscriber) -> None:
    """Löscht eine Person mit allen zugehörigen Daten (Art. 17 DSGVO)."""
    for model in (Feedback, Bookmark, SourceExclusion, Delivery):
        db.query(model).filter(model.subscriber_id == sub.id).delete()
    db.delete(sub)
    db.commit()
