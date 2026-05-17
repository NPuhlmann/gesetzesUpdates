from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import xml_to_md

FIXTURES = Path(__file__).parent / "fixtures"


def _convert(tmp_path: Path, fixture: str, slug: str = "test"):
    return xml_to_md.convert(
        xml_path=FIXTURES / fixture,
        slug=slug,
        gesetze_root=tmp_path / "gesetze",
        quelle_url=f"https://example.test/{slug}/",
        xml_quelle=f"https://example.test/{slug}/xml.zip",
    )


def test_minimal_converts(tmp_path: Path):
    result = _convert(tmp_path, "minimal.xml", slug="testg")
    md = result.md_path.read_text(encoding="utf-8")
    meta = json.loads(result.meta_path.read_text(encoding="utf-8"))

    assert md.startswith("# Testgesetz zur Überprüfung des Konverters")
    assert "### § 1 Erster Paragraph" in md
    assert "(1) Dies ist der Inhalt des ersten Paragraphen." in md
    assert "(2) Dies ist ein zweiter Absatz." in md
    assert md.endswith("\n")
    # Genau ein abschließender Newline
    assert not md.endswith("\n\n")

    assert meta["slug"] == "testg"
    assert meta["jurabk"] == "TEST"
    assert meta["langtitel"] == "Testgesetz zur Überprüfung des Konverters"
    assert meta["ausfertigung_datum"] == "2026-01-01"
    assert meta["fundstelle"] == "BGBl I 2026, 1"
    assert meta["konverter_version"] == xml_to_md.CONVERTER_VERSION


def test_no_yaml_frontmatter(tmp_path: Path):
    """Plan-Konvention: kein Frontmatter im MD."""
    result = _convert(tmp_path, "minimal.xml")
    md = result.md_path.read_text(encoding="utf-8")
    assert not md.startswith("---")


def test_one_paragraph_per_line(tmp_path: Path):
    """Plan-Konvention: jeder <P> bekommt eine Zeile, Sätze nicht umbrechen."""
    result = _convert(tmp_path, "minimal.xml")
    md = result.md_path.read_text(encoding="utf-8")
    # Die Absatztexte stehen jeweils auf einer einzigen Zeile.
    assert "\n(1) Dies ist der Inhalt des ersten Paragraphen.\n" in md
    assert "\n(2) Dies ist ein zweiter Absatz.\n" in md


def test_paragraph_count(tmp_path: Path):
    result = _convert(tmp_path, "minimal.xml")
    assert result.num_paragraphs == 2  # Zwei <P> insgesamt
    assert result.num_norms == 2


def test_gliederung_hierarchy(tmp_path: Path):
    result = _convert(tmp_path, "gliederung.xml")
    md = result.md_path.read_text(encoding="utf-8")
    assert "# Gliederungstest" in md
    assert "## Buch 1 — Allgemeiner Teil" in md
    assert "### Abschnitt 1 — Personen" in md
    assert "### § 1 Rechtsfähigkeit" in md


def test_inline_markup(tmp_path: Path):
    result = _convert(tmp_path, "inline.xml")
    md = result.md_path.read_text(encoding="utf-8")
    assert "**fett**" in md
    assert "*kursiv*" in md
    # <BR> wird innerhalb eines P zu Leerzeichen (Konvention "ein Absatz pro Zeile")
    assert "einem Zeilenumbruch" in md


def test_idempotent(tmp_path: Path):
    """Zweimal konvertieren muss das gleiche Resultat liefern."""
    r1 = _convert(tmp_path, "minimal.xml")
    first = r1.md_path.read_text(encoding="utf-8")
    r2 = _convert(tmp_path, "minimal.xml")
    second = r2.md_path.read_text(encoding="utf-8")
    assert first == second


def test_meta_atomic_fields_present(tmp_path: Path):
    result = _convert(tmp_path, "minimal.xml", slug="testg")
    meta = json.loads(result.meta_path.read_text(encoding="utf-8"))
    expected_keys = {
        "slug", "jurabk", "amtabk", "langtitel", "kurztitel",
        "ausfertigung_datum", "fundstelle", "standangabe",
        "quelle_url", "xml_quelle", "konvertiert_am", "konverter_version",
    }
    assert expected_keys.issubset(meta.keys())


def test_heading_with_newline_in_titel(tmp_path: Path):
    """Newlines in <titel> dürfen Heading-Zeile nicht aufbrechen."""
    xml = tmp_path / "nl.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<dokumente>"
        "<norm><metadaten><jurabk>NL</jurabk><langue>NL-Test</langue></metadaten>"
        "<textdaten><text format='XML'><Content/></text></textdaten></norm>"
        "<norm><metadaten><enbez>§ 2384</enbez>"
        "<titel>Anzeigepflicht gegenüber Nachlassgläubigern,\nEinsichtsrecht</titel>"
        "</metadaten><textdaten><text format='XML'>"
        "<Content><P>Text.</P></Content></text></textdaten></norm>"
        "</dokumente>",
        encoding="utf-8",
    )
    result = xml_to_md.convert(
        xml_path=xml, slug="nl",
        gesetze_root=tmp_path / "g",
        quelle_url="x", xml_quelle="x",
    )
    md = result.md_path.read_text(encoding="utf-8")
    # Heading muss einzeilig sein
    assert "### § 2384 Anzeigepflicht gegenüber Nachlassgläubigern, Einsichtsrecht" in md
    assert "Nachlassgläubigern,\nEinsichtsrecht" not in md


def test_xml_with_comments_and_pi(tmp_path: Path):
    """XML-Kommentare und Processing-Instructions dürfen den Walker nicht crashen."""
    xml = tmp_path / "comments.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<?some-pi data?>'
        "<dokumente>"
        "<!-- Top-level Kommentar -->"
        "<norm><metadaten><jurabk>C</jurabk><langue>C-Test</langue></metadaten>"
        "<textdaten><text format='XML'><Content/></text></textdaten></norm>"
        "<norm><metadaten><enbez>§ 1</enbez></metadaten><textdaten>"
        "<text format='XML'><Content>"
        "<!-- Kommentar im Content -->"
        "<P>Vor <!-- inline kommentar --> nach.</P>"
        "<P>Zweiter Absatz.</P>"
        "</Content></text></textdaten></norm>"
        "</dokumente>",
        encoding="utf-8",
    )
    result = xml_to_md.convert(
        xml_path=xml, slug="c",
        gesetze_root=tmp_path / "g",
        quelle_url="x", xml_quelle="x",
    )
    md = result.md_path.read_text(encoding="utf-8")
    assert "### § 1" in md
    assert "Vor  nach." in md or "Vor nach." in md
    assert "Zweiter Absatz." in md


def test_raises_on_empty_xml(tmp_path: Path):
    empty = tmp_path / "empty.xml"
    empty.write_text("<?xml version='1.0'?><dokumente></dokumente>", encoding="utf-8")
    with pytest.raises(ValueError, match="keine <norm>"):
        xml_to_md.convert(
            xml_path=empty,
            slug="x",
            gesetze_root=tmp_path / "gesetze",
            quelle_url="https://example.test/x/",
            xml_quelle="https://example.test/x/xml.zip",
        )
