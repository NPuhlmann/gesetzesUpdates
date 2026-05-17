"""Rendert eine Erklarung (validiertes Pydantic-Modell) als Markdown mit YAML-Frontmatter."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml

from tools.llm.schema import Erklarung

PROMPT_VERSION = "v1"
DISCLAIMER = (
    "*Automatisch generierte Erklärung. Keine Rechtsberatung. "
    "Maßgeblich ist immer der amtliche Text."
)


def render(
    *,
    erklarung: Erklarung,
    slug: str,
    norm: str,
    gesetz_titel: str,
    aenderungs_datum: str,
    quelle: str,
    modell: str,
    out_dir: Path,
) -> Path:
    """Schreibt eine Markdown-Datei und liefert deren Pfad zurück.

    Dateiname: <out_dir>/<slug>.md (out_dir = changes/<datum>/).
    """
    frontmatter = {
        "slug": slug,
        "norm": norm,
        "gesetz_titel": gesetz_titel,
        "aenderungs_datum": aenderungs_datum,
        "in_kraft_ab": erklarung.in_kraft_ab,
        "schweregrad": erklarung.schweregrad,
        "wer_ist_betroffen": erklarung.wer_ist_betroffen,
        "verwandte_normen": erklarung.verwandte_normen,
        "quelle": quelle,
        "modell": modell,
        "prompt_version": PROMPT_VERSION,
        "generiert_am": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    fm_yaml = yaml.safe_dump(
        frontmatter, allow_unicode=True, sort_keys=False, default_flow_style=False
    )

    sections = [
        "---",
        fm_yaml.rstrip(),
        "---",
        "",
        f"# {norm} — {erklarung.kernaussage}",
        "",
        "## Was ändert sich?",
        "",
        erklarung.was_aendert_sich.strip(),
        "",
        "## Beispiel",
        "",
        erklarung.praktisches_beispiel.strip(),
        "",
        "## Wer ist betroffen?",
        "",
    ]
    if erklarung.wer_ist_betroffen:
        sections.extend(f"- {p}" for p in erklarung.wer_ist_betroffen)
    else:
        sections.append("_Keine spezifische Zielgruppe identifiziert._")
    sections.extend(["", "## Verwandte Normen", ""])
    if erklarung.verwandte_normen:
        sections.extend(f"- {n}" for n in erklarung.verwandte_normen)
    else:
        sections.append("_Keine._")
    sections.extend(["", "## Offene Fragen", ""])
    if erklarung.unsicherheiten:
        sections.extend(f"- {u}" for u in erklarung.unsicherheiten)
    else:
        sections.append("_Keine besonderen offenen Fragen._")
    sections.extend(["", "---", "", DISCLAIMER, ""])

    md_text = "\n".join(sections)

    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / f"{slug}.md"
    md_path.write_text(md_text, encoding="utf-8")
    return md_path
