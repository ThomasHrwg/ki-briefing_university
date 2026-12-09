"""Kommandozeile: kibriefing init | run | fetch | deliver | check-sources | add-admin."""

from __future__ import annotations

import argparse
import getpass
import logging
import sys

from sqlalchemy import select

from kibriefing.config import get_settings
from kibriefing.models import AdminUser, Source, make_sessionmaker


def _db():
    settings = get_settings()
    return settings, make_sessionmaker(settings.database_url)


def cmd_add_admin(username: str | None) -> int:
    from kibriefing.security.auth import hash_password

    settings, factory = _db()
    username = username or input("Benutzername für die Redaktion: ").strip()
    password = getpass.getpass("Passwort (mind. 12 Zeichen): ")
    if password != getpass.getpass("Passwort wiederholen: "):
        print("Die Passwörter stimmen nicht überein.")
        return 1
    try:
        pw_hash = hash_password(password)
    except ValueError as exc:
        print(exc)
        return 1
    with factory() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.username == username))
        if user is None:
            db.add(AdminUser(username=username, password_hash=pw_hash))
        else:
            user.password_hash = pw_hash
        db.commit()
    print(f"Redaktionszugang '{username}' gespeichert.")
    return 0


def cmd_init() -> int:
    from kibriefing.jobs import sync_from_file

    settings, factory = _db()
    with factory() as db:
        sync_from_file(db, settings)
        has_admin = db.scalar(select(AdminUser)) is not None
    print(f"Datenbank bereit: {settings.data_dir}")
    if not has_admin:
        print("Beim nächsten Start ('kibriefing run') erscheint ein Einmal-Link zur Einrichtung im Browser.")
        print("Alternativ: 'kibriefing add-admin' legt den Redaktionszugang auf der Kommandozeile an.")
    return 0


def cmd_check_sources() -> int:
    from kibriefing.pipeline.ingest import fetch_source
    from kibriefing.sources.adapters import RobotsCache

    settings, factory = _db()
    robots = RobotsCache(settings.user_agent, settings.fetch_timeout_seconds)
    failed = 0
    with factory() as db:
        for src in db.scalars(select(Source).where(Source.retired.is_(False)).order_by(Source.name)):
            try:
                n = len(fetch_source(src, settings, robots))
                empty = "LEER (Feed hat gerade keine Einträge)" if src.kind == "rss" else "LEER (Seite prüfen)"
                state = "OK" if n else empty
                failed += 0 if n else 1
            except Exception as exc:  # noqa: BLE001 - Prüfung soll alle Quellen durchlaufen
                state, failed = f"FEHLER: {exc or type(exc).__name__}", failed + 1
                n = 0
            flag = "" if src.enabled else " [abgeschaltet]"
            print(f"{src.name}{flag}: {state} ({n} Meldungen)")
    return 1 if failed else 0


def cmd_fetch() -> int:
    from kibriefing.jobs import run_pipeline, sync_from_file

    settings, factory = _db()
    with factory() as db:
        sync_from_file(db, settings)
        print(run_pipeline(db, settings))
    return 0


def cmd_deliver() -> int:
    from kibriefing.delivery import deliver_due

    settings, factory = _db()
    with factory() as db:
        print(f"{deliver_due(db, settings)} Briefings versendet")
    return 0


def cmd_run(host: str, port: int) -> int:
    import uvicorn

    from kibriefing.jobs import start_scheduler, sync_from_file
    from kibriefing.web.app import create_app

    settings, factory = _db()
    with factory() as db:
        sync_from_file(db, settings)
    start_scheduler(factory, settings)
    app = create_app(settings, factory)
    # proxy_headers: hinter dem Reverse Proxy der Hochschule die echte Client-Adresse für Rate Limiting nutzen.
    uvicorn.run(app, host=host, port=port, proxy_headers=True, forwarded_allow_ips=settings.trusted_proxies,
                server_header=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="kibriefing", description="KI-Briefing für Hochschulen")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="Datenbank anlegen und Quellen übernehmen")
    run = sub.add_parser("run", help="Web-Oberfläche und Zeitsteuerung starten")
    run.add_argument("--host", default="127.0.0.1")
    run.add_argument("--port", type=int, default=8000)
    sub.add_parser("fetch", help="Quellen jetzt abrufen und Entwürfe erzeugen")
    sub.add_parser("deliver", help="Fällige Briefings jetzt versenden")
    sub.add_parser("check-sources", help="Alle Quellen testweise abrufen")
    admin = sub.add_parser("add-admin", help="Redaktionszugang anlegen oder Passwort ändern")
    admin.add_argument("username", nargs="?")
    args = parser.parse_args(argv)
    match args.cmd:
        case "init":
            return cmd_init()
        case "run":
            return cmd_run(args.host, args.port)
        case "fetch":
            return cmd_fetch()
        case "deliver":
            return cmd_deliver()
        case "check-sources":
            return cmd_check_sources()
        case "add-admin":
            return cmd_add_admin(args.username)
    return 2


if __name__ == "__main__":
    sys.exit(main())
