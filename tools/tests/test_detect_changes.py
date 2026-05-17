from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.pipeline import detect_changes


def _git(args: list[str], cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def tmp_repo(tmp_path: Path) -> Path:
    _git(["init", "-q", "-b", "main"], cwd=tmp_path)
    _git(["config", "user.email", "test@example.com"], cwd=tmp_path)
    _git(["config", "user.name", "Test"], cwd=tmp_path)
    _git(["config", "commit.gpgsign", "false"], cwd=tmp_path)
    (tmp_path / "gesetze" / "b" / "bgb").mkdir(parents=True)
    (tmp_path / "gesetze" / "b" / "bgb" / "index.md").write_text(
        "# BGB\n\n## § 1\n\nAlter Text.\n", encoding="utf-8"
    )
    _git(["add", "."], cwd=tmp_path)
    _git(["commit", "-q", "-m", "init"], cwd=tmp_path)
    return tmp_path


def test_no_changes_returns_empty_list(tmp_repo: Path):
    assert detect_changes.collect_changes(tmp_repo) == []


def test_detects_modified_file(tmp_repo: Path):
    md = tmp_repo / "gesetze" / "b" / "bgb" / "index.md"
    md.write_text("# BGB\n\n## § 1\n\nNEUER Text.\n", encoding="utf-8")
    changes = detect_changes.collect_changes(tmp_repo)
    assert len(changes) == 1
    ch = changes[0]
    assert ch.slug == "bgb"
    assert ch.shard == "b"
    assert ch.is_new is False
    assert "Alter Text" in ch.old_text
    assert "NEUER Text" in ch.new_text


def test_detects_new_file(tmp_repo: Path):
    new_law_dir = tmp_repo / "gesetze" / "s" / "stgb"
    new_law_dir.mkdir(parents=True)
    (new_law_dir / "index.md").write_text("# StGB\n", encoding="utf-8")
    changes = detect_changes.collect_changes(tmp_repo)
    slugs = {c.slug for c in changes}
    assert slugs == {"stgb"}
    ch = next(c for c in changes if c.slug == "stgb")
    assert ch.is_new
    assert ch.old_text == ""


def test_ignores_non_index_md(tmp_repo: Path):
    # meta.json-Änderung alleine soll keine ChangedLaw werden.
    (tmp_repo / "gesetze" / "b" / "bgb" / "meta.json").write_text("{}", encoding="utf-8")
    changes = detect_changes.collect_changes(tmp_repo)
    assert changes == []


def test_ignores_files_outside_gesetze(tmp_repo: Path):
    (tmp_repo / "README.md").write_text("changed", encoding="utf-8")
    changes = detect_changes.collect_changes(tmp_repo)
    assert changes == []


def test_raises_when_not_a_repo(tmp_path: Path):
    with pytest.raises(RuntimeError):
        detect_changes.collect_changes(tmp_path)
