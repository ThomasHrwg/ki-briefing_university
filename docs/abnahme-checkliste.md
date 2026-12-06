# Checkliste für die Abnahme durch Datenschutz und Justiziariat

Diese Liste soll die Prüfung an der eigenen Hochschule beschleunigen. Sie ersetzt keine rechtliche Bewertung.

## Datenschutz (DSGVO)

- [ ] Verantwortliche Stelle und Kontakt der bzw. des DSB in der Datenschutzerklärung ergänzt
- [ ] Rechtsgrundlage: Einwilligung (Art. 6 Abs. 1 lit. a), Double-Opt-in ist aktiv
- [ ] Verarbeitete Daten geprüft: E-Mail, Sprache, Bereiche, Versandzeit, Bewertungen, Merkliste, ausgeschlossene Quellen, Zustellprotokoll
- [ ] Keine IP-Speicherung, kein Öffnungs- oder Klick-Tracking
- [ ] Löschfristen: unbestätigte Anmeldungen nach 7 Tagen, Rest bis Widerruf
- [ ] Betroffenenrechte: Export und Löschung per Klick in den Einstellungen
- [ ] Eintrag ins Verzeichnis der Verarbeitungstätigkeiten (Art. 30)
- [ ] Bei externem Sprachmodell: Auftragsverarbeitung und Drittlandtransfer geprüft (es werden nur öffentliche Inhalte übermittelt)
- [ ] Mailversand über den eigenen Mailserver der Hochschule

## EU AI Act

- [ ] KI-generierte Zusammenfassungen sind gekennzeichnet
- [ ] Jede Meldung verlinkt ihre Originalquellen
- [ ] Menschliche Freigabe vor jeder Veröffentlichung (Redaktion)
- [ ] Redaktion ist zu KI-Kompetenz geschult (Art. 4, nach Digital Omnibus abgeschwächt, trotzdem empfohlen)
- [ ] Person mit redaktioneller Verantwortung benannt (Art. 50 Abs. 4), z. B. in Datenschutzerklärung oder Impressum
- [ ] Maschinenlesbare Kennzeichnung aktiv: Mail-Header `X-AI-Generated`, RSS-Kategorie, `data-ai-generated` im HTML

## Barrierefreiheit (BITV 2.0 / EN 301 549)

- [ ] Erklärung zur Barrierefreiheit (`/barrierefreiheit`) mit Kontakt und Schlichtungsstelle ergänzt
- [ ] Seite in Leichter Sprache (`/leichte-sprache`) von geschulten Personen geprüft
- [ ] BITV-Test oder Selbstbewertung durchgeführt, Farben nach eigenem Corporate Design erneut auf Kontrast geprüft

## Haftung

- [ ] Hinweis zur Entstehung mit KI und Haftungsausschluss in den Nutzungsbedingungen belassen
- [ ] Betrieb, Konfiguration und Quellenauswahl liegen bei der Hochschule

## Urheber- und Medienrecht

- [ ] Nur eigene Kurzzusammenfassungen und Links, keine Volltexte
- [ ] robots.txt der Quellen wird respektiert
- [ ] Impressum der Hochschule verlinkt

## IT-Sicherheit

- [ ] Betrieb hinter HTTPS, `KIB_COOKIE_SECURE=true`
- [ ] `.env` und `data/secret.key` geschützt, Backup der Datenbank geregelt
- [ ] Updates: Dependabot-Hinweise werden regelmäßig eingespielt
