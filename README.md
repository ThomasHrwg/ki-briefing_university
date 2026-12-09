# KI-Briefing für Hochschulen

Ein Open-Source-Tool, das Hochschulen täglich ein kompaktes Briefing zu generativer KI liefert: aus kuratierten, verifizierten Quellen, aufbereitet für die eigene Institution und erst nach Freigabe durch eine Redaktion versendet. Es läuft lokal an der Hochschule oder auf dem eigenen Rechner.

*English: An open-source daily briefing on generative AI for universities. Curated sources, editorial approval before sending, runs on-premises. The interface is available in German and English.*

> **Status: Prototyp (v0.1).** Kernfunktionen laufen und sind getestet. Das Design wird gerade überarbeitet. Die Quellenliste ist noch nicht vollständig live geprüft (siehe unten).

## Was es kann

- **Quellen abrufen:** RSS/Atom-Feeds und News-Listen auf Webseiten, kuratierte Startliste plus eigene Quellen
- **Bündeln und verifizieren:** Gleiche Meldungen aus mehreren Quellen werden zusammengefasst. Berichtet nur eine Quelle, ist die Meldung als „unbestätigt“ markiert (mit Erklärung beim Darüberfahren)
- **KI-Aufbereitung:** Überschrift, Kurzfassung, „Was heißt das für uns?“, Relevanz und Bereiche. Sprachmodell wählbar: lokal (Ollama), OpenAI-kompatible API (z. B. EU-Anbieter) oder Anthropic. Ohne Sprachmodell funktioniert das Tool auch
- **Redaktion (Human in the Loop):** Nichts geht hinaus, bevor es freigegeben ist
- **Abonnements:** Selbstregistrierung mit Double-Opt-in, Bereiche mit Mehrfachauswahl, Sprache, Häufigkeit und Uhrzeit frei wählbar. Jede Meldung kommt pro Person nur einmal an
- **Feedback:** Daumen hoch/runter personalisiert die Auswahl, Quellen lassen sich persönlich ausschließen, Meldungen merken, Archiv durchsuchen
- **Datenschutz:** Kein Tracking, keine IP-Speicherung, Datenexport und Löschung per Klick
- **Integrationen:** Offener RSS-Feed (`/feed.xml`) für Teams, Mattermost, Moodle und andere

## Schnellstart auf dem eigenen Rechner

