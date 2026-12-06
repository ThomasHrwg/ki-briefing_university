# Sicherheit

## Sicherheitslücken melden

Bitte keine öffentlichen Issues für Sicherheitslücken. Nutze die Funktion „Report a vulnerability“ (GitHub Security Advisories) dieses Repositorys.

## Eingebaute Schutzmaßnahmen

Orientierung: OWASP ASVS, Stufe 2.

| Risiko | Maßnahme | Code |
| --- | --- | --- |
| SSRF über eingetragene Quellen | Nur http/https auf Port 80/443; interne Hostnamen und private, Loopback-, Link-Local- und reservierte Adressen werden abgelehnt; Verbindung wird auf die geprüfte IP festgelegt (kein DNS-Rebinding); jede Weiterleitung wird neu geprüft; Größen- und Zeitlimit | `security/safe_http.py` |
| Prompt Injection | Modell ohne Werkzeuge; Quelltext als maskierte JSON-Daten mit Warnhinweis; Ausgabe nur nach festem Schema; Links kommen nie vom Modell; Redaktion gibt frei | `pipeline/llm.py` |
| XSS | Autoescaping in allen Templates, Quell-HTML wird zu Text bereinigt, strenge CSP ohne Inline-Skripte | `web/`, `sources/adapters.py` |
| CSRF | Token in jedem Formular, SameSite=Strict-Cookies | `security/auth.py` |
| Kontoübernahme Redaktion | Argon2id, Sperre nach Fehlversuchen, Rate Limiting, neue Sitzung beim Login | `security/auth.py` |
| Missbrauch der Anmeldung | Double-Opt-in per POST, Tokens nur als Hash mit Ablauf, Rate Limiting mit pseudonymisierter IP, keine Auskunft, ob eine Adresse existiert | `web/app.py` |
| Manipulierte Verwaltungslinks | Signierte Links mit Zufallswert pro Person | `security/auth.py` |
| Datenabfluss | Datenminimierung, keine IP-Adressen, Löschung unbestätigter Anmeldungen nach 7 Tagen, Export und Löschung per Klick | `models.py`, `jobs.py` |
| Abhängigkeiten | Feste Versionen mit Prüfsummen, pip-audit, Dependabot | `requirements.txt`, `.github/` |
| Betrieb | Container ohne Root, schreibgeschützt, ohne Capabilities; Sicherheits-Header inkl. HSTS | `Dockerfile`, `docker-compose.yml` |

## Hinweise für den Betrieb

- Immer hinter HTTPS betreiben und `KIB_COOKIE_SECURE=true` lassen.
- `.env` und `data/secret.key` sind vertraulich und gehören nicht ins Repository.
- Bei Nutzung eines externen Sprachmodells: Es erhält nur Inhalte aus öffentlichen Quellen, keine personenbezogenen Daten. Trotzdem Vertrag und Serverstandort des Anbieters prüfen.
