"""Scraper für gesetze-im-internet.de.

Lädt das Inhaltsverzeichnis (gii-toc.xml), filtert nach Korpus oder Slug,
holt die XML-ZIPs konkurrent mit Rate-Limit, archiviert das Roh-XML unter
_source/ und ruft den Konverter auf, der nach gesetze/ schreibt.

CLI:
    uv run python -m tools.scraper --korpus meta/test-korpus.txt
    uv run python -m tools.scraper --slug bgb
    uv run python -m tools.scraper --all          # Vollbootstrap
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
from lxml import etree

from tools import xml_to_md

TOC_URL = "https://www.gesetze-im-internet.de/gii-toc.xml"
USER_AGENT = "gesetzesUpdates-Bot/0.1 (+https://github.com/NPuhlmann/gesetzesUpdates)"
MAX_CONCURRENT = 5
REQUEST_SPACING_S = 0.2
HTTP_TIMEOUT_S = 30.0
RETRY_DELAYS_S = (1.0, 2.0, 4.0)

REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = REPO_ROOT / "meta" / "state.json"
SOURCE_ROOT = REPO_ROOT / "_source"
GESETZE_ROOT = REPO_ROOT / "gesetze"

log = logging.getLogger("gesetzesUpdates.scraper")


@dataclass(frozen=True)
class TocEntry:
    title: str
    slug: str
    zip_url: str

    @property
    def shard(self) -> str:
        return self.slug[0] if self.slug else "_"


def parse_toc(xml_bytes: bytes) -> list[TocEntry]:
    """Parst gii-toc.xml in TocEntry-Liste. Slug = vorletztes Pfad-Segment der ZIP-URL."""
    root = etree.fromstring(xml_bytes)
    entries: list[TocEntry] = []
    for item in root.iter("item"):
        title_el = item.find("title")
        link_el = item.find("link")
        if title_el is None or link_el is None or not link_el.text:
            continue
        zip_url = link_el.text.strip().replace("http://", "https://", 1)
        path_parts = [p for p in urlparse(zip_url).path.split("/") if p]
        if len(path_parts) < 2:
            log.warning("Unerwartete URL-Struktur, übersprungen: %s", zip_url)
            continue
        slug = path_parts[-2]
        entries.append(TocEntry(title=title_el.text or "", slug=slug, zip_url=zip_url))
    return entries


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"last_run": None, "gesetze": {}}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    """Atomisch via temp + rename."""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=STATE_PATH.parent, prefix=".state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp_path, STATE_PATH)
    except Exception:
        Path(tmp_path).unlink(missing_ok=True)
        raise


def read_korpus(path: Path) -> set[str]:
    """Liest Slug-Liste aus Textdatei; '#'-Zeilen und Leerzeilen ignoriert."""
    slugs: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            slugs.add(s)
    return slugs


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    """HTTP mit 3× exponential backoff bei 5xx/Timeout/Connect-Fehler."""
    last_exc: Exception | None = None
    for attempt, delay in enumerate((0.0,) + RETRY_DELAYS_S):
        if delay > 0:
            await asyncio.sleep(delay)
        try:
            resp = await client.request(method, url, **kwargs)
            if 500 <= resp.status_code < 600:
                log.warning("HTTP %d für %s, Versuch %d", resp.status_code, url, attempt + 1)
                last_exc = httpx.HTTPStatusError(
                    f"{resp.status_code}", request=resp.request, response=resp
                )
                continue
            return resp
        except (httpx.TimeoutException, httpx.ConnectError) as e:
            log.warning("Netzwerk-Fehler für %s (%s), Versuch %d", url, e, attempt + 1)
            last_exc = e
    assert last_exc is not None
    raise last_exc


async def fetch_toc(client: httpx.AsyncClient) -> list[TocEntry]:
    log.info("Lade TOC: %s", TOC_URL)
    resp = await _request_with_retry(client, "GET", TOC_URL)
    resp.raise_for_status()
    entries = parse_toc(resp.content)
    log.info("TOC enthält %d Einträge", len(entries))
    return entries


async def fetch_and_convert_one(
    client: httpx.AsyncClient,
    entry: TocEntry,
    state: dict,
    sem: asyncio.Semaphore,
) -> tuple[str, dict | None]:
    """Lädt ein Gesetz, extrahiert XML, ruft Konverter auf.

    Returns: (slug, neuer state-Eintrag) oder (slug, None) bei skip.
    """
    async with sem:
        await asyncio.sleep(REQUEST_SPACING_S)
        prev = state.get("gesetze", {}).get(entry.slug, {})
        headers: dict[str, str] = {}
        if etag := prev.get("etag"):
            headers["If-None-Match"] = etag
        if lm := prev.get("last_modified"):
            headers["If-Modified-Since"] = lm

        log.info("GET %s", entry.zip_url)
        resp = await _request_with_retry(client, "GET", entry.zip_url, headers=headers)
        if resp.status_code == 304:
            log.info("  unverändert (304), skip: %s", entry.slug)
            return entry.slug, None
        resp.raise_for_status()

        today = datetime.now(UTC).date().isoformat()
        source_dir = SOURCE_ROOT / entry.shard / entry.slug
        source_dir.mkdir(parents=True, exist_ok=True)
        xml_path = source_dir / f"{today}.xml"

        attachments: list[Path] = []
        with tempfile.TemporaryDirectory() as tmp:
            tmp_zip = Path(tmp) / "law.zip"
            tmp_zip.write_bytes(resp.content)
            extract_dir = Path(tmp) / "extracted"
            extract_dir.mkdir()
            try:
                with zipfile.ZipFile(tmp_zip) as zf:
                    zf.extractall(extract_dir)
            except zipfile.BadZipFile:
                log.error("Kaputte ZIP für %s, abgebrochen", entry.slug)
                raise

            xml_files = list(extract_dir.glob("*.xml"))
            if not xml_files:
                log.error("Keine XML in ZIP für %s", entry.slug)
                raise FileNotFoundError(f"keine XML in {entry.zip_url}")
            if len(xml_files) > 1:
                log.warning("Mehr als eine XML in ZIP für %s, nehme erste", entry.slug)

            xml_path.write_bytes(xml_files[0].read_bytes())
            for f in extract_dir.iterdir():
                if f.suffix.lower() != ".xml" and f.is_file():
                    attachments.append(f)

            target_law_dir = GESETZE_ROOT / entry.shard / entry.slug
            target_law_dir.mkdir(parents=True, exist_ok=True)
            if attachments:
                anl_dir = target_law_dir / "anlagen"
                anl_dir.mkdir(exist_ok=True)
                for f in attachments:
                    (anl_dir / f.name).write_bytes(f.read_bytes())

            xml_to_md.convert(
                xml_path=xml_path,
                slug=entry.slug,
                gesetze_root=GESETZE_ROOT,
                quelle_url=entry.zip_url.rsplit("/", 1)[0] + "/",
                xml_quelle=entry.zip_url,
            )

        try:
            rel_xml = str(xml_path.relative_to(REPO_ROOT))
        except ValueError:
            rel_xml = str(xml_path)
        return entry.slug, {
            "etag": resp.headers.get("etag"),
            "last_modified": resp.headers.get("last-modified"),
            "xml_path": rel_xml,
            "converted_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "title": entry.title,
        }


async def run(filter_slugs: set[str] | None) -> int:
    state = load_state()
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_S,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:
        entries = await fetch_toc(client)

        if filter_slugs is not None:
            requested = filter_slugs
            available = {e.slug for e in entries}
            missing = requested - available
            for s in sorted(missing):
                log.warning("Slug nicht im TOC gefunden: %s", s)
            entries = [e for e in entries if e.slug in requested]
            log.info("Nach Filter: %d Einträge", len(entries))

        if not entries:
            log.error("Keine Einträge zu verarbeiten.")
            return 1

        sem = asyncio.Semaphore(MAX_CONCURRENT)
        tasks = [fetch_and_convert_one(client, e, state, sem) for e in entries]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    failed = 0
    for entry, result in zip(entries, results, strict=True):
        if isinstance(result, BaseException):
            log.error("FEHLER bei %s: %s", entry.slug, result)
            failed += 1
            continue
        slug, new_state = result
        if new_state is not None:
            state.setdefault("gesetze", {})[slug] = new_state

    state["last_run"] = datetime.now(UTC).isoformat(timespec="seconds")
    save_state(state)

    log.info("Fertig. %d Einträge, %d Fehler.", len(entries), failed)
    return 0 if failed == 0 else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scraper für gesetze-im-internet.de")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--korpus", type=Path, help="Pfad zu Korpus-Datei (eine Slug pro Zeile)")
    group.add_argument("--slug", type=str, help="Ein einzelnes Slug")
    group.add_argument("--all", action="store_true", help="Vollbootstrap aller TOC-Einträge")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.all:
        filter_slugs: set[str] | None = None
    elif args.slug:
        filter_slugs = {args.slug}
    else:
        filter_slugs = read_korpus(args.korpus)
        log.info("Korpus: %d Slugs (%s)", len(filter_slugs), ", ".join(sorted(filter_slugs)))

    return asyncio.run(run(filter_slugs))


if __name__ == "__main__":
    sys.exit(main())
