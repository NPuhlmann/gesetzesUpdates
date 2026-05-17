"""Hauptlogik: (slug, alter Text, neuer Text, Quelle) -> Erklarung -> Markdown.

CLI:
    uv run python -m tools.llm.explain --slug bgb --norm "§ 1" \\
        --gesetz-titel "Bürgerliches Gesetzbuch" \\
        --old-file old.txt --new-file new.txt \\
        --change-source "BGBl 2026 I Nr. 42"

    uv run python -m tools.llm.explain --demo
"""

from __future__ import annotations

import argparse
import difflib
import logging
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anthropic

from tools.llm import escalate
from tools.llm.renderer import render
from tools.llm.schema import Erklarung

log = logging.getLogger("gesetzesUpdates.llm")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SYSTEM_PROMPT_PATH = REPO_ROOT / "tools" / "llm" / "prompts" / "v1-system.md"
CHANGES_ROOT = REPO_ROOT / "changes"

MAX_TOKENS = 4000


@dataclass
class ExplainResult:
    erklarung: Erklarung
    md_path: Path
    model_used: str
    usage: dict


def build_user_prompt(
    *,
    norm: str,
    gesetz_titel: str,
    change_source: str,
    old_text: str,
    new_text: str,
    diff_text: str,
) -> str:
    return (
        f"Norm: {norm}\n"
        f"Gesetz: {gesetz_titel}\n"
        f"Quelle der Änderung: {change_source}\n\n"
        f"Alter Wortlaut:\n{old_text.strip()}\n\n"
        f"Neuer Wortlaut:\n{new_text.strip()}\n\n"
        f"Diff (unified):\n{diff_text.strip()}\n\n"
        f"Erzeuge die JSON-Erklärung nach dem vorgegebenen Schema."
    )


def make_diff(old_text: str, new_text: str, *, norm: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"{norm} (alt)",
            tofile=f"{norm} (neu)",
            lineterm="",
        )
    )


def explain(
    *,
    slug: str,
    norm: str,
    gesetz_titel: str,
    old_text: str,
    new_text: str,
    change_source: str,
    aenderungs_datum: str | None = None,
    client: anthropic.Anthropic | None = None,
    out_root: Path | None = None,
) -> ExplainResult:
    """Erzeugt eine Erklärung und schreibt sie als Markdown in changes/<datum>/<slug>.md."""
    client = client or anthropic.Anthropic()
    aenderungs_datum = aenderungs_datum or datetime.now(UTC).date().isoformat()
    out_root = out_root or CHANGES_ROOT

    diff_text = make_diff(old_text, new_text, norm=norm)
    model = escalate.pick_model(slug=slug.split("-", 1)[0], diff_text=diff_text)

    system_prompt = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    user_prompt = build_user_prompt(
        norm=norm, gesetz_titel=gesetz_titel,
        change_source=change_source,
        old_text=old_text, new_text=new_text, diff_text=diff_text,
    )

    log.info("LLM-Call: model=%s, slug=%s, diff_chars=%d", model, slug, len(diff_text))

    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        cache_control={"type": "ephemeral"},  # cached: system + (alles davor)
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
        output_format=Erklarung,
    )
    erklarung: Erklarung = response.parsed_output

    md_path = render(
        erklarung=erklarung,
        slug=slug,
        norm=norm,
        gesetz_titel=gesetz_titel,
        aenderungs_datum=aenderungs_datum,
        quelle=change_source,
        modell=model,
        out_dir=out_root / aenderungs_datum,
    )
    usage = {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "cache_read_input_tokens": getattr(response.usage, "cache_read_input_tokens", 0),
        "cache_creation_input_tokens": getattr(response.usage, "cache_creation_input_tokens", 0),
    }
    try:
        log_path: Path | str = md_path.relative_to(REPO_ROOT)
    except ValueError:
        log_path = md_path
    log.info("Fertig: %s | %s", log_path, usage)
    return ExplainResult(erklarung=erklarung, md_path=md_path, model_used=model, usage=usage)


# ---------- CLI ----------

DEMO_OLD = """§ 1 Beginn der Rechtsfähigkeit

Die Rechtsfähigkeit des Menschen beginnt mit der Vollendung der Geburt."""

DEMO_NEW = """§ 1 Beginn und Ende der Rechtsfähigkeit

(1) Die Rechtsfähigkeit des Menschen beginnt mit der Vollendung der Geburt.

(2) Die Rechtsfähigkeit endet mit dem Tod des Menschen."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Erzeugt eine Bürger-Erklärung zu einer Norm-Änderung.")
    parser.add_argument("--slug", help="Eindeutiger Slug der Änderung, z.B. 'bgb-1'")
    parser.add_argument("--norm", help="Norm-Bezeichner, z.B. '§ 1 BGB'")
    parser.add_argument("--gesetz-titel", help="Voller Gesetzes-Titel")
    parser.add_argument("--old-file", type=Path, help="Datei mit altem Wortlaut")
    parser.add_argument("--new-file", type=Path, help="Datei mit neuem Wortlaut")
    parser.add_argument("--change-source", default="", help="Fundstelle der Änderung (z.B. BGBl-Ausgabe)")
    parser.add_argument("--aenderungs-datum", help="ISO-Datum YYYY-MM-DD (default: heute)")
    parser.add_argument("--demo", action="store_true", help="Synthetisches BGB-§1-Beispiel ausführen")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.demo:
        slug = "bgb-1"
        norm = "§ 1 BGB"
        gesetz_titel = "Bürgerliches Gesetzbuch"
        old_text = DEMO_OLD
        new_text = DEMO_NEW
        change_source = "Synthetisches Demo-Beispiel — keine echte Gesetzesänderung"
    else:
        missing = [
            n for n, v in
            (("slug", args.slug), ("norm", args.norm), ("gesetz-titel", args.gesetz_titel),
             ("old-file", args.old_file), ("new-file", args.new_file))
            if not v
        ]
        if missing:
            parser.error(f"Fehlende Argumente: {', '.join(missing)} (oder --demo verwenden)")
        slug = args.slug
        norm = args.norm
        gesetz_titel = args.gesetz_titel
        old_text = args.old_file.read_text(encoding="utf-8")
        new_text = args.new_file.read_text(encoding="utf-8")
        change_source = args.change_source

    result = explain(
        slug=slug, norm=norm, gesetz_titel=gesetz_titel,
        old_text=old_text, new_text=new_text,
        change_source=change_source,
        aenderungs_datum=args.aenderungs_datum,
    )
    print(f"\n✓ {result.md_path}")
    print(f"  Modell: {result.model_used}")
    print(f"  Tokens: input={result.usage['input_tokens']} output={result.usage['output_tokens']} "
          f"cache_read={result.usage['cache_read_input_tokens']} cache_creation={result.usage['cache_creation_input_tokens']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
