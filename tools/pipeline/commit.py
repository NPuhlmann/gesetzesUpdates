"""Commit-Helfer für die wöchentliche Pipeline.

Strategie aus docs/plan/phase-b.html B.3:
- Pro geänderten Gesetz ein Commit (Trailer "Stammgesetz:", "FNA:" optional).
- Wenn mehrere Gesetze in einem Lauf: alle Commits direkt auf main; eine
  Merge-Commit-artige Strategie wäre für Multi-Source-Branches sinnvoll —
  v0 macht *einen* zusammenfassenden Tag-Commit, kein echter Merge.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("gesetzesUpdates.commit")

BOT_NAME = "GesetzesUpdates Bot"
BOT_EMAIL = "bot@gesetzesupdates.invalid"


@dataclass(frozen=True)
class CommitInput:
    slug: str
    title: str  # langtitel aus meta.json
    quelle: str  # zB "BGBl 2026 I Nr. 42" oder "unbekannt"
    eli: str | None  # ELI-URL falls vorhanden
    fna: str | None  # Fundstellennachweis-A-Nummer
    paths: list[Path]  # zu staging: index.md, meta.json, _source/...xml, changes/...md


def build_message(c: CommitInput, *, summary: str) -> str:
    """Erzeugt eine Commit-Message nach Plan-Konvention.

    `summary` ist die kurze Aktions-Zeile, zB "§§ 312, 312a geändert" oder
    "Volltext aktualisiert".
    """
    lines = [f"{c.slug}: {summary}", ""]
    if c.quelle and c.quelle.lower() != "unbekannt":
        lines.append(f"Quelle: {c.quelle}")
    if c.eli:
        lines.append(f"ELI: {c.eli}")
    if c.title:
        lines.append(f"Stammgesetz: {c.title}")
    if c.fna:
        lines.append(f"FNA: {c.fna}")
    # Trailing newline garantieren.
    return "\n".join(lines).rstrip() + "\n"


def _git(args: list[str], cwd: Path) -> None:
    log.debug("git %s", " ".join(args))
    subprocess.run(["git", *args], cwd=cwd, check=True)


def configure_bot_identity(repo_root: Path) -> None:
    """Setzt user.name/user.email *lokal* im Repo (nicht global!)."""
    _git(["config", "user.name", BOT_NAME], cwd=repo_root)
    _git(["config", "user.email", BOT_EMAIL], cwd=repo_root)


def commit_law(c: CommitInput, *, summary: str, repo_root: Path) -> str:
    """Staged die übergebenen Pfade und committet. Liefert SHA."""
    rel_paths = []
    for p in c.paths:
        try:
            rel = str(p.relative_to(repo_root))
        except ValueError:
            rel = str(p)
        rel_paths.append(rel)
    _git(["add", "--", *rel_paths], cwd=repo_root)

    msg = build_message(c, summary=summary)
    # -m mehrfach erzeugt Absätze; wir geben die ganze Nachricht via stdin.
    result = subprocess.run(
        ["git", "commit", "-F", "-"],
        cwd=repo_root,
        input=msg,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        # Möglicherweise: nichts gestaged (z.B. weil Datei identisch)
        log.warning("git commit returned %d: %s", result.returncode, result.stderr.strip())
        raise RuntimeError(result.stderr.strip())

    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout.strip()
    return sha


def summary_commit(*, repo_root: Path, n_laws: int, week: str, slugs: list[str]) -> str | None:
    """Optionaler abschließender Sammel-Commit. Nur wenn n_laws > 1.

    Keine echte Merge-Commit-Topologie (Pipeline schreibt linear auf main),
    aber ein semantisch markierter Commit hilft beim Browsing.
    """
    if n_laws < 2:
        return None
    body = "\n".join([f"- {s}" for s in sorted(slugs)])
    msg = f"chore: zusammenfassung kw {week} ({n_laws} gesetze)\n\n{body}\n"
    result = subprocess.run(
        ["git", "commit", "--allow-empty", "-F", "-"],
        cwd=repo_root,
        input=msg,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        log.warning("Summary commit fehlgeschlagen: %s", result.stderr.strip())
        return None
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout.strip()
    return sha
