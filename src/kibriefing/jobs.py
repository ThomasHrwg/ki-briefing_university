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
MAX_LLM_FAILURES = 3  # danach keine weiteren Anfragen in diesem Lauf (spart Wartezeit und Kosten)
CANCEL = threading.Event()  # "Abruf abbrechen": KI-Aufbereitung endet nach der laufenden Meldung


def run_pipeline(db: Session, settings: Settings) -> dict:
    """Abruf -> Bündeln -> KI-Entwurf für neue Stories. Versand passiert erst nach Freigabe."""
    new_items = ingest_all(db, settings)
    new_stories = cluster_items(db, settings)
    client = make_client(settings)
    drafted = 0
    failures = 0
    llm_failed = False

    attempted: set[int] = set()

    def draft(story: Story) -> None:
        nonlocal client, failures, llm_failed
        attempted.add(story.id)
        draft_story(story, settings, client)
        if client is not None:
            failures = 0 if story.ai_generated else failures + 1
            if failures >= MAX_LLM_FAILURES:
                log.error("Sprachmodell antwortet nicht (%s Fehlschläge in Folge). Restliche Meldungen ohne KI, "
                          "neuer Versuch beim nächsten Abruf. Bitte Einstellungen, Schritt 3 prüfen.", failures)
                client, llm_failed = None, True

    budget = settings.max_llm_per_run if client is not None else None
    fresh = db.scalars(
        select(Story).where(Story.status == "neu", Story.headline == "").order_by(Story.created_at.desc())
    ).all()
    cancelled = False
    for story in fresh:
        if CANCEL.is_set():
            cancelled = True  # Rest bleibt "wartet auf KI-Prüfung" und kommt beim nächsten Abruf dran
            break
        if budget is not None and client is not None and drafted >= budget:
            break  # Rest wartet auf den nächsten Abruf (Kosten planbar, keine Flut)
        draft(story)
        drafted += 1
        db.commit()
    if client is not None and not cancelled:
        # Offene Entwürfe ohne KI (z. B. vor Einrichtung des Sprachmodells) nachträglich aufbereiten,
        # aber nie, was die Redaktion schon bearbeitet hat. Begrenzt, um Kosten planbar zu halten.
        pending = db.scalars(
            select(Story)
            .where(Story.status == "neu", Story.ai_generated.is_(False), Story.edited.is_(False))
            .order_by(Story.created_at.desc())
            .limit(MAX_REDRAFT_PER_RUN)
        ).all()
        for story in pending:
            if CANCEL.is_set():
                cancelled = True
                break
            if client is None or (budget is not None and drafted >= budget):
                break
            if story.id in attempted:
                continue  # in diesem Lauf schon versucht
            draft(story)
            drafted += 1
            db.commit()
    log.info("Pipeline: %s neue Meldungen, %s neue Stories, %s Entwürfe", new_items, new_stories, drafted)
    return {"items": new_items, "stories": new_stories, "drafted": drafted, "llm_failed": llm_failed,
            "cancelled": cancelled}


PIPELINE_LOCK = threading.Lock()
LAST_RUN: dict = {}


def run_pipeline_exclusive(factory: sessionmaker, settings: Settings) -> bool:
    """Startet einen Abruf, außer es läuft schon einer. Gibt False zurück, wenn belegt."""
    if not PIPELINE_LOCK.acquire(blocking=False):
        return False
    try:
        CANCEL.clear()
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
