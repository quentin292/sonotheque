"""« Sons similaires » : trouver les sons qui ressemblent à un son donné.

Avec l'analyse IA, on compare les empreintes CLAP (ce que le modèle « entend ») :
c'est la méthode la plus fiable. Sans empreinte (analyse pas encore faite),
on compare les caractéristiques mesurées (brillance, énergie…) et les catégories.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from sonotheque.search.categories import with_parents
from sonotheque.search.scoring import SoundProfile, sound_categories

# Cosinus CLAP -> ressemblance affichée : deux sons sans rapport tournent autour de 0,3-0,4.
COS_FLOOR = 0.35


class SimilarityIndex:
    def __init__(self, ids: list[int], vectors: np.ndarray) -> None:
        self.ids = list(ids)
        self.pos = {sid: i for i, sid in enumerate(self.ids)}
        if len(vectors):
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            self.vectors = (vectors / np.maximum(norms, 1e-9)).astype(np.float32)
        else:
            self.vectors = np.zeros((0, 512), np.float32)

    @classmethod
    def from_conn(cls, conn) -> SimilarityIndex:
        from sonotheque.analysis.pipeline import load_embeddings

        return cls(*load_embeddings(conn))

    def has(self, sound_id: int) -> bool:
        return sound_id in self.pos

    def similar(self, sound_id: int, candidates: Iterable[int]) -> dict[int, float]:
        """Ressemblance (0 à 1) des candidats qui ont une empreinte. Vide si le son de référence n'en a pas."""
        if sound_id not in self.pos:
            return {}
        cand = [c for c in candidates if c in self.pos and c != sound_id]
        if not cand:
            return {}
        ref = self.vectors[self.pos[sound_id]]
        cos = self.vectors[[self.pos[c] for c in cand]] @ ref
        sims = np.clip((cos - COS_FLOOR) / (1 - COS_FLOOR), 0, 1)
        return dict(zip(cand, sims.tolist(), strict=True))


def profile_similarity(a: SoundProfile, b: SoundProfile) -> float:
    """Ressemblance d'après les caractéristiques estimées et les catégories (0 à 1)."""
    common = set(a.traits) & set(b.traits)
    trait_sim = None
    if common:
        diffs = [abs(a.traits[t][0] - b.traits[t][0]) / 9 for t in common]
        trait_sim = 1 - float(np.mean(diffs))
    ca, cb = with_parents(sound_categories(a)), with_parents(sound_categories(b))
    cat_sim = len(ca & cb) / len(ca | cb) if ca and cb else None
    parts = [(trait_sim, 0.6), (cat_sim, 0.4)]
    known = [(v, w) for v, w in parts if v is not None]
    if not known:
        return 0.0
    score = sum(v * w for v, w in known) / sum(w for _, w in known)
    if a.evolution and b.evolution and a.evolution != b.evolution:
        score *= 0.85
    return score


def find_similar(
    ref: SoundProfile, profiles: list[SoundProfile], index: SimilarityIndex | None = None
) -> tuple[dict[int, float], str]:
    """Renvoie ({id: ressemblance}, méthode) ; méthode = « ia » ou « caractéristiques »."""
    others = [p for p in profiles if p.id != ref.id]
    if index is not None and index.has(ref.id):
        sims = index.similar(ref.id, (p.id for p in others))
        # Sons pas encore analysés par l'IA : estimés avec les caractéristiques, un peu pénalisés.
        for p in others:
            if p.id not in sims:
                sims[p.id] = 0.8 * profile_similarity(ref, p)
        return sims, "ia"
    return {p.id: profile_similarity(ref, p) for p in others}, "caractéristiques"
