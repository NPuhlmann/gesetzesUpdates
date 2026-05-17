"""Pydantic-Schema für strukturierte LLM-Outputs.

Wird sowohl als output_format an client.messages.parse() übergeben (das die
JSON-Validation erzwingt) als auch zur Markdown-Renderung verwendet.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Schweregrad = Literal["niedrig", "mittel", "hoch"]


class Erklarung(BaseModel):
    """Strukturierte Erklärung einer Norm-Änderung für Bürger."""

    model_config = ConfigDict(extra="forbid")

    kernaussage: str = Field(
        description="Eine prägnante Zusammenfassung der Änderung in max. zwei Sätzen, ohne Juristendeutsch.",
    )
    was_aendert_sich: str = Field(
        description="Ausführlichere, aber knappe Beschreibung der Änderung (max. drei Sätze). Vorher-Nachher klar machen.",
    )
    wer_ist_betroffen: list[str] = Field(
        description="Liste betroffener Zielgruppen, z. B. 'Verbraucher', 'Online-Händler'. Kurz und konkret.",
    )
    praktisches_beispiel: str = Field(
        description="Ein konkretes Alltagsbeispiel, das die Auswirkung der Änderung verdeutlicht.",
    )
    in_kraft_ab: str = Field(
        description="Datum des Inkrafttretens im ISO-Format YYYY-MM-DD, oder 'unbekannt' wenn nicht eindeutig ableitbar.",
    )
    verwandte_normen: list[str] = Field(
        description="Andere Normen, die thematisch verbunden sind, z. B. ['§ 312j BGB', '§ 5a UWG']. Leer, wenn keine.",
    )
    unsicherheiten: list[str] = Field(
        description="Auslegungsspielräume oder unklare Punkte im neuen Text. Ehrlich benennen.",
    )
    schweregrad: Schweregrad = Field(
        description="Geschätzte Tragweite für Bürger: 'niedrig' (Detailänderung), 'mittel' (spürbar im Alltag), 'hoch' (grundlegend).",
    )
