"""Classement automatique à partir des empreintes CLAP.

- Catégories : un son reçoit toutes les catégories qui lui correspondent
  nettement (plusieurs possibles), avec un niveau de confiance.
- Ambiances et caractéristiques : comparaison avec des descriptions
  opposées (« son agressif » / « son doux »), puis classement relatif dans
  ta bibliothèque : le son le plus agressif de ta bibliothèque se
  rapproche de 10, le plus doux de 1. Plus la bibliothèque est grande, plus
  ce classement est fin.

Les informations réelles (nom de fichier, dossier, banque) restent
prioritaires : l'IA complète, elle ne remplace pas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from sonotheque.analysis.labels import CATEGORY_PROMPTS, MOOD_PROMPTS, NEUTRAL_PROMPTS, TRAIT_PROMPTS

MIN_SIMILARITY = 0.22  # en dessous, le modèle ne reconnaît rien de net : aucune catégorie IA
SHARPNESS = 30.0  # confiance = exp(-30 × écart avec la meilleure catégorie)
CATEGORY_THRESHOLD = 0.30  # soit un écart de similarité de 0,04 au plus
MAX_CATEGORIES = 3
MOOD_SCALE = 0.12  # écart de similarité pour une ambiance franche
MIN_LIBRARY_FOR_RANKING = 30
TRAIT_CONFIDENCE = 0.55


@dataclass
class ClapLabels:
    categories: dict[str, float] = field(default_factory=dict)  # catégorie -> confiance (0-1)
    moods: dict[str, float] = field(default_factory=dict)  # ambiance -> poids (0-1)
    traits: dict[str, tuple[float, float]] = field(default_factory=dict)  # trait -> (1-10, confiance)


@lru_cache(maxsize=1)
def _prompt_vectors() -> dict[str, np.ndarray]:
    data = np.load(Path(__file__).with_name("prompts.npz"))
    return {str(p): v for p, v in zip(data["prompts"], data["vectors"])}


def _mean(prompts: tuple[str, ...]) -> np.ndarray:
    vecs = _prompt_vectors()
    v = np.mean([vecs[p] for p in prompts], axis=0)
    return v / np.linalg.norm(v)


@lru_cache(maxsize=1)
def _matrices():
    cat_names = list(CATEGORY_PROMPTS)
    cats = np.stack([_mean(CATEGORY_PROMPTS[c]) for c in cat_names])
    mood_names = list(MOOD_PROMPTS)
    moods = np.stack([_mean(MOOD_PROMPTS[m]) for m in mood_names])
    neutral = _mean(NEUTRAL_PROMPTS)
    trait_names = list(TRAIT_PROMPTS)
    trait_axes = np.stack([_mean(pos) - _mean(neg) for pos, neg in TRAIT_PROMPTS.values()])
    return cat_names, cats, mood_names, moods, neutral, trait_names, trait_axes


def classify_many(embeddings: np.ndarray) -> list[ClapLabels]:
    """Classe un lot d'empreintes (n, 512). Les caractéristiques sont relatives au lot entier."""
    cat_names, cats, mood_names, moods, neutral, trait_names, trait_axes = _matrices()
    E = np.asarray(embeddings, dtype=np.float32)
    if E.ndim == 1:
        E = E[None, :]
    n = len(E)
    out = [ClapLabels() for _ in range(n)]
    if n == 0:
        return out

    # Catégories (plusieurs possibles)
    sims = E @ cats.T
    for i in range(n):
        out[i].categories = select_categories(sims[i], cat_names)

    # Ambiances
    mood_gap = E @ moods.T - (E @ neutral)[:, None]
    weights = np.clip(mood_gap / MOOD_SCALE, 0, 1)
    for i in range(n):
        out[i].moods = {mood_names[j]: round(float(w), 3) for j, w in enumerate(weights[i]) if w >= 0.25}

    # Caractéristiques : position absolue + rang dans la bibliothèque
    raw = E @ trait_axes.T  # (n, traits)
    absolute = 1 + 9 / (1 + np.exp(-12 * raw))
    if n >= MIN_LIBRARY_FOR_RANKING:
        ranks = raw.argsort(axis=0).argsort(axis=0) / (n - 1)
        values = 0.5 * absolute + 0.5 * (1 + 9 * ranks)
        conf = TRAIT_CONFIDENCE + 0.1
    else:
        values, conf = absolute, TRAIT_CONFIDENCE
    for i in range(n):
        out[i].traits = {t: (round(float(values[i, k]), 2), conf) for k, t in enumerate(trait_names)}
    return out


def select_categories(sims: np.ndarray, names: list[str]) -> dict[str, float]:
    """Toutes les catégories presque aussi proches que la meilleure (3 au plus).

    La confiance vaut 1 pour la meilleure et diminue avec l'écart. Une
    catégorie principale n'est pas répétée quand une de ses sous-catégories est retenue.
    """
    from sonotheque.search.categories import PARENT

    top = float(sims.max())
    if top < MIN_SIMILARITY:
        return {}
    chosen: dict[str, float] = {}
    for j in np.argsort(-sims):
        conf = float(np.exp(SHARPNESS * (sims[j] - top)))
        if conf < CATEGORY_THRESHOLD or len(chosen) >= MAX_CATEGORIES:
            break
        name = names[j]
        if any(PARENT.get(c) == name for c in chosen):
            continue  # « Percussions » est déjà implicite si « Kicks » est retenu
        chosen[name] = round(conf, 3)
    return chosen


def merge_traits(
    dsp: dict[str, tuple[float, float]], clap: dict[str, tuple[float, float]]
) -> dict[str, tuple[float, float]]:
    """Fusionne mesure objective et estimation IA, pondérées par leur confiance."""
    merged = dict(dsp)
    for trait, (v, c) in clap.items():
        if trait in merged:
            v0, c0 = merged[trait]
            merged[trait] = ((v0 * c0 + v * c) / (c0 + c), min(0.9, max(c0, c) + 0.1))
        else:
            merged[trait] = (v, c)
    return merged
