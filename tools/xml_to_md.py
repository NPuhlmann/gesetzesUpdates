"""Konverter GII-XML (gii-norm.dtd 1.01) -> Markdown.

Konventionen aus docs/plan/architektur.html:
  * # Gesetz, ## Buch/Abschnitt, ### §/Art.
  * Ein Absatz (P-Element) pro Zeile, Leerzeile zwischen Absätzen.
  * Sätze NICHT umbrechen.
  * KEIN YAML-Frontmatter im MD. Metadaten in separater meta.json.
"""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from lxml import etree

CONVERTER_VERSION = "0.1.0"

log = logging.getLogger("gesetzesUpdates.xml_to_md")


@dataclass
class ConvertResult:
    md_path: Path
    meta_path: Path
    num_norms: int
    num_paragraphs: int


def convert(
    *,
    xml_path: Path,
    slug: str,
    gesetze_root: Path,
    quelle_url: str,
    xml_quelle: str,
) -> ConvertResult:
    """Liest GII-XML, schreibt index.md + meta.json. Idempotent."""
    tree = etree.parse(str(xml_path))
    root = tree.getroot()
    norms = root.findall("norm")
    if not norms:
        raise ValueError(f"keine <norm> in {xml_path}")

    head_meta = _extract_head_metadata(norms[0])

    md_lines: list[str] = []
    langtitel = head_meta.get("langtitel") or head_meta.get("kurztitel") or slug.upper()
    md_lines.append(f"# {_oneline(langtitel)}")
    md_lines.append("")
    if head_meta.get("ausfertigung_datum"):
        md_lines.append(f"*Ausfertigung: {head_meta['ausfertigung_datum']}*")
        md_lines.append("")

    num_paragraphs = 0
    for norm in norms:
        block, paragraphs = _render_norm(norm)
        if block:
            md_lines.append(block)
            md_lines.append("")
            num_paragraphs += paragraphs

    md_text = _normalize_whitespace("\n".join(md_lines))

    target_dir = gesetze_root / (slug[0] if slug else "_") / slug
    target_dir.mkdir(parents=True, exist_ok=True)
    md_path = target_dir / "index.md"
    meta_path = target_dir / "meta.json"

    md_path.write_text(md_text, encoding="utf-8")

    meta_full = {
        "slug": slug,
        "jurabk": head_meta.get("jurabk"),
        "amtabk": head_meta.get("amtabk"),
        "langtitel": head_meta.get("langtitel"),
        "kurztitel": head_meta.get("kurztitel"),
        "ausfertigung_datum": head_meta.get("ausfertigung_datum"),
        "fundstelle": head_meta.get("fundstelle"),
        "standangabe": head_meta.get("standangabe"),
        "quelle_url": quelle_url,
        "xml_quelle": xml_quelle,
        "konvertiert_am": datetime.now(UTC).date().isoformat(),
        "konverter_version": CONVERTER_VERSION,
    }
    meta_path.write_text(
        json.dumps(meta_full, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return ConvertResult(
        md_path=md_path,
        meta_path=meta_path,
        num_norms=len(norms),
        num_paragraphs=num_paragraphs,
    )


# ---------- Metadaten ----------

def _extract_head_metadata(norm: etree._Element) -> dict:
    md = norm.find("metadaten")
    if md is None:
        return {}
    out: dict[str, str | None] = {}

    out["jurabk"] = _first_text(md, "jurabk")
    out["amtabk"] = _first_text(md, "amtabk")
    out["ausfertigung_datum"] = _first_text(md, "ausfertigung-datum")

    # Langtitel kann <langue> ODER <langtitel> heißen, je nach Version.
    out["langtitel"] = _first_text(md, "langue") or _first_text(md, "langtitel")
    out["kurztitel"] = _first_text(md, "kurzue") or _first_text(md, "kurztitel")
    out["standangabe"] = _join_text(md.findall("standangabe"))

    fundstelle_parts: list[str] = []
    for fs in md.findall("fundstelle"):
        periodikum = _first_text(fs, "periodikum")
        zitstelle = _first_text(fs, "zitstelle")
        if periodikum and zitstelle:
            fundstelle_parts.append(f"{periodikum} {zitstelle}")
        elif zitstelle:
            fundstelle_parts.append(zitstelle)
    out["fundstelle"] = "; ".join(fundstelle_parts) if fundstelle_parts else None

    return out


def _first_text(parent: etree._Element, tag: str) -> str | None:
    el = parent.find(tag)
    if el is None:
        return None
    txt = "".join(el.itertext()).strip()
    return txt or None


_WS_COLLAPSE_RE = re.compile(r"\s+")


def _oneline(text: str) -> str:
    """Headings sind einzeilig — Newlines + Mehrfach-Whitespace zu einem Space."""
    return _WS_COLLAPSE_RE.sub(" ", text).strip()


def _join_text(elements: list[etree._Element]) -> str | None:
    parts = []
    for el in elements:
        t = "".join(el.itertext()).strip()
        if t:
            parts.append(t)
    return " | ".join(parts) if parts else None


# ---------- Norm-Block ----------

def _render_norm(norm: etree._Element) -> tuple[str, int]:
    """Rendert eine einzelne <norm> als MD-Block. Returns (block, num_P)."""
    md = norm.find("metadaten")
    gliederung = md.find("gliederungseinheit") if md is not None else None
    enbez = _first_text(md, "enbez") if md is not None else None
    titel = _first_text(md, "titel") if md is not None else None

    body, paragraphs = _render_textdaten(norm.find("textdaten"))

    # Fall 1: reine Gliederungs-Norm (Buch/Abschnitt/Titel) — kein enbez, kein Body
    if gliederung is not None and not enbez and not body.strip():
        return _render_gliederung(gliederung), 0

    # Fall 2: Paragraph/Artikel mit enbez (§ N, Art N, …)
    if enbez:
        heading_text = _oneline(enbez)
        if titel:
            heading_text = f"{heading_text} {_oneline(titel)}"
        # Prefix mit Gliederung-Heading falls vorhanden und nicht in vorheriger Norm gerendert
        # -> übersprungen; reine Gliederungsnorm kommt separat als eigene <norm>.
        block_lines = [f"### {heading_text}"]
        if body.strip():
            block_lines.append("")
            block_lines.append(body.rstrip())
        return "\n".join(block_lines), paragraphs

    # Fall 3: Kopf-Norm (Stammtext) — Titel ist schon in document head gerendert.
    # Body, falls vorhanden (z.B. Inhaltsübersicht), ausgeben ohne weitere Heading.
    if body.strip():
        return body.rstrip(), paragraphs

    return "", 0


def _render_gliederung(gliederung: etree._Element) -> str:
    """Buch/Abschnitt/Titel — Heading-Level aus gliederungskennzahl-Länge."""
    kennzahl = _first_text(gliederung, "gliederungskennzahl") or ""
    bez = _oneline(_first_text(gliederung, "gliederungsbez") or "")
    titel = _oneline(_first_text(gliederung, "gliederungstitel") or "")

    # Tiefe: jede Hierarchieebene hat typischerweise 3 Ziffern; max ## bis ######
    depth = max(1, min(5, len(kennzahl) // 3 if kennzahl else 1))
    hashes = "#" * (depth + 1)  # ## für depth=1, ### für depth=2, ...

    header_parts = [p for p in (bez, titel) if p]
    header = " — ".join(header_parts) if len(header_parts) > 1 else (header_parts[0] if header_parts else "")
    return f"{hashes} {header}" if header else ""


# ---------- Textdaten ----------

def _render_textdaten(textdaten: etree._Element | None) -> tuple[str, int]:
    if textdaten is None:
        return "", 0
    text_el = textdaten.find("text")
    if text_el is None:
        return "", 0
    content = text_el.find("Content")
    if content is None:
        return "", 0
    return _render_content(content)


def _is_element(node) -> bool:
    """True für echte Elements; False für Comments/ProcessingInstructions.

    lxml-Iteration über `for child in element` liefert auch Kommentare und PIs;
    deren .tag ist eine Cython-Funktion und QName() würde dort crashen.
    """
    return isinstance(node.tag, str)


def _render_content(content: etree._Element) -> tuple[str, int]:
    """Walk Top-Level-Children von <Content>."""
    out_lines: list[str] = []
    num_p = 0
    for child in content:
        if not _is_element(child):
            continue
        tag = etree.QName(child).localname
        if tag == "P":
            line = _render_paragraph(child)
            if line:
                out_lines.append(line)
                out_lines.append("")
                num_p += 1
        elif tag in ("DL", "OL", "UL"):
            out_lines.append(_render_list(child))
            out_lines.append("")
        elif tag == "table":
            out_lines.append(_render_table_block(child))
            out_lines.append("")
        elif tag == "BR":
            # Inhaltsleere Trennzeile – ignorieren
            continue
        elif tag in ("Title", "Subtitle"):
            level = "####" if tag == "Title" else "#####"
            t = _oneline(_flatten_inline(child))
            if t:
                out_lines.append(f"{level} {t}")
                out_lines.append("")
        else:
            # Unbekannt: Klartext extrahieren, Tag-Hinweis loggen
            log.debug("Unbekanntes Content-Tag: %s", tag)
            t = _flatten_inline(child).strip()
            if t:
                out_lines.append(t)
                out_lines.append("")
    return "\n".join(out_lines), num_p


def _render_paragraph(p: etree._Element) -> str:
    """<P> -> eine MD-Zeile. <BR> wird zu Leerzeichen, keine Satz-Umbrüche."""
    return _flatten_inline(p, br_as=" ").strip()


def _render_list(dl: etree._Element) -> str:
    """<DL>/<OL>/<UL> -> MD-Liste. Bei DL erscheint DT als Marker, DD als Inhalt."""
    lines: list[str] = []
    tag = etree.QName(dl).localname
    if tag == "DL":
        # Pairs DT (Marker) + DD (Inhalt)
        marker: str | None = None
        for child in dl:
            if not _is_element(child):
                continue
            ctag = etree.QName(child).localname
            if ctag == "DT":
                marker = _flatten_inline(child).strip()
            elif ctag == "DD":
                content_text = _flatten_inline(child, br_as=" ").strip()
                bullet = marker if marker else "-"
                lines.append(f"- **{bullet}** {content_text}")
                marker = None
    else:
        # Einfache <LI>-Liste
        for li in dl.findall("LI"):
            t = _flatten_inline(li, br_as=" ").strip()
            if t:
                lines.append(f"- {t}")
    return "\n".join(lines)


def _render_table_block(table: etree._Element) -> str:
    """Tabellen als HTML-Block behalten — GitHub und Astro rendern beides."""
    return etree.tostring(table, encoding="unicode", pretty_print=False)


# ---------- Inline-Flattening ----------

# Inline-Tags mit Wrap-Strings (open, close).
_INLINE_WRAPS: dict[str, tuple[str, str]] = {
    "B":   ("**", "**"),
    "I":   ("*", "*"),
    "U":   ("", ""),       # Markdown hat kein Underline; Klartext.
    "F":   ("*", "*"),     # F = fremdsprachlich/kursiv-ähnlich
    "SP":  ("**", "**"),   # SP = Sperrschrift, im MD als bold
    "SUP": ("^", "^"),
    "SUB": ("~", "~"),
}


def _flatten_inline(element: etree._Element, br_as: str = "  \n") -> str:
    """Liefert MD-Text für ein Element mit Inline-Markup.

    br_as: was aus <BR/> wird (default MD-Linebreak; in Absätzen Leerzeichen).
    """
    out: list[str] = []

    def visit(el: etree._Element) -> None:
        if el.text:
            out.append(_escape_md(el.text))
        for child in el:
            if not _is_element(child):
                if child.tail:
                    out.append(_escape_md(child.tail))
                continue
            tag = etree.QName(child).localname
            if tag == "BR":
                out.append(br_as)
                if child.tail:
                    out.append(_escape_md(child.tail))
                continue
            wrap = _INLINE_WRAPS.get(tag)
            if wrap:
                open_w, close_w = wrap
                inner = _flatten_inline(child, br_as=br_as)
                out.append(f"{open_w}{inner}{close_w}")
            elif tag in ("Citation", "FnR", "FnA"):
                # Fußnoten-Referenz / Zitat: Text behalten ohne Markup
                inner = _flatten_inline(child, br_as=br_as)
                out.append(inner)
            elif tag == "pre":
                out.append("`" + ("".join(child.itertext())) + "`")
            else:
                # Unbekannt: Klartext-Fallback (kein Crash)
                log.debug("Unbekanntes inline-Tag: %s", tag)
                out.append(_flatten_inline(child, br_as=br_as))
            if child.tail:
                out.append(_escape_md(child.tail))

    visit(element)
    return "".join(out)


_MD_ESCAPE_RE = re.compile(r"([\\`*_\[\]{}()#+\-!|<>])")


def _escape_md(text: str) -> str:
    """Minimal: nur HTML-Entities decoden, keinen aggressiven MD-Escape.

    Gesetzestexte enthalten viel Klartext; aggressives Escape würde lesbarkeit
    zerstören. Wir verlassen uns darauf, dass die XML-Inhalte schon escaped sind
    und MD-aktive Zeichen (z.B. * in Paragraph-Nummern) selten kollidieren.
    """
    return html.unescape(text)


# ---------- Whitespace-Normalisierung ----------

def _normalize_whitespace(text: str) -> str:
    # Tabs → Spaces
    text = text.replace("\t", "    ")
    # Trailing Whitespace pro Zeile (ohne MD-Linebreak-Endung "  ")
    lines = []
    for line in text.split("\n"):
        if line.endswith("  ") and line.strip():
            lines.append(line.rstrip(" ") + "  ")
        else:
            lines.append(line.rstrip())
    text = "\n".join(lines)
    # Mehr als eine Leerzeile zusammenfassen
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Genau ein Newline am Ende
    return text.rstrip("\n") + "\n"
