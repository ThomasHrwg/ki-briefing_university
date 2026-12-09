"""Datenmodell. Personenbezogene Daten liegen nur in Subscriber, Feedback, SourceExclusion und AdminUser."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Speichert Zeitpunkte als UTC und liefert sie immer mit Zeitzone zurück (SQLite kennt keine Zonen)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Zeitpunkte müssen eine Zeitzone haben")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(10))  # "rss" | "html"
    # offiziell | netzwerk | wissenschaft | preprint | fachmedium | anbieter
    category: Mapped[str] = mapped_column(String(40))
    areas: Mapped[list[str]] = mapped_column(JSON, default=list)
    selectors: Mapped[dict] = mapped_column(JSON, default=dict)
    language: Mapped[str] = mapped_column(String(5), default="de")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    custom: Mapped[bool] = mapped_column(Boolean, default=False)  # von der Hochschule ergänzt
    ai_focus: Mapped[bool] = mapped_column(Boolean, default=False)  # reine KI-Quelle: kein Stichwort-Filter
    # Aus der kuratierten Liste entfernt: wird nicht mehr abgerufen und nicht mehr angeboten, Verlauf bleibt
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    last_ok_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(String(300))


class Item(Base):
    """Eine einzelne Meldung, wie sie von einer Quelle kam (unverändert, bereinigt)."""

    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("source_id", "url"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    url: Mapped[str] = mapped_column(String(1000))
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    story_id: Mapped[int | None] = mapped_column(ForeignKey("stories.id"))
    source: Mapped[Source] = relationship()
    story: Mapped[Story | None] = relationship(back_populates="items")


class Story(Base):
    """Bündel gleicher Meldungen aus verschiedenen Quellen (Deduplizierung + Verifikation)."""

    __tablename__ = "stories"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    items: Mapped[list[Item]] = relationship(back_populates="story")
    # KI-Aufbereitung (von der Redaktion editierbar)
    headline: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    impact: Mapped[str] = mapped_column(Text, default="")
    summary_easy: Mapped[str] = mapped_column(Text, default="")  # Fassung in einfacher Sprache
    relevance: Mapped[str] = mapped_column(String(10), default="mittel")  # hoch | mittel | niedrig
    areas: Mapped[list[str]] = mapped_column(JSON, default=list)
    language: Mapped[str] = mapped_column(String(5), default="de")
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    # Von der Redaktion bearbeitet: wird nie automatisch neu entworfen
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    # Relevanzprüfung durch das Sprachmodell (0-10) mit Begründung; None = noch nicht geprüft
    score: Mapped[int | None] = mapped_column(Integer)
    score_reason: Mapped[str] = mapped_column(String(300), default="")
    # Redaktionsstatus: neu -> freigegeben | verworfen; aussortiert = von der KI als wenig relevant eingestuft
    status: Mapped[str] = mapped_column(String(12), default="neu")
    reviewed_by: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    @property
    def source_names(self) -> list[str]:
        return sorted({i.source.name for i in self.items})

    @property
    def confirmed(self) -> bool:
        """Bestätigt, sobald mindestens zwei unabhängige Quellen berichten."""
        return len({i.source_id for i in self.items}) >= 2

    @property
    def preprint_only(self) -> bool:
        return all(i.source.category == "preprint" for i in self.items)


class Subscriber(Base):
    __tablename__ = "subscribers"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    language: Mapped[str] = mapped_column(String(5), default="de")
    areas: Mapped[list[str]] = mapped_column(JSON, default=list)
    frequency: Mapped[str] = mapped_column(String(10), default="daily")  # daily | weekly
    send_hour: Mapped[int] = mapped_column(Integer, default=7)
    easy_language: Mapped[bool] = mapped_column(Boolean, default=False)
    emojis: Mapped[bool] = mapped_column(Boolean, default=True)
    layout: Mapped[str] = mapped_column(String(10), default="full")  # full | short
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    # Tokens nur als SHA-256-Hash
    confirm_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    confirm_token_expires: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Zufallswert im signierten Verwaltungslink; neu würfeln macht alte Links ungültig.
    manage_nonce: Mapped[str] = mapped_column(String(32), default=lambda: secrets.token_hex(16))
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (UniqueConstraint("subscriber_id", "story_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscriber_id: Mapped[int] = mapped_column(ForeignKey("subscribers.id", ondelete="CASCADE"))
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"))
    value: Mapped[int] = mapped_column(Integer)  # +1 | -1


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (UniqueConstraint("subscriber_id", "story_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscriber_id: Mapped[int] = mapped_column(ForeignKey("subscribers.id", ondelete="CASCADE"))
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"))


class SourceExclusion(Base):
    __tablename__ = "source_exclusions"
    __table_args__ = (UniqueConstraint("subscriber_id", "source_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscriber_id: Mapped[int] = mapped_column(ForeignKey("subscribers.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))


class Delivery(Base):
    """Merkt sich, welche Meldung an wen ging, damit niemand eine Meldung doppelt bekommt."""

    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("subscriber_id", "story_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    subscriber_id: Mapped[int] = mapped_column(ForeignKey("subscribers.id", ondelete="CASCADE"))
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"))
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class AdminUser(Base):
    __tablename__ = "admin_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime())


class RateEvent(Base):
    """Zählt Anfragen für Rate Limiting. Speichert nur einen gesalzenen Hash, keine IP-Adresse."""

    __tablename__ = "rate_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    bucket: Mapped[str] = mapped_column(String(80), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, index=True)


def _add_missing_columns(engine) -> None:
    """Einfache Migration: neue Spalten in bestehenden Datenbanken ergänzen (nur Hinzufügen, nie Löschen)."""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                col_type = column.type.compile(engine.dialect)
                default = column.default.arg if column.default is not None and column.default.is_scalar else None
                if isinstance(default, bool):
                    default_sql = f" DEFAULT {int(default)} NOT NULL"
                elif isinstance(default, int):
                    default_sql = f" DEFAULT {default} NOT NULL"
                elif isinstance(default, str):
                    escaped = default.replace("'", "''")
                    default_sql = f" DEFAULT '{escaped}' NOT NULL"
                else:
                    default_sql = ""
                # Tabellen- und Spaltennamen stammen aus dem eigenen Modell, nicht aus Eingaben.
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}{default_sql}'))


def make_sessionmaker(database_url: str) -> sessionmaker:
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    return sessionmaker(engine, expire_on_commit=False)
