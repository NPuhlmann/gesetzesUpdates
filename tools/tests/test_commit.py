from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.pipeline import commit


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def tmp_repo(tmp_path: Path) -> Path:
    _git(["init", "-q", "-b", "main"], cwd=tmp_path)
    _git(["config", "user.email", "test@example.com"], cwd=tmp_path)
    _git(["config", "user.name", "Test"], cwd=tmp_path)
    _git(["config", "commit.gpgsign", "false"], cwd=tmp_path)
    (tmp_path / "gesetze" / "b" / "bgb").mkdir(parents=True)
    (tmp_path / "gesetze" / "b" / "bgb" / "index.md").write_text("# BGB\n", encoding="utf-8")
    _git(["add", "."], cwd=tmp_path)
    _git(["commit", "-q", "-m", "init"], cwd=tmp_path)
    return tmp_path


def test_build_message_minimal():
    c = commit.CommitInput(
        slug="bgb",
        title="Bürgerliches Gesetzbuch",
        quelle="unbekannt",
        eli=None,
        fna=None,
        paths=[],
    )
    msg = commit.build_message(c, summary="§ 1 geändert")
    assert msg.startswith("bgb: § 1 geändert\n")
    assert "Stammgesetz: Bürgerliches Gesetzbuch" in msg
    assert "Quelle:" not in msg  # bei "unbekannt" weglassen
    assert "ELI:" not in msg
    assert "FNA:" not in msg


def test_build_message_full():
    c = commit.CommitInput(
        slug="bgb",
        title="Bürgerliches Gesetzbuch",
        quelle="BGBl 2026 I Nr. 42",
        eli="https://www.recht.bund.de/eli/bund/BGBl-1/2026/42/",
        fna="400-2",
        paths=[],
    )
    msg = commit.build_message(c, summary="§§ 312, 312a geändert")
    assert "bgb: §§ 312, 312a geändert" in msg
    assert "Quelle: BGBl 2026 I Nr. 42" in msg
    assert "ELI: https://www.recht.bund.de/eli/bund/BGBl-1/2026/42/" in msg
    assert "Stammgesetz: Bürgerliches Gesetzbuch" in msg
    assert "FNA: 400-2" in msg


def test_commit_law_creates_commit(tmp_repo: Path):
    md = tmp_repo / "gesetze" / "b" / "bgb" / "index.md"
    md.write_text("# BGB\n\nNeuer Inhalt.\n", encoding="utf-8")

    c = commit.CommitInput(
        slug="bgb",
        title="Bürgerliches Gesetzbuch",
        quelle="BGBl 2026 I Nr. 42",
        eli=None,
        fna=None,
        paths=[md],
    )
    sha = commit.commit_law(c, summary="Volltext aktualisiert", repo_root=tmp_repo)
    assert len(sha) == 40

    log = subprocess.run(
        ["git", "log", "-1", "--pretty=%B"], cwd=tmp_repo, capture_output=True, text=True, check=True
    ).stdout
    assert "bgb: Volltext aktualisiert" in log
    assert "Quelle: BGBl 2026 I Nr. 42" in log


def test_summary_commit_only_for_multiple(tmp_repo: Path):
    # Mit 1 Gesetz: kein Sammel-Commit.
    sha = commit.summary_commit(repo_root=tmp_repo, n_laws=1, week="2026-W20", slugs=["bgb"])
    assert sha is None

    # Mit 2+: ja.
    sha = commit.summary_commit(repo_root=tmp_repo, n_laws=2, week="2026-W20", slugs=["bgb", "stgb"])
    assert sha is not None
    assert len(sha) == 40
    log = subprocess.run(
        ["git", "log", "-1", "--pretty=%B"], cwd=tmp_repo, capture_output=True, text=True, check=True
    ).stdout
    assert "kw 2026-W20" in log
    assert "- bgb" in log
    assert "- stgb" in log
