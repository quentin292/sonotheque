"""Arborescence des catégories de sons.

Une famille (« Drums & Percussions ») regroupe des types précis
(« Kick », « Snare »…). Un son peut appartenir à plusieurs catégories ;
appartenir à une sous-catégorie implique d'appartenir à sa catégorie principale.
"""

from __future__ import annotations

from sonotheque.library.taxonomy import TAXONOMY, UNCERTAIN

# Familles (Drums & Percussions, Bass, Synthesizers, Instruments, FX, Vocals) et leurs types précis.
# « À vérifier » regroupe les sons dont le type n'est pas sûr.
CATEGORY_TREE: dict[str, tuple[str, ...]] = {**TAXONOMY, UNCERTAIN: ()}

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
