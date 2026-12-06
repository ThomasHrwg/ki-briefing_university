"""Auswahl der Meldungen pro Person und Versand per E-Mail."""

from __future__ import annotations

import logging
import smtplib
import ssl
from collections import Counter
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from zoneinfo import ZoneInfo

from jinja2 import Environment, PackageLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.orm import Session

from kibriefing.branding import (
    AREA_COLORS,
    AREA_EMOJI,
    CONFIRMED_COLORS,
    RELEVANCE_COLORS,
    RELEVANCE_EMOJI,
    UNCONFIRMED_COLORS,
    brand_version,
    make_brand,
)
from kibriefing.config import Settings
from kibriefing.i18n import AREA_LABELS, lang_or_default, t
from kibriefing.models import Delivery, Feedback, SourceExclusion, Story, Subscriber, utcnow
from kibriefing.security.auth import make_manage_token

log = logging.getLogger(__name__)

RELEVANCE_WEIGHT = {"hoch": 3.0, "mittel": 2.0, "niedrig": 1.0}
MAX_STORIES_PER_MAIL = 8
LOOKBACK_DAYS = 8

_env = Environment(
    loader=PackageLoader("kibriefing", "web/templates"),
    autoescape=select_autoescape(["html"], default=True),
)
# Klartext-Mail: kein HTML-Escaping, sonst werden Links mit "&" unbrauchbar.
_text_env = Environment(loader=PackageLoader("kibriefing", "web/templates"), autoescape=False)  # noqa: S701  # nosec B701


def area_preferences(db: Session, subscriber_id: int) -> Counter:
    """Lernt aus Daumen hoch/runter, welche Bereiche einer Person wichtiger sind."""
    prefs: Counter = Counter()
    rows = db.execute(
        select(Feedback.value, Story.areas).join(Story, Story.id == Feedback.story_id).where(
            Feedback.subscriber_id == subscriber_id
        )
    )
    for value, areas in rows:
        for area in areas or []:
            prefs[area] += value
    return prefs


def select_stories(db: Session, sub: Subscriber) -> list[Story]:
    since = utcnow() - timedelta(days=LOOKBACK_DAYS)
    delivered = set(db.scalars(select(Delivery.story_id).where(Delivery.subscriber_id == sub.id)))
    excluded = set(db.scalars(select(SourceExclusion.source_id).where(SourceExclusion.subscriber_id == sub.id)))
    prefs = area_preferences(db, sub.id)
    wanted = set(sub.areas)
    candidates: list[tuple[float, Story]] = []
    for story in db.scalars(select(Story).where(Story.status == "freigegeben", Story.reviewed_at >= since)):
        if story.id in delivered or not (wanted & set(story.areas)):
            continue
        if all(item.source_id in excluded for item in story.items):
            continue
        # Begrenzter Einfluss der Personalisierung, damit Wichtiges nicht verschwindet.
        boost = max(-1.5, min(1.5, sum(prefs.get(a, 0) for a in story.areas) * 0.25))
        score = RELEVANCE_WEIGHT.get(story.relevance, 2.0) + boost + (0.5 if story.confirmed else 0)
        candidates.append((score, story))
    candidates.sort(key=lambda pair: (-pair[0], -pair[1].id))
    return [story for _, story in candidates[:MAX_STORIES_PER_MAIL]]


def manage_link(settings: Settings, sub: Subscriber) -> str:
    token = make_manage_token(settings.secret_key.get_secret_value(), sub.id, sub.manage_nonce)
    return f"{settings.base_url}/m/{token}"


def is_due(sub: Subscriber, now: datetime, tz: ZoneInfo) -> bool:
    local = now.astimezone(tz)
    if local.hour != sub.send_hour or local.weekday() >= 5:
        return False
    if sub.frequency == "weekly" and local.weekday() != 0:
        return False
    if sub.last_sent_at is None:
        return True
    min_gap = timedelta(days=6) if sub.frequency == "weekly" else timedelta(hours=20)
    return now - sub.last_sent_at >= min_gap


