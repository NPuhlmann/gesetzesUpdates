from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tools.pipeline import bgbl_watcher


RSS_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
  <channel>
    <title>BGBl Teil I</title>
    <item>
      <title>Gesetz zur Änderung des BGB Nr. 42</title>
      <link>https://www.recht.bund.de/eli/bund/BGBl-1/2026/42/</link>
      <guid>eli:bund:BGBl-1:2026:42</guid>
      <pubDate>Tue, 12 May 2026 10:00:00 +0200</pubDate>
    </item>
    <item>
      <title>Verordnung XYZ Nr. 99</title>
      <link>https://www.recht.bund.de/eli/bund/BGBl-1/2026/99/</link>
      <guid>eli:bund:BGBl-1:2026:99</guid>
      <pubDate>Wed, 13 May 2026 10:00:00 +0200</pubDate>
    </item>
  </channel>
</rss>""".encode("utf-8")


def test_parse_rss_basic():
    entries = bgbl_watcher._parse_rss(RSS_SAMPLE, teil="I")
    assert len(entries) == 2
    e = entries[0]
    assert e.teil == "I"
    assert e.nr == "42"
    assert e.datum == "2026-05-12"
    assert "BGBl-1/2026/42" in e.url
    assert e.matched_in_gii is False


def test_parse_rss_extract_nr_handles_missing():
    rss = """<?xml version="1.0"?>
<rss><channel>
  <item><title>Ohne Nummer</title><link>x</link><guid>g1</guid><pubDate>Tue, 12 May 2026 10:00:00 +0200</pubDate></item>
</channel></rss>""".encode("utf-8")
    entries = bgbl_watcher._parse_rss(rss, teil="II")
    assert entries[0].nr == ""


def test_merge_idempotent():
    existing = {"version": 1, "items": []}
    new_entries = bgbl_watcher._parse_rss(RSS_SAMPLE, teil="I")
    merged_once = bgbl_watcher.merge_entries(existing, new_entries)
    merged_twice = bgbl_watcher.merge_entries(merged_once, new_entries)
    assert len(merged_once["items"]) == 2
    assert len(merged_twice["items"]) == 2
    # first_seen darf nicht überschrieben werden — Felder unverändert
    assert merged_once == merged_twice


def test_merge_preserves_existing_match_state():
    existing = {
        "version": 1,
        "items": [
            {
                "id": "eli:bund:BGBl-1:2026:42",
                "titel": "alt",
                "teil": "I",
                "nr": "42",
                "datum": "2026-05-12",
                "url": "https://example.invalid",
                "first_seen": "2026-05-01",
                "matched_in_gii": True,
            }
        ],
    }
    new_entries = bgbl_watcher._parse_rss(RSS_SAMPLE, teil="I")
    merged = bgbl_watcher.merge_entries(existing, new_entries)
    by_id = {it["id"]: it for it in merged["items"]}
    assert by_id["eli:bund:BGBl-1:2026:42"]["matched_in_gii"] is True
    assert by_id["eli:bund:BGBl-1:2026:42"]["first_seen"] == "2026-05-01"


def test_flag_luecken_only_old_unmatched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bgbl_watcher, "LUECKEN_PATH", tmp_path / "lücken.md")
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"last_run": "2026-05-15T00:00:00+00:00"}), encoding="utf-8")

    today = datetime.now(UTC).date()
    old_d = (today - timedelta(days=bgbl_watcher.LATENCY_FLAG_DAYS + 1)).isoformat()
    recent_d = today.isoformat()

    pending = {
        "version": 1,
        "items": [
            # Alt, unmatched → Lücke
            {"id": "a", "titel": "X", "teil": "I", "nr": "1", "datum": old_d, "url": "u",
             "first_seen": old_d, "matched_in_gii": False},
            # Alt, matched → keine Lücke
            {"id": "b", "titel": "Y", "teil": "I", "nr": "2", "datum": old_d, "url": "u",
             "first_seen": old_d, "matched_in_gii": True},
            # Neu, unmatched → noch keine Lücke
            {"id": "c", "titel": "Z", "teil": "II", "nr": "3", "datum": recent_d, "url": "u",
             "first_seen": recent_d, "matched_in_gii": False},
        ],
    }
    luecken = bgbl_watcher.flag_luecken(pending, state)
    assert {x["id"] for x in luecken} == {"a"}

    md = (tmp_path / "lücken.md").read_text(encoding="utf-8")
    assert "# Lücken" in md
    assert "| Datum | BGBl | Nr | Titel | Link |" in md
    assert "| X |" in md
    assert "| Y |" not in md
    assert "| Z |" not in md
