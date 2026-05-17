"""Wöchentlicher End-to-End-Lauf — wird von n8n aufgerufen.

Ablauf (idempotent, re-run-bar):
    1. Scraper läuft (ETag-basiert; nur neue/geänderte ZIPs ziehen).
    2. detect_changes findet modifizierte gesetze/<shard>/<slug>/index.md.
    3. Pro Änderung: diff_normalize → is_meaningful_change?
       - nein → kein LLM-Call, aber index.md wird trotzdem committed (kosmetik).
       - ja → explain (Phase C) generiert changes/<datum>/<slug>.md.
    4. Pro Slug: git add + git commit mit Plan-Konventionen.
    5. Sammel-Commit (Sichtbarkeit), kein push (n8n macht push).

CLI:
    uv run python -m tools.pipeline.weekly --korpus meta/test-korpus.txt
    uv run python -m tools.pipeline.weekly --korpus meta/test-korpus.txt --skip-llm
    uv run python -m tools.pipeline.weekly --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from tools import diff_normalize, scraper
from tools.pipeline import commit, detect_changes

log = logging.getLogger("gesetzesUpdates.weekly")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _read_law_meta(slug: str, shard: str) -> dict:
    meta_path = REPO_ROOT / "gesetze" / shard / slug / "meta.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log.warning("meta.json kaputt für %s, ignoriere", slug)
        return {}


def _summary_for(ch: detect_changes.ChangedLaw) -> str:
    if ch.is_new:
        return "neuer Volltext im Korpus"
    # v0: pauschal — pro-§-Granularität ist späterer Refinement.
    return "Volltext aktualisiert"


def _do_llm(
    ch: detect_changes.ChangedLaw,
    *,
    aenderungs_datum: str,
    quelle: str,
) -> Path | None:
    """Ruft explain.explain() auf. Bei Fehler: Warning + None — pipeline läuft weiter."""
    try:
        from tools.llm import explain as explain_mod
    except ImportError as e:
        log.error("LLM-Subpackage nicht ladbar: %s", e)
        return None

    meta = _read_law_meta(ch.slug, ch.shard)
    gesetz_titel = meta.get("langtitel") or meta.get("jurabk") or ch.slug.upper()

    try:
        result = explain_mod.explain(
            slug=ch.slug,
            norm=meta.get("jurabk", ch.slug.upper()),
            gesetz_titel=gesetz_titel,
            old_text=ch.old_text,
            new_text=ch.new_text,
            change_source=quelle,
            aenderungs_datum=aenderungs_datum,
        )
        return result.md_path
    except Exception as e:
        log.error("LLM-Call für %s fehlgeschlagen: %s — committe ohne Erklärung", ch.slug, e)
        return None


def run_pipeline(
    *,
    korpus: Path | None,
    slug: str | None,
    do_all: bool,
    skip_llm: bool,
    dry_run: bool,
    quelle: str,
) -> int:
    aenderungs_datum = datetime.now(UTC).date().isoformat()
    log.info("=== Weekly-Pipeline %s ===", aenderungs_datum)

    # 1) Scraper
    if slug:
        filter_slugs: set[str] | None = {slug}
    elif do_all:
        filter_slugs = None
    elif korpus:
        filter_slugs = scraper.read_korpus(korpus)
    else:
        log.error("Eine Quelle nötig: --korpus | --slug | --all")
        return 1

    log.info("Phase 1: Scraper …")
    rc = asyncio.run(scraper.run(filter_slugs))
    if rc not in (0, 2):  # 0 = OK, 2 = Teil-Fehler — weitermachen
        return rc

    # 2) Änderungen erkennen
    log.info("Phase 2: detect_changes …")
    try:
        changes = detect_changes.collect_changes(REPO_ROOT)
    except RuntimeError as e:
        log.error("git-Status nicht abrufbar: %s", e)
        return 3
    log.info("%d geänderte Gesetzes-MDs erkannt", len(changes))
    if not changes:
        log.info("Nichts zu tun — Pipeline beendet.")
        return 0

    if dry_run:
        for ch in changes:
            kind = "neu" if ch.is_new else "modifiziert"
            log.info("[dry-run] %s (%s) — %d → %d Zeichen",
                     ch.slug, kind, len(ch.old_text), len(ch.new_text))
        return 0

    # 3) Pro Änderung: LLM + Commit
    commit.configure_bot_identity(REPO_ROOT)
    committed_slugs: list[str] = []
    failed_slugs: list[str] = []

    for ch in changes:
        log.info("--- %s ---", ch.slug)

        meaningful = ch.is_new or diff_normalize.is_meaningful_change(ch.old_text, ch.new_text)

        paths_to_commit: list[Path] = [ch.md_path]
        # meta.json desselben Gesetzes mit committen (oft mitgeändert).
        meta_path = REPO_ROOT / "gesetze" / ch.shard / ch.slug / "meta.json"
        if meta_path.exists():
            paths_to_commit.append(meta_path)
        # _source/<shard>/<slug>/<datum>.xml mit committen
        source_dir = REPO_ROOT / "_source" / ch.shard / ch.slug
        if source_dir.exists():
            for xml_f in source_dir.glob("*.xml"):
                paths_to_commit.append(xml_f)

        if meaningful and not skip_llm:
            md = _do_llm(ch, aenderungs_datum=aenderungs_datum, quelle=quelle)
            if md is not None:
                paths_to_commit.append(md)
        elif not meaningful:
            log.info("nur kosmetische Änderung — kein LLM-Call")

        meta = _read_law_meta(ch.slug, ch.shard)
        title = meta.get("langtitel", "")
        c_input = commit.CommitInput(
            slug=ch.slug,
            title=title,
            quelle=quelle,
            eli=None,
            fna=meta.get("fna"),
            paths=paths_to_commit,
        )
        try:
            sha = commit.commit_law(c_input, summary=_summary_for(ch), repo_root=REPO_ROOT)
            log.info("commit %s — %s", sha[:8], ch.slug)
            committed_slugs.append(ch.slug)
        except Exception as e:
            log.error("Commit fehlgeschlagen für %s: %s", ch.slug, e)
            failed_slugs.append(ch.slug)

    # 4) Sammel-Commit
    week = datetime.now(UTC).strftime("%G-W%V")
    commit.summary_commit(
        repo_root=REPO_ROOT,
        n_laws=len(committed_slugs),
        week=week,
        slugs=committed_slugs,
    )

    log.info("Fertig. commits=%d, fehler=%d", len(committed_slugs), len(failed_slugs))
    return 0 if not failed_slugs else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wöchentlicher End-to-End-Lauf.")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--korpus", type=Path)
    src.add_argument("--slug", type=str)
    src.add_argument("--all", action="store_true", dest="do_all")
    parser.add_argument("--skip-llm", action="store_true", help="LLM-Stufe überspringen")
    parser.add_argument("--dry-run", action="store_true", help="Nichts committen, nur loggen")
    parser.add_argument(
        "--quelle",
        default="unbekannt",
        help="Quellangabe für Commit-Trailer (zB 'BGBl 2026 I Nr. 42')",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Anthropic-SDK ist im Pfad, aber nur nötig wenn nicht --skip-llm.
    if not args.skip_llm and not os.environ.get("ANTHROPIC_API_KEY"):
        log.warning("ANTHROPIC_API_KEY nicht gesetzt — LLM-Calls werden scheitern. "
                    "Tipp: --skip-llm für Trockenläufe.")

    return run_pipeline(
        korpus=args.korpus,
        slug=args.slug,
        do_all=args.do_all,
        skip_llm=args.skip_llm,
        dry_run=args.dry_run,
        quelle=args.quelle,
    )


if __name__ == "__main__":
    sys.exit(main())
