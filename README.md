# GesetzesUpdates

Ein offener Service, der deutsche Bundesgesetze als versionierte
Markdown-Texte hält. Jede Änderung erscheint als Diff (Split-View alt/neu)
zusammen mit einer automatisch erzeugten, laienverständlichen Erklärung.

**Status:** Pre-Alpha. MVP in Arbeit nach Phasenplan in [`docs/plan/`](docs/plan/index.html).

## Was hier liegt

- `gesetze/` — Bundesgesetze als Markdown, alphabetisch geshardt (`a/`, `b/`, …).
- `_source/` — Original-XML aus gesetze-im-internet.de zur Reproduzierbarkeit.
- `changes/` — KI-generierte Erklärungen pro Wochen-Snapshot (Phase C).
- `tools/` — Python-Pipeline (Scraper, XML→Markdown).
- `meta/` — Master-Index, Crawler-State, Test-Korpus.
- `docs/plan/` — Planungsdokumente (Architektur, Phasen, Risiken).

## Quickstart (Entwickler)

```bash
uv sync
uv run pytest
uv run python -m tools.scraper --korpus meta/test-korpus.txt
```

Anschließend liegen 10 Gesetze (BGB, StGB, GG, …) als Markdown unter `gesetze/`.

## Lizenz

- **Code** (`tools/`, später `site/`): MIT — siehe [`LICENSE-CODE`](LICENSE-CODE).
- **Aufbereitung** (Markdown, Metadaten, KI-Erklärungen): CC BY 4.0 — siehe [`LICENSE-DATA`](LICENSE-DATA).
- **Gesetzestexte selbst:** amtliche Werke, gemeinfrei (§ 5 UrhG).

## Disclaimer

Dieses Projekt ersetzt **keine Rechtsberatung**. Maßgeblich ist immer der
amtliche Text in der Verkündung. KI-generierte Erklärungen unter `changes/`
können Fehler enthalten. Siehe [`DISCLAIMER.md`](DISCLAIMER.md).

## Beiträge

Issues und Pull Requests willkommen. Spenden-Möglichkeit folgt zum Launch.
