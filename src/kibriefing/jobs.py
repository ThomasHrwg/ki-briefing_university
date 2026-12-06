"""Wiederkehrende Aufgaben: Abruf, Aufbereitung, Versand, Aufräumen."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from kibriefing.config import Settings
from kibriefing.delivery import deliver_due
from kibriefing.models import Story, Subscriber, utcnow
from kibriefing.pipeline.ingest import cluster_items, ingest_all, load_sources_file, sync_sources
from kibriefing.pipeline.llm import draft_story, make_client
from kibriefing.security.auth import purge_rate_events

log = logging.getLogger(__name__)


MAX_REDRAFT_PER_RUN = 40


def run_pipeline(db: Session, settings: Settings) -> dict:
    """Abruf -> Bündeln -> KI-Entwurf für neue Stories. Versand passiert erst nach Freigabe."""
    new_items = ingest_all(db, settings)
    new_stories = cluster_items(db, settings)
    client = make_client(settings)
    drafted = 0
    for story in db.scalars(select(Story).where(Story.status == "neu", Story.headline == "")):
        draft_story(story, settings, client)
        drafted += 1
        db.commit()
    if client is not None:
        # Offene Entwürfe ohne KI (z. B. vor Einrichtung des Sprachmodells) nachträglich aufbereiten,
        # aber nie, was die Redaktion schon bearbeitet hat. Begrenzt, um Kosten planbar zu halten.
        pending = db.scalars(
            select(Story)
            .where(Story.status == "neu", Story.ai_generated.is_(False), Story.edited.is_(False))
            .order_by(Story.created_at.desc())
            .limit(MAX_REDRAFT_PER_RUN)
        ).all()
        for story in pending:
            draft_story(story, settings, client)
            drafted += 1
            db.commit()
    log.info("Pipeline: %s neue Meldungen, %s neue Stories, %s Entwürfe", new_items, new_stories, drafted)
    return {"items": new_items, "stories": new_stories, "drafted": drafted}


PIPELINE_LOCK = threading.Lock()
LAST_RUN: dict = {}


def run_pipeline_exclusive(factory: sessionmaker, settings: Settings) -> bool:
    """Startet einen Abruf, außer es läuft schon einer. Gibt False zurück, wenn belegt."""
    if not PIPELINE_LOCK.acquire(blocking=False):
        return False
    try:
        LAST_RUN.update(running=True, started=utcnow(), result=None, error=None)
        with factory() as db:
            LAST_RUN["result"] = run_pipeline(db, settings)
    except Exception as exc:  # noqa: BLE001 - Fehler anzeigen statt Dienst zu stoppen
        log.exception("Abruf fehlgeschlagen")
        LAST_RUN["error"] = type(exc).__name__
    finally:
        LAST_RUN.update(running=False, finished=utcnow())
        PIPELINE_LOCK.release()
    return True


def cleanup(db: Session, settings: Settings) -> None:
    """Datensparsamkeit: unbestätigte Anmeldungen und Rate-Limit-Einträge löschen."""
    cutoff = utcnow() - timedelta(days=settings.unconfirmed_retention_days)
    db.execute(delete(Subscriber).where(Subscriber.confirmed.is_(False), Subscriber.created_at < cutoff))
    db.commit()
    purge_rate_events(db)


def sync_from_file(db: Session, settings: Settings) -> None:
    if settings.sources_file.exists():
        sync_sources(db, load_sources_file(settings.sources_file))


def start_scheduler(factory: sessionmaker, settings: Settings):
    from apscheduler.schedulers.background import BackgroundScheduler

    def with_db(fn):
        def run():
            db = factory()
            try:
                fn(db, settings)
            except Exception:  # noqa: BLE001 - ein fehlgeschlagener Lauf darf den Dienst nicht stoppen
                log.exception("Job %s fehlgeschlagen", fn.__name__)
            finally:
                db.close()
        return run

    scheduler = BackgroundScheduler(timezone=settings.timezone)
    # Abruf alle 2 Stunden zwischen 5 und 21 Uhr, Versand jede Stunde zur vollen Stunde.
    scheduler.add_job(run_pipeline_exclusive, "cron", args=[factory, settings], hour="5-21/2", minute=5,
                      id="pipeline")
    scheduler.add_job(with_db(deliver_due), "cron", minute=0, id="deliver")
    scheduler.add_job(with_db(cleanup), "cron", hour=3, minute=30, id="cleanup")
    scheduler.start()
    return scheduler
