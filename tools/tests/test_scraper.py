from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import httpx

from tools import scraper


TOC_XML = """<?xml version="1.0" encoding="utf-8"?>
<items>
  <item><title>Buergerliches Gesetzbuch</title><link>http://www.gesetze-im-internet.de/bgb/xml.zip</link></item>
  <item><title>Strafgesetzbuch</title><link>http://www.gesetze-im-internet.de/stgb/xml.zip</link></item>
  <item><title>Andere Verordnung</title><link>http://www.gesetze-im-internet.de/xyz/xml.zip</link></item>
</items>
""".encode("utf-8")


SAMPLE_LAW_XML = """<?xml version="1.0" encoding="utf-8"?>
<dokumente builddate="20260101" doknr="BJNR_S1">
  <norm builddate="20260101" doknr="BJNR_HEAD">
    <metadaten>
      <jurabk>BGB</jurabk>
      <langue>Buergerliches Gesetzbuch</langue>
      <ausfertigung-datum>1896-08-18</ausfertigung-datum>
    </metadaten>
    <textdaten><text format="XML"><Content/></text></textdaten>
  </norm>
  <norm builddate="20260101" doknr="P1">
    <metadaten><enbez>§ 1</enbez><titel>Test</titel></metadaten>
    <textdaten>
      <text format="XML"><Content><P>Inhalt.</P></Content></text>
    </textdaten>
  </norm>
</dokumente>
""".encode("utf-8")


def _make_zip_bytes(filename: str, content: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename, content)
    return buf.getvalue()


def test_parse_toc():
    entries = scraper.parse_toc(TOC_XML)
    assert len(entries) == 3
    slugs = {e.slug for e in entries}
    assert slugs == {"bgb", "stgb", "xyz"}
    # http wird auf https umgeschrieben
    assert all(e.zip_url.startswith("https://") for e in entries)
    # Shard = erster Buchstabe
    by_slug = {e.slug: e for e in entries}
    assert by_slug["bgb"].shard == "b"
    assert by_slug["stgb"].shard == "s"


def test_read_korpus(tmp_path: Path):
    f = tmp_path / "k.txt"
    f.write_text("# kommentar\nbgb\n\nstgb\n  uwg  \n", encoding="utf-8")
    assert scraper.read_korpus(f) == {"bgb", "stgb", "uwg"}


def test_save_state_atomic(tmp_path: Path, monkeypatch):
    state_path = tmp_path / "state.json"
    monkeypatch.setattr(scraper, "STATE_PATH", state_path)
    scraper.save_state({"last_run": "now", "gesetze": {"bgb": {"etag": "abc"}}})
    loaded = json.loads(state_path.read_text(encoding="utf-8"))
    assert loaded["gesetze"]["bgb"]["etag"] == "abc"
    # Keine .state-* temp Datei zurückgelassen
    leftovers = list(tmp_path.glob(".state-*"))
    assert leftovers == []


def test_load_state_missing(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(scraper, "STATE_PATH", tmp_path / "missing.json")
    s = scraper.load_state()
    assert s == {"last_run": None, "gesetze": {}}


def test_end_to_end_with_mock_transport(tmp_path: Path, monkeypatch):
    """TOC + ein ZIP-Download + Konverter, alles mit MockTransport, ohne Netz."""
    monkeypatch.setattr(scraper, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(scraper, "SOURCE_ROOT", tmp_path / "_source")
    monkeypatch.setattr(scraper, "GESETZE_ROOT", tmp_path / "gesetze")
    monkeypatch.setattr(scraper, "REQUEST_SPACING_S", 0.0)

    zip_bytes = _make_zip_bytes("BJNR_S1.xml", SAMPLE_LAW_XML)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/gii-toc.xml"):
            return httpx.Response(200, content=TOC_XML)
        if request.url.path.endswith("/bgb/xml.zip"):
            return httpx.Response(200, content=zip_bytes, headers={"etag": "et-1"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)

    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(scraper.httpx, "AsyncClient", patched_client)

    import asyncio
    rc = asyncio.run(scraper.run(filter_slugs={"bgb"}))
    assert rc == 0

    md = (tmp_path / "gesetze" / "b" / "bgb" / "index.md").read_text(encoding="utf-8")
    assert "# Buergerliches Gesetzbuch" in md
    assert "### § 1 Test" in md

    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["gesetze"]["bgb"]["etag"] == "et-1"
    assert state["last_run"] is not None


def test_end_to_end_304_skip(tmp_path: Path, monkeypatch):
    """Bestehender ETag -> Server antwortet 304 -> Skip, kein Datei-Write."""
    monkeypatch.setattr(scraper, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(scraper, "SOURCE_ROOT", tmp_path / "_source")
    monkeypatch.setattr(scraper, "GESETZE_ROOT", tmp_path / "gesetze")
    monkeypatch.setattr(scraper, "REQUEST_SPACING_S", 0.0)

    scraper.save_state(
        {
            "last_run": "old",
            "gesetze": {"bgb": {"etag": "et-1", "last_modified": None}},
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/gii-toc.xml"):
            return httpx.Response(200, content=TOC_XML)
        if request.url.path.endswith("/bgb/xml.zip"):
            assert request.headers.get("if-none-match") == "et-1"
            return httpx.Response(304)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        scraper.httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(*a, **{**kw, "transport": transport}),
    )

    import asyncio
    rc = asyncio.run(scraper.run(filter_slugs={"bgb"}))
    assert rc == 0
    # Kein neuer Markdown-File erzeugt
    assert not (tmp_path / "gesetze" / "b" / "bgb" / "index.md").exists()
