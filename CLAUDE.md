# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projektstatus

Pre-Implementation. Das Repository enthält bisher **nur Planungsdokumente** in `docs/plan/` (statisches HTML auf Deutsch). Es gibt noch keinen Code, keine Tests, keinen Build und keinen Scraper. „Phase A" laut Plan ist noch nicht gestartet.

Konsequenz: Bevor du Code schreibst oder Strukturen anlegst, lies die relevante Plan-Seite. Die Plan-Dokumente sind die einzige Quelle der Wahrheit für Architektur, Konventionen und Scope.

## Sprache

Alle Inhalte (Daten, LLM-Outputs, Frontend-Texte, Commit-Messages, Issue-Bodies, Plan-Dokumente) sind auf **Deutsch**. Code-Identifier und technische READMEs können englisch sein; nutzerseitige Strings nicht.

## Plan-Dokumente — Reihenfolge zum Einarbeiten

Lies bei einer neuen Aufgabe nur die relevanten Seiten — nicht alle.

- `docs/plan/index.html` — Übersicht, Phasen, Leitprinzipien
- `docs/plan/vision.html` — Zielgruppe (Bürger zuerst), Scope, was *bewusst nicht* gebaut wird
- `docs/plan/datenquellen.html` — Quellen-Matrix, URL-Patterns, Lizenz-Implikationen
- `docs/plan/architektur.html` — Repo-Layout, Datei-Format, Stack-Entscheidungen, LLM-Strategie
- `docs/plan/phase-a.html` bis `phase-e.html` — Umsetzungsschritte je Phase
- `docs/plan/risiken.html` — Watch-Items und vorab zu klärende Punkte

## Architektur in einem Satz

n8n (eigener Server) → scraped wöchentlich `gesetze-im-internet.de` → committed Markdown-Diffs + LLM-Erklärungen ins öffentliche GitHub-Repo → GitHub Actions baut Astro-Site → deploy auf GitHub Pages. Das **Git-Repo ist das Produkt**, das Frontend ist Schaufenster.

Konkrete Stack-Entscheidungen (festgelegt in `architektur.html`):
- Pipeline-Orchestrierung: n8n (Workflows als JSON in `n8n/` exportiert)
- Parser: Python 3.12 + lxml in `tools/`
- LLM: Claude Haiku 4.5 default, Sonnet 4.6 Eskalation bei Diff > 2000 Zeichen oder „Top-30-Wichtig"-Norm
- Frontend: Astro + Pagefind (Suche) + diff2html (Build-Step) in `site/`
- Hosting: GitHub Pages

## Datei-Format-Konventionen für `gesetze/`

Diese Regeln sind **kritisch** — Verletzung erzeugt Diff-Lärm und macht den Wochenpost unbrauchbar:

- Kanonisches Format: Markdown. Original-XML wird parallel in `_source/` archiviert (Reproduzierbarkeit).
- Heading-Konvention: `#` Gesetz, `##` Buch/Abschnitt, `###` §/Art.
- Absätze als `(1)`, `(2)`: **ein Absatz pro Zeile**, Leerzeile dazwischen.
- **Sätze NICHT umbrechen** — sonst rauschen Kommaverschiebungen als ganze Zeilen-Diffs.
- Metadaten in separater `meta.json` pro Gesetz. **Kein Frontmatter** — würde bei jedem Lauf rauschen.
- Anlagen in `gesetze/<shard>/<slug>/anlagen/`.

## LLM-Outputs leben getrennt

LLM-Erklärungen kommen **nicht** neben den Gesetzestext, sondern unter `changes/YYYY-MM-DD/<slug>.md`. Gesetzestext bleibt kanonisch und KI-frei; Korrekturen am LLM-Output ändern nicht die Gesetzes-History. Schema des JSON-Outputs siehe `architektur.html` (Felder: `kernaussage`, `was_aendert_sich`, `wer_ist_betroffen`, `praktisches_beispiel`, `in_kraft_ab`, `verwandte_normen`, `unsicherheiten`).

## Lizenzen (zwei parallel)

- `LICENSE-DATA` — CC-BY-4.0 für die Aufbereitung (Markdown-Konvertierung, Erklärungen)
- `LICENSE-CODE` — MIT für Scraper und Site

Gesetzestexte selbst sind gemeinfrei (§ 5 UrhG) und brauchen keine Lizenz.

## Erlaubte externe Domains (laut `.claude/settings.local.json`)

WebFetch ist nur erlaubt für: `dip.bundestag.de`, `github.com`, `www.recht.bund.de` sowie WebSearch. Für `gesetze-im-internet.de` o.ä. vor dem Fetch erst um Erlaubnis bitten.

## Was es noch nicht gibt

Keine Build-, Test- oder Lint-Kommandos — `tools/`, `site/`, `n8n/` und CI existieren erst, wenn Phase A umgesetzt wird. Wenn du sie anlegst, halte dich an die Verzeichnisstruktur aus `architektur.html` und ergänze dann diese Datei um die entsprechenden Kommandos.
