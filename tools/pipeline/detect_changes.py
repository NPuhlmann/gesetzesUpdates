"""Erkennt geänderte Gesetzes-Markdown-Dateien gegenüber HEAD.

Wird zwischen Scraper und LLM-Stufe geschaltet:
    scraper.py schreibt index.md → detect_changes.collect() liefert
    [ChangedLaw(slug, old_text, new_text, ...)] → explain.py konsumiert.

Nutzt `git` als Wahrheits-Quelle (kein eigenes Diff-Tracking):
- Modifiziert: Datei existiert in HEAD, Inhalt unterscheidet sich.
- Neu: Datei in working tree, aber nicht in HEAD.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ChangedLaw:
    slug: str
    shard: str
    md_path: Path  # absoluter Pfad
    rel_path: str  # repo-relativ, zB "gesetze/b/bgb/index.md"
    old_text: str  # leer wenn neu
    new_text: str
    is_new: bool


def _run_git(args: list[str], cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _file_at_head(rel_path: str, repo_root: Path) -> str | None:
    """Liefert Datei-Inhalt aus HEAD oder None falls dort nicht existent."""
    result = subprocess.run(
        ["git", "show", f"HEAD:{rel_path}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def _slug_and_shard_from_path(rel_path: str) -> tuple[str, str] | None:
    """gesetze/b/bgb/index.md -> ('bgb', 'b'); sonst None."""
    parts = rel_path.split("/")
    if len(parts) < 4 or parts[0] != "gesetze" or parts[-1] != "index.md":
        return None
    return parts[2], parts[1]


def collect_changes(repo_root: Path) -> list[ChangedLaw]:
    """Listet Geänderte+Neue Gesetzes-MDs im working tree gegen HEAD.

    Wirft RuntimeError, wenn `repo_root` kein git-Repo ist.
    """
    # -z für NUL-Separation (sicher mit Unicode-Pfaden).
    # --untracked-files=all expandiert neue Verzeichnisse zu einzelnen Dateien,
    # sonst zeigt git nur 'gesetze/s/' statt 'gesetze/s/stgb/index.md'.
    status_out = _run_git(
        ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "gesetze/"],
        cwd=repo_root,
    )
    entries = [e for e in status_out.split("\0") if e]

    changes: list[ChangedLaw] = []
    for entry in entries:
        # Format: "XY <path>" — X=index, Y=working tree.
        if len(entry) < 4:
            continue
        status = entry[:2]
        rel_path = entry[3:]
        # Nur index.md interessiert uns für Inhalts-Erklärungen.
        sl = _slug_and_shard_from_path(rel_path)
        if sl is None:
            continue
        slug, shard = sl

        # M/A/?? sind relevant; D ignorieren (Löschung kein LLM-Fall).
        if status.strip() in ("D", "DD"):
            continue

        md_path = repo_root / rel_path
        if not md_path.exists():
            continue
        new_text = md_path.read_text(encoding="utf-8")
        old_text = _file_at_head(rel_path, repo_root)
        is_new = old_text is None
        changes.append(
            ChangedLaw(
                slug=slug,
                shard=shard,
                md_path=md_path,
                rel_path=rel_path,
                old_text=old_text or "",
                new_text=new_text,
                is_new=is_new,
            )
        )
    return changes
