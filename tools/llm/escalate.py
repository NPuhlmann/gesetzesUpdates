"""Heuristik zur Modell-Eskalation: wann Sonnet 4.6 statt Haiku 4.5?"""

from __future__ import annotations

MODEL_HAIKU = "claude-haiku-4-5"
MODEL_SONNET = "claude-sonnet-4-6"

DIFF_THRESHOLD_CHARS = 2000

# „Top-30-Wichtig"-Liste aus docs/plan/phase-c.html — bei diesen Slugs immer Sonnet.
TOP_30_SLUGS: frozenset[str] = frozenset(
    {
        "bgb", "stgb", "gg", "ao_1977", "estg", "ustg", "gewstg", "kstg",
        "sgb_1", "sgb_2", "sgb_3", "sgb_4", "sgb_5", "sgb_6", "sgb_7",
        "sgb_8", "sgb_9", "sgb_10", "sgb_11", "sgb_12",
        "zpo", "stpo", "gmbhg", "aktg", "hgb", "betrvg", "uwg_2004", "gwb",
        "bdsg_2018", "bimschg", "whg", "baugb", "bnatschg",
        "tkg_2021", "tmg", "krwg", "chemg", "arbzg",
    }
)


def pick_model(*, slug: str, diff_text: str) -> str:
    """Entscheidet, ob Haiku (default) oder Sonnet eskaliert wird."""
    if slug in TOP_30_SLUGS:
        return MODEL_SONNET
    if len(diff_text) > DIFF_THRESHOLD_CHARS:
        return MODEL_SONNET
    return MODEL_HAIKU
