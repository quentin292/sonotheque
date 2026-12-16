"""Critères de recherche construits avec les boutons, curseurs et filtres.

Un `SearchCriteria` décrit entièrement une recherche. Il se convertit en
JSON pour être enregistré sous un nom, puis rechargé tel quel : tous les
boutons et curseurs reprennent leurs valeurs.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

# Curseurs subjectifs (1 à 10). Absents du dictionnaire = neutres.
TRAITS: tuple[str, ...] = (
    "Créativité", "Agressivité", "Énergie", "Profondeur", "Luminosité", "Originalité",
    "Complexité", "Caractère électronique", "Caractère organique", "Puissance",
    "Chaleur", "Spatialisation", "Texture", "Tension",
)

MOODS: tuple[str, ...] = (
    "Sombre", "Lumineux", "Aérien", "Agressif", "Puissant", "Mélodique", "Atmosphérique",
    "Industriel", "Futuriste", "Organique", "Expérimental", "Vintage", "Minimaliste",
    "Spatial", "Percutant", "Mystérieux",
)

GENRES: tuple[str, ...] = (
    "Techno", "Hard Techno", "Industrial Techno", "Melodic Techno", "House", "Deep House",
    "Progressive House", "Trance", "Psytrance", "EDM", "Ambient", "Electro", "Drum & Bass",
    "Dubstep", "Cinematic", "Classical", "Experimental",
)

SOUND_TYPES: tuple[str, ...] = (
    "Basses", "Leads", "Pads", "Plucks", "Keys", "Arpeggios", "Textures", "Percussions",
    "Instruments orchestraux", "FX", "Transitions", "Risers", "Impacts", "Sweeps",
    "Glitches", "Downlifters", "Ambiances",
)

# « FX » sélectionne toute la famille des effets.
FX_TYPES: frozenset[str] = frozenset(
    {"FX", "Transitions", "Risers", "Impacts", "Sweeps", "Glitches", "Downlifters", "Ambiances"}
)

USAGES: tuple[str, ...] = ("intro", "build-up", "break", "drop", "transition", "outro")
EVOLUTIONS: tuple[str, ...] = ("montée", "descente", "impact", "texture", "stable")


TECH_LABELS: dict[str, str] = {
    "duration_min": "Durée min.", "duration_max": "Durée max.", "bpm_min": "Tempo min.", "bpm_max": "Tempo max.",
    "musical_key": "Tonalité", "freq_band": "Fréquence", "synthesis": "Synthèse", "polyphony": "Mono / Poly",
    "audio_format": "Format", "has_effects": "Effets", "articulation": "Articulation", "evolution": "Fonction",
    "usage": "Usage",
}


def _fmt_tech(key: str, value: object) -> str:
    if key.startswith("duration"):
        return f"{value:g} s"
    if key.startswith("bpm"):
        return f"{value:g} BPM"
    if key == "has_effects":
        return "avec" if value else "sans"
    return str(value)


def clamp_slider(value: int | float) -> int:
    return int(min(10, max(1, round(value))))


@dataclass
class TechnicalFilters:
    """Filtres techniques. None = indifférent."""

    duration_min: float | None = None
    duration_max: float | None = None
    bpm_min: float | None = None
    bpm_max: float | None = None
    musical_key: str | None = None
    freq_band: str | None = None
    synthesis: str | None = None
    polyphony: str | None = None
    audio_format: str | None = None
    has_effects: bool | None = None
    articulation: str | None = None
    evolution: str | None = None   # surtout pour les FX
    usage: str | None = None       # surtout pour les FX

    def active(self) -> dict[str, object]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class SearchCriteria:
    text: str = ""
    sliders: dict[str, int] = field(default_factory=dict)
    moods: set[str] = field(default_factory=set)
    genres: set[str] = field(default_factory=set)
    types: set[str] = field(default_factory=set)
    technical: TechnicalFilters = field(default_factory=TechnicalFilters)

    # --- Modification ---------------------------------------------------
    def set_slider(self, trait: str, value: int | None) -> None:
        """Règle un curseur ; None le remet en neutre."""
        if trait not in TRAITS:
            raise KeyError(trait)
        if value is None:
            self.sliders.pop(trait, None)
        else:
            self.sliders[trait] = clamp_slider(value)

    @staticmethod
    def _toggle(selection: set[str], allowed: tuple[str, ...], value: str) -> bool:
        if value not in allowed:
            raise KeyError(value)
        if value in selection:
            selection.discard(value)
            return False
        selection.add(value)
        return True

    def toggle_mood(self, mood: str) -> bool:
        return self._toggle(self.moods, MOODS, mood)

    def toggle_genre(self, genre: str) -> bool:
        return self._toggle(self.genres, GENRES, genre)

    def toggle_type(self, sound_type: str) -> bool:
        return self._toggle(self.types, SOUND_TYPES, sound_type)

    def reset(self) -> None:
        self.text = ""
        self.sliders.clear()
        self.moods.clear()
        self.genres.clear()
        self.types.clear()
        self.technical = TechnicalFilters()

    # --- Lecture --------------------------------------------------------
    @property
    def is_fx(self) -> bool:
        """Vrai si la recherche porte sur des FX : l'interface affiche alors les critères propres aux FX."""
        return bool(self.types & FX_TYPES)

    def is_empty(self) -> bool:
        return not (self.text.strip() or self.sliders or self.moods or self.genres or self.types or self.technical.active())

    def active_labels(self) -> list[str]:
        """Critères actifs, tels qu'affichés dans la ligne « Critères actifs »."""
        labels: list[str] = []
        if self.text.strip():
            labels.append(f"« {self.text.strip()} »")
        labels += sorted(self.types) + sorted(self.moods) + sorted(self.genres)
        labels += [f"{t} {v}/10" for t, v in self.sliders.items()]
        labels += [f"{TECH_LABELS[k]} : {_fmt_tech(k, v)}" for k, v in self.technical.active().items()]
        return labels

    # --- Sérialisation --------------------------------------------------
    def to_json(self) -> str:
        data = {
            "version": 1,
            "text": self.text,
            "sliders": dict(sorted(self.sliders.items())),
            "moods": sorted(self.moods),
            "genres": sorted(self.genres),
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
            sliders={t: clamp_slider(v) for t, v in data.get("sliders", {}).items() if t in TRAITS},
            moods={m for m in data.get("moods", []) if m in MOODS},
            genres={g for g in data.get("genres", []) if g in GENRES},
            types={t for t in data.get("types", []) if t in SOUND_TYPES},
            technical=TechnicalFilters(**{k: v for k, v in data.get("technical", {}).items() if k in fields}),
        )
