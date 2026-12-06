"""Einfache Übersetzungen für Deutsch und Englisch."""

from __future__ import annotations

AREA_LABELS = {
    "de": {
        "leitung": "Hochschulleitung",
        "lehre": "Lehre",
        "studierende": "Studierende",
        "recht": "Verwaltung und Recht",
        "it_datenschutz": "IT und Datenschutz",
        "didaktik": "Didaktik und KI-Kompetenz",
        "forschung_transfer": "Forschung und Transfer",
    },
    "en": {
        "leitung": "University leadership",
        "lehre": "Teaching",
        "studierende": "Students",
        "recht": "Administration and legal",
        "it_datenschutz": "IT and data protection",
        "didaktik": "Didactics and AI literacy",
        "forschung_transfer": "Research and transfer",
    },
}

TEXT = {
    "de": {
        "title": "KI-Briefing",
        "easy_language": "Meldungen zusätzlich in einfacher Sprache anzeigen",
        "easy_label": "In einfacher Sprache",
        "read_aloud": "Vorlesen",
        "stop_reading": "Vorlesen stoppen",
        "skip": "Zum Inhalt springen",
        "display": "Darstellung",
        "font_smaller": "Schrift kleiner",
        "font_reset": "Normale Schrift",
        "font_larger": "Schrift größer",
        "contrast": "Hoher Kontrast",
        "accessibility": "Barrierefreiheit",
        "easy_read": "Leichte Sprache",
        "disclaimer_short": (
            "Entwickelt mit KI-Unterstützung (Claude, Anthropic). Ohne Gewähr; "
            "Betrieb in Verantwortung der jeweiligen Hochschule."
        ),
        "ai_marker": "KI-Inhalt",
        "landing": {
            "eyebrow": "Für alle an der Hochschule",
            "hero": "Jeden Morgen in 2 Minuten wissen, was KI für uns bedeutet.",
            "cta": "Kostenlos abonnieren",
            "cta_more": "So funktioniert's",
            "preview_title": "So sieht Ihr Briefing aus",
            "preview_empty": "Beispiel",
            "how_title": "So funktioniert's",
            "how": [
                ["🧭", "Bereiche wählen", "Leitung, Lehre, Recht, IT und mehr. Mehrfachauswahl, keine Dopplungen."],
                ["✉️", "Bestätigen", "Ein Klick in der Bestätigungsmail, fertig."],
                ["☕", "Lesen", "Werktags zur Wunschzeit: Schlagzeilen, Einordnung, Quellen."],
            ],
            "trust_title": "Worauf Sie sich verlassen können",
            "trust": [
                [
                    "✅",
                    "Geprüfte Quellen",
                    "EU, Bund, HRK, Datenschutzbehörden und Fachportale. Nur Meldungen mit Quellenlink.",
                ],
                [
                    "🧑‍💼",
                    "Menschliche Freigabe",
                    "Die KI entwirft, unsere Redaktion prüft jede Meldung vor dem Versand.",
                ],
                [
                    "🔒",
                    "Kein Tracking",
                    "Keine Öffnungs- oder Klickmessung, keine IP-Speicherung, Abmelden mit einem Klick.",
                ],
                ["♿", "Barrierearm", "Vorlesen, große Schrift, hoher Kontrast und einfache Sprache."],
            ],
            "form_title": "Jetzt abonnieren",
            "faq_title": "Häufige Fragen",
            "faq": [
                ["Was kostet das?", "Nichts. Das Briefing ist ein Angebot der Hochschule."],
                [
                    "Welche Daten werden gespeichert?",
                    "Nur Ihre E-Mail-Adresse und Ihre Einstellungen. "
                    "Sie können alles jederzeit herunterladen oder löschen.",
                ],
                [
                    "Wer schreibt die Texte?",
                    "Ein Sprachmodell fasst die Quellen zusammen, die Redaktion prüft und gibt frei.",
                ],
                [
                    "Kann ich das Tool an meiner Hochschule nutzen?",
                    "Ja. Es ist Open Source (MIT) und läuft lokal oder zentral.",
                ],
            ],
        },
        "overview": "Auf einen Blick",
        "overview_count": "{count} Meldungen heute",
        "style_legend": "Darstellung und Schreibstil",
        "emojis": "Emojis anzeigen",
        "layout": "Umfang je Meldung",
        "layout_full": "Ausführlich: Zusammenfassung und Bedeutung für uns",
        "layout_short": "Kurz: nur „Was heißt das für uns?“",
        "to_top": "Zur Übersicht",
        "tagline": "Das Wichtigste zu generativer KI für {institution}, kompakt und aus geprüften Quellen.",
        "register": "Briefing abonnieren",
        "email": "E-Mail-Adresse",
        "areas": "Themenbereiche (Mehrfachauswahl möglich)",
        "language": "Sprache",
        "frequency": "Häufigkeit",
        "daily": "Täglich (Werktage)",
        "weekly": "Wöchentlich (montags)",
        "send_hour": "Uhrzeit",
        "consent": "Ich willige ein, dass meine E-Mail-Adresse und meine Einstellungen für den Versand des "
        "Briefings gespeichert werden. Ich kann die Einwilligung jederzeit widerrufen.",
        "privacy": "Datenschutz",
        "terms": "Nutzungsbedingungen",
        "submit": "Abonnieren",
        "check_mail": "Fast geschafft. Falls die Adresse neu ist, haben wir dir eine E-Mail mit einem "
        "Bestätigungslink geschickt. Der Link ist {hours} Stunden gültig.",
        "confirm_title": "Abonnement bestätigen",
        "confirm_button": "Jetzt bestätigen",
        "confirmed": "Danke! Dein Abonnement ist aktiv.",
        "invalid_link": "Dieser Link ist ungültig oder abgelaufen.",
        "manage": "Einstellungen",
        "save": "Speichern",
        "saved": "Gespeichert.",
        "unsubscribe": "Abmelden und alle Daten löschen",
        "deleted": "Du bist abgemeldet. Alle deine Daten wurden gelöscht.",
        "export": "Meine Daten herunterladen",
        "exclude_sources": "Diese Quellen möchte ich nicht mehr sehen",
        "bookmarks": "Gemerkte Meldungen",
        "archive": "Archiv durchsuchen",
        "search": "Suchen",
        "unconfirmed": "unbestätigt",
        "unconfirmed_hint": "Bisher berichtet nur eine Quelle darüber. Das kann eine exklusive Meldung sein; "
        "sie ist aber noch nicht von weiteren Quellen bestätigt.",
        "preprint_hint": "Preprint: noch nicht begutachtete Forschung.",
        "confirmed_label": "bestätigt",
        "impact": "Was heißt das für uns?",
        "sources": "Quellen",
        "ai_notice": "Zusammenfassung mit KI erstellt und von der Redaktion geprüft.",
        "relevance": {"hoch": "Relevanz hoch", "mittel": "Relevanz mittel", "niedrig": "Relevanz niedrig"},
        "useful": "Hilfreich",
        "not_useful": "Nicht hilfreich",
        "bookmark": "Merken",
        "error_form": "Bitte prüfe deine Eingaben.",
        "error_rate": "Zu viele Versuche. Bitte später erneut versuchen.",
        "mail_subject": "KI-Briefing {institution}: {count} neue Meldungen",
        "mail_confirm_subject": "Bitte bestätige dein KI-Briefing-Abonnement",
        "mail_confirm_body": "Hallo,\n\nbitte bestätige dein Abonnement des KI-Briefings über diesen Link:\n{link}\n\n"
        "Der Link ist {hours} Stunden gültig. Wenn du das nicht warst, ignoriere diese E-Mail einfach; "
        "deine Adresse wird dann nach wenigen Tagen automatisch gelöscht.",
        "mail_footer": "Einstellungen ändern oder abmelden: {link}",
    },
    "en": {
        "title": "AI Briefing",
        "easy_language": "Also show items in plain language",
        "easy_label": "In plain language",
        "read_aloud": "Read aloud",
        "stop_reading": "Stop reading",
        "skip": "Skip to content",
        "display": "Display",
        "font_smaller": "Smaller text",
        "font_reset": "Normal text",
        "font_larger": "Larger text",
        "contrast": "High contrast",
        "accessibility": "Accessibility",
        "easy_read": "Easy read (German)",
        "disclaimer_short": (
            "Built with AI assistance (Claude, Anthropic). No warranty; "
            "operated under the responsibility of the respective university."
        ),
        "ai_marker": "AI content",
        "landing": {
            "eyebrow": "For everyone at the university",
            "hero": "Know every morning, in 2 minutes, what AI means for us.",
            "cta": "Subscribe for free",
            "cta_more": "How it works",
            "preview_title": "What your briefing looks like",
            "preview_empty": "Example",
            "how_title": "How it works",
            "how": [
                ["🧭", "Choose areas", "Leadership, teaching, legal, IT and more. Pick several, no duplicates."],
                ["✉️", "Confirm", "One click in the confirmation email, done."],
                ["☕", "Read", "On weekdays at your chosen time: headlines, context, sources."],
            ],
            "trust_title": "What you can rely on",
            "trust": [
                [
                    "✅",
                    "Verified sources",
                    "EU, federal government, rectors' conference, data protection authorities "
                    "and expert portals.",
                ],
                ["🧑‍💼", "Human review", "AI drafts, our editors check every item before it is sent."],
                ["🔒", "No tracking", "No open or click tracking, no IP storage, unsubscribe with one click."],
                ["♿", "Accessible", "Read aloud, large text, high contrast and plain language."],
            ],
            "form_title": "Subscribe now",
            "faq_title": "FAQ",
            "faq": [
                ["What does it cost?", "Nothing. The briefing is a service of the university."],
                [
                    "What data is stored?",
                    "Only your email address and settings. You can download or delete everything at any time.",
                ],
                ["Who writes the texts?", "A language model summarises the sources, editors review and approve."],
                ["Can my university use the tool?", "Yes. It is open source (MIT) and runs locally or centrally."],
            ],
        },
        "overview": "At a glance",
        "overview_count": "{count} items today",
        "style_legend": "Display and writing style",
        "emojis": "Show emojis",
        "layout": "Length per item",
        "layout_full": "Full: summary and what it means for us",
        "layout_short": "Short: only “What does this mean for us?”",
        "to_top": "Back to overview",
        "tagline": "The essentials on generative AI for {institution}, concise and from verified sources.",
        "register": "Subscribe to the briefing",
        "email": "Email address",
        "areas": "Topics (choose one or more)",
        "language": "Language",
        "frequency": "Frequency",
        "daily": "Daily (weekdays)",
        "weekly": "Weekly (Mondays)",
        "send_hour": "Time of day",
        "consent": "I consent to my email address and settings being stored to send me the briefing. "
        "I can withdraw my consent at any time.",
        "privacy": "Privacy",
        "terms": "Terms of use",
        "submit": "Subscribe",
        "check_mail": "Almost done. If this address is new, we have sent you an email with a confirmation link. "
        "The link is valid for {hours} hours.",
        "confirm_title": "Confirm subscription",
        "confirm_button": "Confirm now",
        "confirmed": "Thank you! Your subscription is active.",
        "invalid_link": "This link is invalid or has expired.",
        "manage": "Settings",
        "save": "Save",
        "saved": "Saved.",
        "unsubscribe": "Unsubscribe and delete all data",
        "deleted": "You are unsubscribed. All your data has been deleted.",
        "export": "Download my data",
        "exclude_sources": "I no longer want to see these sources",
        "bookmarks": "Saved items",
        "archive": "Search the archive",
        "search": "Search",
        "unconfirmed": "unconfirmed",
        "unconfirmed_hint": "So far only one source reports this. It may be an exclusive, "
        "but it has not yet been confirmed by other sources.",
        "preprint_hint": "Preprint: research that has not yet been peer reviewed.",
        "confirmed_label": "confirmed",
        "impact": "What does this mean for us?",
        "sources": "Sources",
        "ai_notice": "Summary generated with AI and reviewed by the editorial team.",
        "relevance": {"hoch": "High relevance", "mittel": "Medium relevance", "niedrig": "Low relevance"},
        "useful": "Useful",
        "not_useful": "Not useful",
        "bookmark": "Save",
        "error_form": "Please check your input.",
        "error_rate": "Too many attempts. Please try again later.",
        "mail_subject": "AI Briefing {institution}: {count} new items",
        "mail_confirm_subject": "Please confirm your AI Briefing subscription",
        "mail_confirm_body": "Hello,\n\nplease confirm your AI Briefing subscription using this link:\n{link}\n\n"
        "The link is valid for {hours} hours. If this wasn't you, simply ignore this email; "
        "your address will be deleted automatically after a few days.",
        "mail_footer": "Change settings or unsubscribe: {link}",
    },
}


def lang_or_default(lang: str | None) -> str:
    return lang if lang in TEXT else "de"


def t(lang: str, key: str, **kwargs) -> str:
    value = TEXT[lang_or_default(lang)][key]
    return value.format(**kwargs) if kwargs and isinstance(value, str) else value
