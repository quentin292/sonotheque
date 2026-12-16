"""Arborescence des catégories de sons.

Une catégorie principale (« Percussions ») regroupe des sous-catégories
(« Kicks », « Snares »…). Un son peut appartenir à plusieurs catégories ;
appartenir à une sous-catégorie implique d'appartenir à sa catégorie principale.
"""

from __future__ import annotations

CATEGORY_TREE: dict[str, tuple[str, ...]] = {
    "Basses": ("808", "Sub-basses", "Reese", "Acid", "Wobbles"),
    "Leads": ("Supersaws",),
    "Pads": (),
    "Plucks": (),
    "Keys": ("Pianos", "Pianos électriques", "Orgues"),
    "Arpeggios": (),
    "Synthés": ("Stabs", "Chords"),
    "Percussions": ("Kicks", "Snares", "Claps", "Hi-hats", "Cymbales", "Toms", "Rimshots", "Shakers", "Percussions diverses"),
    "Boucles": ("Boucles de batterie", "Boucles mélodiques"),
    "Voix": ("Chants", "Vocal chops"),
    "Guitares": (),
    "Instruments orchestraux": ("Cordes", "Cuivres", "Bois"),
    "Textures": ("Drones", "Bruits"),
    "Ambiances": (),
    "FX": ("Transitions", "Risers", "Downlifters", "Impacts", "Sweeps", "Glitches", "Whooshes", "Reverses", "Tape stops"),
}

PARENT: dict[str, str] = {child: parent for parent, children in CATEGORY_TREE.items() for child in children}
ALL_CATEGORIES: tuple[str, ...] = tuple(
    name for parent, children in CATEGORY_TREE.items() for name in (parent, *children)
)


def with_parents(categories: set[str]) -> set[str]:
    return categories | {PARENT[c] for c in categories if c in PARENT}


def expand(selected: set[str]) -> set[str]:
    """Une catégorie choisie inclut toutes ses sous-catégories."""
    out = set(selected)
    for c in selected:
        out |= set(CATEGORY_TREE.get(c, ()))
    return out


def narrow(selected: set[str]) -> set[str]:
    """Catégories réellement recherchées : « FX » + « Risers » = seulement les risers.

    Choisir une sous-catégorie précise sa catégorie principale ; une catégorie
    principale seule inclut toutes ses sous-catégories.
    """
    chosen = {c for c in selected if not (set(CATEGORY_TREE.get(c, ())) & selected)}
    return expand(chosen)
