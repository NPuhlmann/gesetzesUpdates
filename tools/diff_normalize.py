"""Reduziert Diff-Lärm vor `git diff`.

Anwendung: nach Konvertierung (xml_to_md), vor dem Schreiben auf Disk.
Sorgt dafür, dass kosmetische Quellenänderungen (Whitespace, Unicode-Varianten,
NBSP-Stil) keine inhaltlichen Diffs simulieren und keine LLM-Aufrufe auslösen.

Idempotent: f(f(x)) == f(x).
"""

from __future__ import annotations

import re
import unicodedata

# Regex-Konstanten — kompiliert einmalig.
_TRAILING_WS = re.compile(r"[ \t]+\n")
_MULTI_BLANK = re.compile(r"\n{3,}")
# NBSP (U+00A0), narrow NBSP (U+202F), figure space (U+2007).
_NBSP_VARIANTS = re.compile("[   ]")


def normalize(text: str) -> str:
    """Liefert eine kanonische Form für stabile Diffs.

    1. Unicode NFC — vereinheitlicht zusammengesetzte vs. dekomponierte Zeichen.
    2. NBSP-Varianten → normales Space.
    3. CRLF/CR → LF.
    4. Trailing-Whitespace pro Zeile entfernen.
    5. Mehr als zwei Leerzeilen → genau zwei.
    6. Genau ein abschließender Newline.
    """
    text = unicodedata.normalize("NFC", text)
    text = _NBSP_VARIANTS.sub(" ", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _TRAILING_WS.sub("\n", text)
    text = _MULTI_BLANK.sub("\n\n", text)
    text = text.rstrip("\n") + "\n"
    return text


def is_meaningful_change(old: str, new: str) -> bool:
    """True wenn sich `old` und `new` *nach Normalisierung* unterscheiden.

    Wird vor LLM-Aufrufen genutzt: identische normalisierte Texte bedeuten,
    dass das Roh-Diff nur kosmetisch ist — kein Token-Budget verschwenden.
    """
    return normalize(old) != normalize(new)