def render_briefing(settings: Settings, sub: Subscriber, stories: list[Story]) -> tuple[str, str, str]:
    lang = lang_or_default(sub.language)
    manage_url = manage_link(settings, sub)
    brand = make_brand(settings.brand_color, settings.logo_file)
    local_now = utcnow().astimezone(ZoneInfo(settings.timezone))
    ctx = {
        "easy": sub.easy_language,
        "emojis": sub.emojis,
        "layout": sub.layout,
        "brand": brand,
        "logo_url": (f"{settings.base_url}/brand/logo?v={brand_version(settings.brand_color, settings.logo_file)}"
                     if brand.has_logo else None),
        "date_label": local_now.strftime("%d.%m.%Y") if lang == "de" else local_now.strftime("%d %b %Y"),
        "rel_colors": RELEVANCE_COLORS,
        "rel_emoji": RELEVANCE_EMOJI,
        "area_emoji": AREA_EMOJI,
        "area_colors": AREA_COLORS,
        "unc_colors": UNCONFIRMED_COLORS,
        "ok_colors": CONFIRMED_COLORS,
        "lang": lang,
        "t": lambda key, **kw: t(lang, key, **kw),
        "areas": AREA_LABELS[lang],
        "stories": stories,
        "institution": settings.institution_name,
        "manage_url": manage_url,
        "base_url": settings.base_url,
    }
    subject = t(lang, "mail_subject", institution=settings.institution_name, count=len(stories))
    html = _env.get_template("mail_briefing.html").render(ctx)
    text = _text_env.get_template("mail_briefing.txt").render(ctx)
    return subject, text, html


def send_mail(settings: Settings, to: str, subject: str, text: str, html: str | None = None,
              list_unsubscribe: str | None = None) -> None:
    if not settings.smtp_host or not settings.mail_from:
        raise RuntimeError("SMTP ist nicht konfiguriert (KIB_SMTP_HOST, KIB_MAIL_FROM)")
    msg = EmailMessage()
    msg["Subject"] = subject.replace("\n", " ")
    msg["From"] = formataddr((t(settings.default_language, "title"), settings.mail_from))
    msg["To"] = to
    msg["Message-ID"] = make_msgid()
    # Maschinenlesbarer Hinweis auf KI-Inhalte (Art. 50 Abs. 2 AI Act)
    msg["X-AI-Generated"] = "partially; summaries drafted by AI, reviewed by human editors"
    if list_unsubscribe:
        msg["List-Unsubscribe"] = f"<{list_unsubscribe}>"
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=30)
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
    with server:
        if settings.smtp_port != 465 and settings.smtp_starttls:
            server.starttls(context=context)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        server.send_message(msg)


def deliver_due(db: Session, settings: Settings, now: datetime | None = None, sender=send_mail) -> int:
    """Verschickt fällige Briefings. Gibt die Zahl der versendeten Mails zurück."""
    now = now or utcnow()
    tz = ZoneInfo(settings.timezone)
    sent = 0
    for sub in db.scalars(select(Subscriber).where(Subscriber.confirmed.is_(True))):
        if not is_due(sub, now, tz):
            continue
        stories = select_stories(db, sub)
        if not stories:
            continue
        subject, text, html = render_briefing(settings, sub, stories)
        manage_url = manage_link(settings, sub)
        try:
            sender(settings, sub.email, subject, text, html, list_unsubscribe=manage_url)
        except (OSError, smtplib.SMTPException, RuntimeError) as exc:
            log.error("Versand an Abonnent %s fehlgeschlagen: %s", sub.id, type(exc).__name__)
            continue
        for story in stories:
            db.add(Delivery(subscriber_id=sub.id, story_id=story.id))
        sub.last_sent_at = now
        db.commit()
        sent += 1
    return sent
