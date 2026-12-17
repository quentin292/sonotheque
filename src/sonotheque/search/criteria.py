"""Critères de recherche construits avec les boutons, curseurs et filtres.

Un `SearchCriteria` décrit entièrement une recherche. Il se convertit en
JSON pour être enregistré sous un nom, puis rechargé tel quel : tous les
boutons et curseurs reprennent leurs valeurs.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from sonotheque.library.taxonomy import LEGACY
from sonotheque.search.categories import ALL_CATEGORIES, CATEGORY_TREE

# Catégories et sous-catégories (voir search/categories.py)
SOUND_TYPES: tuple[str, ...] = ALL_CATEGORIES
TOP_TYPES: tuple[str, ...] = tuple(CATEGORY_TREE)

# Uniquement des informations techniques objectives (les critères subjectifs ont été retirés à la refonte).
TECH_LABELS: dict[str, str] = {
    "duration_min": "Durée min.", "duration_max": "Durée max.", "bpm_min": "Tempo min.", "bpm_max": "Tempo max.",
    "musical_key": "Tonalité", "audio_format": "Format", "sample_rate": "Fréquence d'échantillonnage",
}


def _fmt_tech(key: str, value: object) -> str:
    if key.startswith("duration"):
        return f"{value:g} s"
    if key.startswith("bpm"):
        return f"{value:g} BPM"
    if key == "sample_rate":
        return f"{value} Hz"
    return str(value)


@dataclass
class TechnicalFilters:
    """Filtres techniques. None = indifférent."""

    duration_min: float | None = None
    duration_max: float | None = None
    bpm_min: float | None = None
    bpm_max: float | None = None
    musical_key: str | None = None
    audio_format: str | None = None
    sample_rate: int | None = None  # Hz

    def active(self) -> dict[str, object]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class SearchCriteria:
    text: str = ""
    types: set[str] = field(default_factory=set)
    technical: TechnicalFilters = field(default_factory=TechnicalFilters)

    # --- Modification ---------------------------------------------------
    @staticmethod
    def _toggle(selection: set[str], allowed: tuple[str, ...], value: str) -> bool:
        if value not in allowed:
            raise KeyError(value)
        if value in selection:
            selection.discard(value)
            return False
        selection.add(value)
        return True

    def toggle_type(self, sound_type: str) -> bool:
        return self._toggle(self.types, SOUND_TYPES, sound_type)

    def reset(self) -> None:
        self.text = ""
        self.types.clear()
        self.technical = TechnicalFilters()

    # --- Lecture --------------------------------------------------------
    def is_empty(self) -> bool:
        return not (self.text.strip() or self.types or self.technical.active())

    def active_labels(self) -> list[str]:
        """Critères actifs, tels qu'affichés dans la ligne « Critères actifs »."""
        labels: list[str] = []
        if self.text.strip():
            labels.append(f"« {self.text.strip()} »")
        labels += sorted(self.types)
        labels += [f"{TECH_LABELS[k]} : {_fmt_tech(k, v)}" for k, v in self.technical.active().items()]
        return labels

    # --- Sérialisation --------------------------------------------------
    def to_json(self) -> str:
        data = {
            "version": 2,
            "text": self.text,
            "types": sorted(self.types),
            "technical": self.technical.active(),
        }
        return json.dumps(data, ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> SearchCriteria:
        data = json.loads(raw)
        fields = TechnicalFilters.__dataclass_fields__
        return cls(
            text=data.get("text", ""),
            # Anciennes recherches : catégories renommées à la refonte, critères subjectifs ignorés.
            types={LEGACY.get(t, t) for t in data.get("types", [])} & set(SOUND_TYPES),
            technical=TechnicalFilters(**{k: v for k, v in data.get("technical", {}).items() if k in fields}),
        )
