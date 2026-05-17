# n8n-Workflows

Reproduzierbare Pipeline-Konfiguration als JSON-Export. Die Workflows orchestrieren
nur — die eigentliche Logik lebt in `tools/pipeline/`.

## Workflows

| Datei | Zweck | Trigger |
|---|---|---|
| `weekly-scrape.json` | Wöchentlicher End-to-End-Lauf (scrape → diff → LLM → commit → push) | Cron So 03:00 Europe/Berlin + Webhook |
| `bgbl-watcher.json` | RSS-Watcher BGBl I/II, schreibt `meta/pending-verkuendung.json` und flaggt Lücken | Cron 07:00 + 19:00 |

### Live-Instanz (`automatisierung.nico-puhlmann.cloud`)

Beide Workflows sind im Personal-Project, Ordner **GesetzesUpdates**, deployed:

| Workflow | n8n-ID | URL |
|---|---|---|
| weekly-scrape | `XoCGIPUIEd5hMNHR` | https://automatisierung.nico-puhlmann.cloud/workflow/XoCGIPUIEd5hMNHR |
| bgbl-watcher | `gNvny96e8B26kxsF` | https://automatisierung.nico-puhlmann.cloud/workflow/gNvny96e8B26kxsF |

Die JSON-Dateien in diesem Ordner sind die kanonische Quelle (Versionierung im Git);
die n8n-Instanz wird daraus aufgesetzt — entweder per Import (UI) oder per SDK-Code
über den n8n-MCP-Server (`create_workflow_from_code` / `update_workflow`).

## Voraussetzungen auf dem n8n-Host

1. **Tools im PATH:** `git`, `uv` (≥ 0.7), Python 3.12+.
2. **Repo-Clone:** Wird vom Workflow automatisch beim ersten Lauf nach `$REPO_DIR` (Default `/var/lib/n8n/gesetzesUpdates`) geklont.
3. **Schreib-Zugang zum GitHub-Remote:** entweder Deploy-Key oder HTTPS-PAT
   (`git config --global credential.helper store` + `.git-credentials`-Datei).
4. **API-Key:** `ANTHROPIC_API_KEY` als n8n-Environment-Variable.

## Environment-Variablen (n8n „Variables" oder Container-Env)

| Variable | Default | Zweck |
|---|---|---|
| `REPO_DIR` | `/var/lib/n8n/gesetzesUpdates` | Arbeitsverzeichnis |
| `REPO_REMOTE` | — | `https://x:<PAT>@github.com/NPuhlmann/gesetzesUpdates.git` |
| `BRANCH` | `main` | Ziel-Branch |
| `KORPUS` | `meta/test-korpus.txt` | für Vollbetrieb auf leer/`--all` umstellen |
| `ANTHROPIC_API_KEY` | — | Phase-C-LLM |
| `GH_OWNER` / `GH_REPO` | — | für `repository_dispatch` |
| `SLACK_CHANNEL` | `#gesetzesupdates` | Notification-Ziel |

## Credentials in n8n

- **HTTP Header Auth** (Name z.B. `github-dispatch`): Header `Authorization: Bearer <GH_PAT>` (Scope `repo`).
- **Slack OAuth2** für die Notification-Nodes — alternativ Email-Knoten austauschen.

## Import

In n8n: *Workflows → Import from File* → JSON wählen. Nach Import:

1. Credentials zuweisen (gelbe Warnungen klicken).
2. `cronExpression` ggf. anpassen (Standard ist UTC; n8n nutzt die Server-Zeitzone).
3. „Active" einschalten.
4. **Concurrent runs deaktivieren** (Workflow-Settings → „prevent concurrent runs"). Single-writer-Modell ist Pflicht — sonst kann `git push` ins Leere laufen.
5. Manueller Test über den Webhook unter `https://<n8n-host>/webhook/gesetzesupdates-manual` (POST, leerer Body genügt).

## Manueller Notlauf

Über den Webhook-Endpoint kann der Workflow jederzeit getriggert werden — etwa nach
einem Bugfix im Konverter (Korrekturlauf) oder bei einer wichtigen BGBl-Verkündung.

## Lokaler Trockenlauf ohne n8n

Funktional identisch zum n8n-Lauf — vollständig in Python:

```bash
uv run python -m tools.pipeline.weekly --korpus meta/test-korpus.txt --dry-run
uv run python -m tools.pipeline.weekly --korpus meta/test-korpus.txt --skip-llm
uv run python -m tools.pipeline.bgbl_watcher
```

## Fehlerbild → Reaktion

| Fall | Verhalten |
|---|---|
| Scraper-5xx | 3× Retry pro Slug (in `tools/scraper.py`), dann skip + Log. Pipeline läuft weiter. |
| Konvertierung crasht | `_source/`-XML bleibt committed, MD nicht überschrieben (Pipeline-Logik). |
| LLM-Call schlägt fehl | Commit der Änderung ohne `changes/<datum>/<slug>.md`. Wird in nächstem Lauf nachgeholt. |
| `git push` Konflikt | Workflow soll Single-Writer sein — falls trotzdem: rebase + retry manuell. |
| Concurrent-Run | n8n-Workflow-Setting verhindert das. Falls n8n migrate: setting prüfen. |
