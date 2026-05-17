"""BGBl-RSS-Watcher — Quervalidierung gegen gesetze-im-internet.de.

2× täglich aufgerufen vom n8n-Workflow `bgbl-watcher`:
- Liest BGBl-Teil-I und -II RSS-Feeds.
- Speichert neue Einträge in meta/pending-verkuendung.json.
- Wenn ein Eintrag älter als LATENCY_FLAG_DAYS und immer noch nicht in
  meta/state.json auftaucht: in meta/lücken.md flaggen.

Layout meta/pending-verkuendung.json:
    {
      "version": 1,
      "items": [
        {"id": "eli:...", "titel": "...", "teil": "I", "nr": "42",
         "datum": "2026-05-12", "url": "https://...", "first_seen": "2026-05-13",
         "matched_in_gii": false}
      ]
    }
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from lxml import etree

log = logging.getLogger("gesetzesUpdates.bgbl")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PENDING_PATH = REPO_ROOT / "meta" / "pending-verkuendung.json"
LUECKEN_PATH = REPO_ROOT / "meta" / "lücken.md"

# offizielle Feeds (recht.bund.de / BGBl)
FEED_TEIL_I = "https://www.recht.bund.de/static-feeds/bgbl-1.xml"
FEED_TEIL_II = "https://www.recht.bund.de/static-feeds/bgbl-2.xml"

LATENCY_FLAG_DAYS = 14
USER_AGENT = "gesetzesUpdates-Bot/0.1 (+https://github.com/NPuhlmann/gesetzesUpdates)"


@dataclass
class PendingEntry:
    id: str
    titel: str
    teil: str  # "I" oder "II"
    nr: str
    datum: str  # YYYY-MM-DD
    url: str
    first_seen: str  # YYYY-MM-DD
    matched_in_gii: bool = False


def _parse_rss(xml_bytes: bytes, *, teil: str) -> list[PendingEntry]:
    """Akzeptiert klassisches RSS 2.0 (channel/item) und Atom (feed/entry).

    BGBl-Feed ist RSS 2.0 — Atom-Pfad als Fallback für ggf. Migration.
    Bei unbekanntem Schema: leere Liste + Warning.
    """
    root = etree.fromstring(xml_bytes)
    today = datetime.now(UTC).date().isoformat()
    entries: list[PendingEntry] = []

    items = root.findall(".//item")
    if items:
        for it in items:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            guid = (it.findtext("guid") or link).strip()
            pub = (it.findtext("pubDate") or "").strip()
            try:
                dt = datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %z").date()
            except ValueError:
                dt = datetime.now(UTC).date()
            nr = _extract_nr(title)
            entries.append(PendingEntry(
                id=guid or link, titel=title, teil=teil, nr=nr,
                datum=dt.isoformat(), url=link, first_seen=today,
            ))
        return entries

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for e in root.findall(".//atom:entry", ns):
        title = (e.findtext("atom:title", namespaces=ns) or "").strip()
        link_el = e.find("atom:link", ns)
        link = (link_el.get("href") if link_el is not None else "") or ""
        eid = (e.findtext("atom:id", namespaces=ns) or link).strip()
        pub = (e.findtext("atom:updated", namespaces=ns) or
               e.findtext("atom:published", namespaces=ns) or "").strip()
        try:
            dt = datetime.fromisoformat(pub.replace("Z", "+00:00")).date()
        except ValueError:
            dt = datetime.now(UTC).date()
        nr = _extract_nr(title)
        entries.append(PendingEntry(
            id=eid or link, titel=title, teil=teil, nr=nr,
            datum=dt.isoformat(), url=link, first_seen=today,
        ))

    if not entries:
        log.warning("BGBl-Feed Teil %s: keine Einträge geparst (Schema-Wechsel?)", teil)
    return entries


def _extract_nr(title: str) -> str:
    """Heuristik: 'Nr. 42' → '42'. Plan-Akzeptanzkriterium: best-effort."""
    import re
    m = re.search(r"Nr\.?\s*(\d+)", title)
    return m.group(1) if m else ""


def load_pending() -> dict:
    if not PENDING_PATH.exists():
        return {"version": 1, "items": []}
    return json.loads(PENDING_PATH.read_text(encoding="utf-8"))


def save_pending(data: dict) -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def merge_entries(existing: dict, new_entries: list[PendingEntry]) -> dict:
    """Idempotente Merge — dedup nach id, first_seen wird *nicht* überschrieben."""
    by_id: dict[str, dict] = {it["id"]: it for it in existing.get("items", [])}
    for e in new_entries:
        if e.id not in by_id:
            by_id[e.id] = asdict(e)
    items = sorted(by_id.values(), key=lambda x: x["datum"], reverse=True)
    return {"version": 1, "items": items}


def flag_luecken(pending: dict, state_path: Path) -> list[dict]:
    """Listet Pending-Einträge, die seit > LATENCY_FLAG_DAYS noch nicht in GII sind.

    `matched_in_gii` muss vorher von der Pipeline gesetzt werden; bis dahin
    sind alle nicht-matched älter als Frist → Lücken.
    """
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    last_run = state.get("last_run", "")
    today = datetime.now(UTC).date()
    luecken = []
    for it in pending.get("items", []):
        if it.get("matched_in_gii"):
            continue
        try:
            d = date.fromisoformat(it["datum"])
        except (KeyError, ValueError):
            continue
        if (today - d) >= timedelta(days=LATENCY_FLAG_DAYS):
            luecken.append(it)
    if luecken:
        write_luecken_md(luecken, last_run=last_run)
    return luecken


def write_luecken_md(luecken: list[dict], *, last_run: str) -> None:
    """Schreibt meta/lücken.md, sortiert nach Datum desc."""
    lines = [
        "# Lücken — Verkündungen ohne Volltext",
        "",
        f"Stand: {datetime.now(UTC).date().isoformat()}",
        f"Letzter Pipeline-Lauf: {last_run or 'unbekannt'}",
        "",
        f"Einträge: seit > {LATENCY_FLAG_DAYS} Tagen im BGBl verkündet,",
        "aber noch nicht über gesetze-im-internet.de erschienen.",
        "",
        "| Datum | BGBl | Nr | Titel | Link |",
        "|---|---|---|---|---|",
    ]
    for it in sorted(luecken, key=lambda x: x.get("datum", ""), reverse=True):
        titel = it.get("titel", "").replace("|", "/")
        lines.append(
            f"| {it.get('datum')} | {it.get('teil')} | {it.get('nr', '')} | "
            f"{titel} | {it.get('url', '')} |"
        )
    LUECKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    LUECKEN_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def fetch_feeds(client: httpx.Client) -> list[PendingEntry]:
    out: list[PendingEntry] = []
    for url, teil in ((FEED_TEIL_I, "I"), (FEED_TEIL_II, "II")):
        log.info("GET %s", url)
        try:
            resp = client.get(url, timeout=20)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            log.warning("Feed Teil %s nicht erreichbar: %s", teil, e)
            continue
        out.extend(_parse_rss(resp.content, teil=teil))
    return out


def run(*, client: httpx.Client | None = None) -> int:
    own_client = client is None
    if own_client:
        client = httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        new = fetch_feeds(client)  # type: ignore[arg-type]
        pending = load_pending()
        merged = merge_entries(pending, new)
        save_pending(merged)
        luecken = flag_luecken(merged, REPO_ROOT / "meta" / "state.json")
        log.info("BGBl-Watcher fertig: %d neue, %d total, %d Lücken",
                 len(new), len(merged.get("items", [])), len(luecken))
    finally:
        if own_client and client is not None:
            client.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BGBl-RSS-Watcher")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return run()


if __name__ == "__main__":
    sys.exit(main())
