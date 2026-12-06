"""Passwörter, Tokens, CSRF und Rate Limiting."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from kibriefing.models import AdminUser, RateEvent, utcnow

_hasher = PasswordHasher()  # Argon2id mit sicheren Standardparametern
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))

MIN_PASSWORD_LENGTH = 12


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen haben")
    return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Prüft in konstanter Zeit, auch wenn der Benutzer nicht existiert."""
    try:
        return _hasher.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def authenticate(db: Session, username: str, password: str, max_attempts: int, lock_minutes: int) -> AdminUser | None:
    user = db.scalar(select(AdminUser).where(AdminUser.username == username))
    now = utcnow()
    if user is not None and user.locked_until and user.locked_until > now:
        verify_password(None, password)  # gleiche Laufzeit wie ein echter Versuch
        return None
    if verify_password(user.password_hash if user else None, password) and user is not None:
        user.failed_logins = 0
        user.locked_until = None
        db.commit()
        return user
    if user is not None:
        user.failed_logins += 1
        if user.failed_logins >= max_attempts:
            user.locked_until = now + timedelta(minutes=lock_minutes)
            user.failed_logins = 0
        db.commit()
    return None


def new_token() -> tuple[str, str]:
    """Erzeugt ein zufälliges Token. Gespeichert wird nur der Hash."""
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def manage_serializer(secret: str) -> URLSafeSerializer:
    return URLSafeSerializer(secret, salt="manage-subscription")


def make_manage_token(secret: str, subscriber_id: int, nonce: str) -> str:
    return manage_serializer(secret).dumps({"sid": subscriber_id, "n": nonce})


def read_manage_token(secret: str, token: str) -> tuple[int, str] | None:
    """Gibt (subscriber_id, nonce) zurück. Der Aufrufer muss die Nonce mit der Datenbank vergleichen."""
    try:
        data = manage_serializer(secret).loads(token)
    except BadSignature:
        return None
    if not isinstance(data, dict):
        return None
    sid, nonce = data.get("sid"), data.get("n")
    if not isinstance(sid, int) or not isinstance(nonce, str):
        return None
    return sid, nonce


def csrf_token(session: dict) -> str:
    token = session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf"] = token
    return token


def csrf_valid(session: dict, submitted: str | None) -> bool:
    expected = session.get("csrf")
    return bool(expected and submitted and hmac.compare_digest(expected, submitted))


def client_bucket(secret: str, purpose: str, client_ip: str) -> str:
    """Pseudonymisiert die IP mit einem geheimen Schlüssel. Die IP selbst wird nie gespeichert."""
    digest = hmac.new(secret.encode(), client_ip.encode(), hashlib.sha256).hexdigest()[:24]
    return f"{purpose}:{digest}"


def rate_limited(db: Session, bucket: str, limit: int, window: timedelta) -> bool:
    """True, wenn das Limit erreicht ist. Zählt sonst den Aufruf."""
    since = utcnow() - window
    count = db.scalar(select(func.count()).select_from(RateEvent).where(
        RateEvent.bucket == bucket, RateEvent.created_at >= since
    ))
    if count and count >= limit:
        return True
    db.add(RateEvent(bucket=bucket))
    db.commit()
    return False


def purge_rate_events(db: Session, older_than: timedelta = timedelta(days=1)) -> None:
    db.execute(delete(RateEvent).where(RateEvent.created_at < utcnow() - older_than))
    db.commit()
