from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.llm import escalate
from tools.llm.renderer import render
from tools.llm.schema import Erklarung


# ---------- escalate ----------

def test_escalate_top30_slug_uses_sonnet():
    assert escalate.pick_model(slug="bgb", diff_text="kleine änderung") == escalate.MODEL_SONNET
    assert escalate.pick_model(slug="stgb", diff_text="") == escalate.MODEL_SONNET
    assert escalate.pick_model(slug="gg", diff_text="x") == escalate.MODEL_SONNET


def test_escalate_long_diff_uses_sonnet():
    diff = "x" * (escalate.DIFF_THRESHOLD_CHARS + 1)
    assert escalate.pick_model(slug="zwvwv", diff_text=diff) == escalate.MODEL_SONNET


def test_escalate_default_uses_haiku():
    assert escalate.pick_model(slug="zwvwv", diff_text="kurzer diff") == escalate.MODEL_HAIKU
    assert escalate.pick_model(slug="goz_1987", diff_text="kurz") == escalate.MODEL_HAIKU


# ---------- renderer ----------

@pytest.fixture()
def example_erklarung() -> Erklarung:
    return Erklarung(
        kernaussage="Künftig muss der Bestell-Button eindeutig 'kostenpflichtig bestellen' heißen.",
        was_aendert_sich="Bislang reichte ein Klick auf einen Bestell-Button. Künftig muss die Schaltfläche eindeutig erkennbar als kostenpflichtige Bestellung gestaltet sein.",
        wer_ist_betroffen=["Verbraucher", "Online-Händler"],
        praktisches_beispiel="Beim Streaming-Abo muss der Button künftig 'Abo kostenpflichtig abschließen' heißen — 'Anmelden' reicht nicht mehr.",
        in_kraft_ab="2026-08-01",
        verwandte_normen=["§ 312j BGB", "§ 5a UWG"],
        unsicherheiten=["Auslegung 'eindeutig erkennbar' bei Mobilgeräten noch offen."],
        schweregrad="mittel",
    )


def test_renderer_creates_file_with_frontmatter(tmp_path: Path, example_erklarung: Erklarung):
    md_path = render(
        erklarung=example_erklarung,
        slug="bgb-312",
        norm="§ 312 BGB",
        gesetz_titel="Bürgerliches Gesetzbuch",
        aenderungs_datum="2026-05-17",
        quelle="BGBl 2026 I Nr. 42",
        modell="claude-haiku-4-5",
        out_dir=tmp_path / "changes" / "2026-05-17",
    )
    assert md_path.exists()
    md = md_path.read_text(encoding="utf-8")
    # YAML-Frontmatter umrahmt mit ---
    assert md.startswith("---\n")
    assert md.count("\n---\n") >= 1
    # Pflicht-Frontmatter-Felder
    assert "slug: bgb-312" in md
    assert "schweregrad: mittel" in md
    assert "modell: claude-haiku-4-5" in md
    # Sections
    assert "## Was ändert sich?" in md
    assert "## Beispiel" in md
    assert "## Wer ist betroffen?" in md
    assert "## Offene Fragen" in md
    # Disclaimer am Ende
    assert "Keine Rechtsberatung" in md
    # Inhaltliche Felder
    assert "Online-Händler" in md
    assert "§ 312j BGB" in md


def test_renderer_handles_empty_lists(tmp_path: Path):
    erk = Erklarung(
        kernaussage="X.", was_aendert_sich="Y.", wer_ist_betroffen=[],
        praktisches_beispiel="Z.", in_kraft_ab="unbekannt",
        verwandte_normen=[], unsicherheiten=[], schweregrad="niedrig",
    )
    md_path = render(
        erklarung=erk, slug="x", norm="§ 1 X", gesetz_titel="X-Gesetz",
        aenderungs_datum="2026-05-17", quelle="x", modell="claude-haiku-4-5",
        out_dir=tmp_path,
    )
    md = md_path.read_text(encoding="utf-8")
    assert "_Keine besonderen offenen Fragen._" in md
    assert "_Keine._" in md
    assert "_Keine spezifische Zielgruppe identifiziert._" in md