1. [uv installieren](https://docs.astral.sh/uv/getting-started/installation/) (einmalig)
2. Code als ZIP herunterladen und entpacken
3. Doppelklick auf `start/start-mac.command` (macOS) bzw. `start/start-windows.bat` (Windows), unter Linux `start/start-mac-linux.sh`
   *macOS blockiert Dateien aus dem Internet („Apple konnte nicht überprüfen …“).* Dann auf „Fertig“ klicken und im Terminal starten:
   `cd ~/Downloads/ki-briefing_university-main && bash start/start-mac-linux.sh`
   (oder Systemeinstellungen → Datenschutz & Sicherheit → „Dennoch öffnen“).
4. Der Browser öffnet den Einrichtungsassistenten: Redaktionszugang, Hochschule, Aussehen, Sprachmodell, Mailversand, Quellen. Alles lässt sich später unter „Einstellungen“ ändern.

## Zentraler Betrieb an der Hochschule

```bash
cp .env.example .env          # Werte anpassen (Name, Adresse, Mailserver, Sprachmodell)
docker compose up -d --build
docker compose logs kibriefing | grep Ersteinrichtung   # Einmal-Link zum Einrichtungsassistenten
docker compose exec kibriefing kibriefing check-sources
```

Davor gehört der Reverse Proxy der Hochschule mit HTTPS. Trage dessen IP in `KIB_TRUSTED_PROXIES` ein.

## Befehle

| Befehl | Zweck |
| --- | --- |
| `kibriefing init` | Datenbank anlegen, Quellen übernehmen, Redaktionszugang anlegen |
| `kibriefing run` | Web-Oberfläche und Zeitsteuerung starten |
| `kibriefing check-sources` | Alle Quellen testweise abrufen und Fehler zeigen |
| `kibriefing fetch` | Quellen jetzt abrufen und Entwürfe erzeugen |
| `kibriefing deliver` | Fällige Briefings jetzt versenden |
| `kibriefing add-admin NAME` | Redaktionszugang anlegen oder Passwort ändern |

Zeitplan im Betrieb: Abruf alle zwei Stunden von 5 bis 21 Uhr, Versand stündlich an Werktagen zur gewählten Uhrzeit.

## Quellen

Die Startliste steht in [`config/sources.yaml`](config/sources.yaml). Einträge mit `status: ungeprüft` sind noch nicht live verifiziert; Selektoren für HTML-Seiten müssen eventuell angepasst werden. Bitte nach der Installation `kibriefing check-sources` ausführen.

Die Liste umfasst 25 Quellen in fünf Gruppen:

| Gruppe | Beispiele | ab Werk |
|---|---|---|
| Politik und Recht | EU/AI Office, BMFTR, BfDI, DSK, EDPB, Landesdatenschutz | an |
| Hochschulwelt | KMK, Wissenschaftsrat, Stifterverband, DZHW, CHE, HFD, KI-Campus, Forschung & Lehre | an |
| International | Jisc, OECD.AI | an |
| Wissenschaft | arXiv (Preprints), idw | an / aus |
| Anbieter und Fachmedien | OpenAI, Anthropic, Google, Mistral, heise, The Decoder, t3n | aus |

Quellen, deren robots.txt automatische Abrufe verbietet, sind bewusst nicht enthalten (Stand 12/2026: BSI, Bundesnetzagentur, HRK, netzpolitik.org; EDUCAUSE sperrt mit 403; UNESCO wegen Verbindungsabbrüchen). Das Tool respektiert robots.txt immer.

Die Landesdatenschutzbehörde (voreingestellt: Thüringen) bitte an das eigene Bundesland anpassen.

Verbesserungen an der Quellenliste bitte per Pull Request zurückspielen, damit alle Hochschulen profitieren.

## Vorfilter und Relevanzprüfung

Damit die Redaktion nicht in Meldungen untergeht, filtert das Tool in drei Stufen. Alle Werte lassen sich im Einrichtungsassistenten (Schritt 5) ändern.

1. **Menge begrenzen:** höchstens 5 neue Meldungen je Quelle und Abruf (`KIB_MAX_NEW_PER_SOURCE`), nicht älter als 21 Tage.
2. **Stichwörter:** Meldungen aus allgemeinen Quellen kommen nur durch, wenn ein KI-Stichwort im Titel oder Anriss steht (`KIB_FILTER_KEYWORDS`, Komma-getrennt; leer = kein Filter). Quellen mit `ai_focus: true` sind ausgenommen.
3. **Strenge KI-Bewertung:** Das Sprachmodell vergibt einen Relevanz-Wert von 0 bis 10 mit kurzer Begründung. Unter der Schwelle (`KIB_FILTER_MIN_SCORE`, Standard 6) landet die Meldung unter „Aussortiert“; dort lässt sie sich mit einem Klick zurückholen. Gelöscht wird nichts. Je Abruf prüft die KI höchstens 30 Meldungen (`KIB_MAX_LLM_PER_RUN`), der Rest folgt beim nächsten Abruf.

In „Zur Freigabe“ lässt sich die Liste nach Relevanz und Bereich filtern; „Alle auswählen“ wirkt dann nur auf die gefilterten Meldungen.

## Sicherheit und Datenschutz

Siehe [SECURITY.md](SECURITY.md) und die [Checkliste für die Abnahme](docs/abnahme-checkliste.md) durch Datenschutz und Justiziariat. Datenschutzerklärung und Nutzungsbedingungen liegen als Vorlagen bei und müssen von jeder Hochschule angepasst werden.

## Entwicklung

```bash
uv venv && uv pip install --require-hashes -r requirements.txt && uv pip install --no-deps -e . && uv pip install pytest ruff bandit pip-audit
pytest -q && ruff check src tests && bandit -q -c pyproject.toml -r src && pip-audit -r requirements.txt --disable-pip
```

## Erscheinungsbild

Hausfarbe (`KIB_BRAND_COLOR`) und Logo (`KIB_LOGO_FILE`, PNG oder JPEG) sind einstellbar. Zu helle Farben dunkelt
das Tool automatisch ab, damit Text und Links lesbar bleiben (WCAG AA). Jede Person wählt selbst: Emojis an oder aus,
ausführliche oder kurze Meldungen, zusätzlich einfache Sprache.

## Haftungsausschluss und Entstehung mit KI

Diese Software wurde mit Unterstützung von KI entwickelt (Claude von Anthropic). Sie wird unter der MIT-Lizenz
**ohne Gewährleistung** bereitgestellt; jede Haftung der Autorinnen und Autoren ist ausgeschlossen, soweit gesetzlich
zulässig (Vorsatz, grobe Fahrlässigkeit und Schäden an Leben, Körper, Gesundheit lassen sich nicht ausschließen).

Jede Hochschule installiert und betreibt das Tool **in eigener Verantwortung**. Vor dem Einsatz bitte
IT-Sicherheit, Datenschutz und Justiziariat prüfen lassen, siehe [Abnahme-Checkliste](docs/abnahme-checkliste.md).
Die Meldungen werden von einem Sprachmodell vorformuliert und von einer Redaktion freigegeben. Die Hochschule benennt
eine Person mit redaktioneller Verantwortung (Art. 50 Abs. 4 KI-Verordnung).

## Barrierefreiheit

Schrift vergrößern, hoher Kontrast, Vorlesen (Sprachausgabe des Browsers), Meldungen in einfacher Sprache,
Tastaturbedienung, Seite in Leichter Sprache sowie eine Vorlage für die Erklärung zur Barrierefreiheit
(`/barrierefreiheit`). Ziel: WCAG 2.1 AA / BITV 2.0. Ein BITV-Test vor Ort ersetzt das nicht.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
