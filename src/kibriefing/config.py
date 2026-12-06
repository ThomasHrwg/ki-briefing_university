"""Zentrale Konfiguration. Alle Werte kommen aus Umgebungsvariablen (Präfix KIB_) oder einer .env-Datei.

Geheimnisse (API-Schlüssel, SMTP-Passwort, Secret Key) gehören nie ins Repository.
"""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AREAS: tuple[str, ...] = (
    "leitung",
    "lehre",
    "studierende",
    "recht",
    "it_datenschutz",
    "didaktik",
    "forschung_transfer",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KIB_", env_file=".env", extra="ignore")

    # Allgemein
    institution_name: str = "Meine Hochschule"
    state: str = ""  # Bundesland
    profile: str = ""  # z. B. "Technik, Wirtschaft, Soziales"
    base_url: str = "http://localhost:8000"
    data_dir: Path = Path("./data")
    default_language: Literal["de", "en"] = "de"
    timezone: str = "Europe/Berlin"

    # Erscheinungsbild
    brand_color: str = "#4f46e5"  # Hausfarbe als Hex, wird bei Bedarf für Kontrast abgedunkelt
    logo_file: str = ""  # Pfad zu PNG oder JPEG (max. 300 KB), z. B. ./data/logo.png

    # Sicherheit
    secret_key: SecretStr = SecretStr("")  # leer: wird einmalig erzeugt und in data_dir/secret.key abgelegt
    cookie_secure: bool = True  # nur für lokale Tests ohne HTTPS auf False setzen
    session_max_age_seconds: int = 8 * 3600
    login_max_attempts: int = 5
    login_lock_minutes: int = 15
    register_rate_per_hour: int = 30
    # IP-Adressen des Reverse Proxys, dessen X-Forwarded-For-Angaben vertraut wird (kommagetrennt)
    trusted_proxies: str = "127.0.0.1"

    # Datenschutz
    unconfirmed_retention_days: int = 7
    token_valid_hours: int = 48

    # Quellen und Abruf
    sources_file: Path = Path("./config/sources.yaml")
    fetch_timeout_seconds: float = 15.0
    fetch_max_bytes: int = 3_000_000
    user_agent: str = "KI-Briefing-Hochschule/0.1 (+https://github.com/ThomasHrwg/ki-briefing)"
    cluster_window_hours: int = 72
    cluster_similarity: int = 82

    # Sprachmodell
    llm_provider: Literal["none", "ollama", "openai_compatible", "anthropic"] = "none"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: float = 120.0

    # Versand
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = True
    mail_from: str = ""

    @field_validator("base_url")
    @classmethod
    def _strip_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'kibriefing.sqlite3').as_posix()}"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    if not s.secret_key.get_secret_value():
        s.secret_key = SecretStr(_load_or_create_secret(s.data_dir / "secret.key"))
    return s


def _load_or_create_secret(path: Path) -> str:
    """Erzeugt beim ersten Start einen zufälligen Schlüssel, nur für den Eigentümer lesbar."""
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if len(value) >= 32:
            return value
    value = secrets.token_urlsafe(48)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value)
    return value
