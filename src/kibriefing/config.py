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

STATES: tuple[str, ...] = (
    "Baden-Württemberg", "Bayern", "Berlin", "Brandenburg", "Bremen", "Hamburg", "Hessen",
    "Mecklenburg-Vorpommern", "Niedersachsen", "Nordrhein-Westfalen", "Rheinland-Pfalz", "Saarland",
    "Sachsen", "Sachsen-Anhalt", "Schleswig-Holstein", "Thüringen",
)

AREAS: tuple[str, ...] = (
    "leitung",
    "lehre",
    "studierende",
    "recht",
    "it_datenschutz",
    "didaktik",
    "forschung_transfer",
)


DEFAULT_FILTER_KEYWORDS = (
    "KI, künstliche Intelligenz, künstlicher Intelligenz, AI, artificial intelligence, generativ, generative, "
    "Sprachmodell, LLM, ChatGPT, GPT, Gemini, Claude, Copilot, Chatbot, maschinelles Lernen, machine learning, "
    "Deep Learning, neuronale, Algorithmus, algorithmisch, algorithmic, AI Act, KI-Verordnung, Deepfake, "
    "Prompt, KI-Kompetenz, AI literacy"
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
    setup_done: bool = False  # wird vom Einrichtungsassistenten gesetzt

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

    # Vorfilter und Relevanzprüfung (im Einrichtungsassistenten änderbar)
    filter_keywords: str = DEFAULT_FILTER_KEYWORDS
    filter_min_score: int = 6  # 0-10; darunter landet eine Meldung unter "Aussortiert"
    max_new_per_source: int = 5  # neue Meldungen je Quelle und Abruf
    max_llm_per_run: int = 30  # höchstens so viele Meldungen prüft die KI je Abruf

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
        v = v.strip().rstrip("/")
        if not v.startswith(("http://", "https://")) or any(ch.isspace() for ch in v):
            raise ValueError("Adresse muss mit http:// oder https:// beginnen und darf keine Leerzeichen enthalten")
        return v

    @field_validator("institution_name", "profile", "llm_model", "smtp_host", "smtp_user", "mail_from")
    @classmethod
    def _short_text(cls, v: str) -> str:
        v = v.strip()
        if len(v) > 200 or any(ord(ch) < 32 for ch in v):
            raise ValueError("Text zu lang oder mit Steuerzeichen")
        return v

    @field_validator("filter_keywords")
    @classmethod
    def _keywords(cls, v: str) -> str:
        words = [w.strip() for w in v.replace("\n", ",").split(",") if w.strip()]
        if len(words) > 200 or any(len(w) > 60 or any(ord(ch) < 32 for ch in w) for w in words):
            raise ValueError("Höchstens 200 Stichwörter mit je bis zu 60 Zeichen")
        return ", ".join(dict.fromkeys(words))

    @field_validator("filter_min_score")
    @classmethod
    def _score(cls, v: int) -> int:
        if not 0 <= v <= 10:
            raise ValueError("Schwelle muss zwischen 0 und 10 liegen")
        return v

    @field_validator("max_new_per_source")
    @classmethod
    def _per_source(cls, v: int) -> int:
        if not 1 <= v <= 50:
            raise ValueError("Meldungen je Quelle: 1 bis 50")
        return v

    @field_validator("max_llm_per_run")
    @classmethod
    def _per_run(cls, v: int) -> int:
        if not 1 <= v <= 200:
            raise ValueError("KI-Prüfungen je Abruf: 1 bis 200")
        return v

    @field_validator("smtp_port")
    @classmethod
    def _port(cls, v: int) -> int:
        if not 1 <= v <= 65535:
            raise ValueError("Ungültiger Port")
        return v

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'kibriefing.sqlite3').as_posix()}"


OVERRIDES_FILE = "settings.env"
# Nur diese Werte darf der Einrichtungsassistent im Browser ändern.
EDITABLE_FIELDS: tuple[str, ...] = (
    "institution_name", "state", "profile", "base_url", "default_language", "setup_done",
    "brand_color", "logo_file",
    "llm_provider", "llm_model", "llm_base_url", "llm_api_key",
    "filter_keywords", "filter_min_score", "max_new_per_source", "max_llm_per_run",
    "smtp_host", "smtp_port", "smtp_user", "smtp_password", "smtp_starttls", "mail_from",
)
SECRET_FIELDS = {"llm_api_key", "smtp_password"}

# Voreinstellungen für bekannte Cloud-Dienste mit OpenAI-kompatibler Schnittstelle:
# Auswahlwert -> (Adresse, Standardmodell, Modell-Präfixe, Schlüssel-Präfix)
LLM_PRESETS = {
    # Letzter Eintrag: Schlüsselanfänge, die sicher zu einem ANDEREN Anbieter gehören (Google vergibt
    # inzwischen Schlüssel in mehreren Formaten, daher keine Positivprüfung)
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash", ("gemini-",), ("sk-",)),
    "openai": ("https://api.openai.com/v1", "gpt-5-mini", ("gpt-", "o"), ("AIza", "sk-ant-")),
}


def llm_choice(settings) -> str:
    """Welche Auswahl im Assistenten aktiv ist (Voreinstellung erkennt man an der Adresse)."""
    if settings.llm_provider == "openai_compatible":
        for name, (url, *_rest) in LLM_PRESETS.items():
            if settings.llm_base_url.rstrip("/") == url:
                return name
    return settings.llm_provider


def env_locked(field: str) -> bool:
    """True, wenn der Wert per Umgebungsvariable fest vorgegeben ist (hat Vorrang vor dem Assistenten)."""
    return f"KIB_{field.upper()}" in {k.upper() for k in os.environ}


def _env_quote(value: str) -> str:
    if any(ch in value for ch in "\r\n\x00"):
        raise ValueError("Zeilenumbrüche und Steuerzeichen sind nicht erlaubt")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_overrides(settings: Settings, updates: dict[str, object]) -> None:
    """Prüft Änderungen, speichert sie in data_dir/settings.env (nur Eigentümer lesbar) und übernimmt sie live."""
    from dotenv import dotenv_values

    unknown = set(updates) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"Nicht änderbar: {sorted(unknown)}")
    current = {f: getattr(settings, f) for f in EDITABLE_FIELDS}
    plain = {k: (v.get_secret_value() if isinstance(v, SecretStr) else v) for k, v in {**current, **updates}.items()}
    validated = Settings(**plain, data_dir=settings.data_dir, secret_key=settings.secret_key, _env_file=None)
    path = settings.data_dir / OVERRIDES_FILE
    stored = {k: v for k, v in dotenv_values(path).items() if v is not None} if path.exists() else {}
    for field in updates:
        value = getattr(validated, field)
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        stored[f"KIB_{field.upper()}"] = str(raw).lower() if isinstance(raw, bool) else str(raw)
    lines = ["# Vom Einrichtungsassistenten geschrieben. Umgebungsvariablen haben Vorrang."]
    lines += [f"{key}={_env_quote(val)}" for key, val in sorted(stored.items())]
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    for field in updates:
        setattr(settings, field, getattr(validated, field))


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    overrides = s.data_dir / OVERRIDES_FILE
    if overrides.exists():
        # Reihenfolge: .env < data/settings.env < Umgebungsvariablen
        s = Settings(_env_file=(".env", overrides))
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