# ---------- explain (mit gemocktem SDK) ----------

@dataclass
class _MockUsage:
    input_tokens: int = 500
    output_tokens: int = 200
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 500


@dataclass
class _MockResponse:
    parsed_output: Erklarung
    usage: _MockUsage


class _MockMessages:
    def __init__(self, erklarung: Erklarung):
        self._erklarung = erklarung
        self.last_call: dict[str, Any] = {}

    def parse(self, **kwargs):
        self.last_call = kwargs
        return _MockResponse(parsed_output=self._erklarung, usage=_MockUsage())


class _MockClient:
    def __init__(self, erklarung: Erklarung):
        self.messages = _MockMessages(erklarung)


def test_explain_end_to_end_with_mock(tmp_path: Path, example_erklarung: Erklarung):
    from tools.llm import explain as explain_mod

    mock_client = _MockClient(example_erklarung)
    result = explain_mod.explain(
        slug="bgb-312",
        norm="§ 312 BGB",
        gesetz_titel="Bürgerliches Gesetzbuch",
        old_text="Alter Text mit Klick auf Bestell-Button.",
        new_text="Neuer Text: Schaltfläche muss eindeutig 'kostenpflichtig bestellen' heißen.",
        change_source="BGBl 2026 I Nr. 42",
        aenderungs_datum="2026-05-17",
        client=mock_client,  # type: ignore[arg-type]
        out_root=tmp_path,
    )
    assert result.md_path.exists()
    assert result.md_path == tmp_path / "2026-05-17" / "bgb-312.md"
    # bgb ist in Top-30 -> Sonnet
    assert result.model_used == "claude-sonnet-4-6"

    call = mock_client.messages.last_call
    # Prompt-Caching auf System aktiv
    assert call["cache_control"] == {"type": "ephemeral"}
    # System-Prompt ist gesetzt (cacheable)
    assert "Du bist Redakteur" in call["system"]
    # Strukturiertes Output-Format
    assert call["output_format"] is Erklarung
    # Diff wurde in den User-Turn gepackt
    user_content = call["messages"][0]["content"]
    assert "Diff (unified):" in user_content
    assert "§ 312 BGB" in user_content
    assert call["messages"][0]["role"] == "user"


def test_explain_haiku_for_non_top30_short_diff(tmp_path: Path, example_erklarung: Erklarung):
    from tools.llm import explain as explain_mod

    mock_client = _MockClient(example_erklarung)
    result = explain_mod.explain(
        slug="zwvwv-1",  # zwvwv ist NICHT in Top-30
        norm="§ 1 ZwVwV",
        gesetz_titel="Zwischenverwaltungsverordnung",
        old_text="Kurzer alter Text.",
        new_text="Kurzer neuer Text.",
        change_source="BGBl",
        aenderungs_datum="2026-05-17",
        client=mock_client,  # type: ignore[arg-type]
        out_root=tmp_path,
    )
    assert result.model_used == "claude-haiku-4-5"


def test_explain_writes_correct_yaml(tmp_path: Path, example_erklarung: Erklarung):
    """YAML im Frontmatter muss gültig sein und alle Pflichtfelder enthalten."""
    import yaml as _yaml
    from tools.llm import explain as explain_mod

    mock_client = _MockClient(example_erklarung)
    result = explain_mod.explain(
        slug="bgb-312", norm="§ 312 BGB", gesetz_titel="Bürgerliches Gesetzbuch",
        old_text="alt", new_text="neu", change_source="BGBl",
        aenderungs_datum="2026-05-17",
        client=mock_client,  # type: ignore[arg-type]
        out_root=tmp_path,
    )
    text = result.md_path.read_text(encoding="utf-8")
    fm_text = text.split("---\n", 2)[1]
    fm = _yaml.safe_load(fm_text)
    assert fm["slug"] == "bgb-312"
    assert fm["schweregrad"] in ("niedrig", "mittel", "hoch")
    assert isinstance(fm["wer_ist_betroffen"], list)
    assert fm["prompt_version"] == "v1"
    assert "generiert_am" in fm
