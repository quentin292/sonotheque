"""Exécute une recherche sur la base : charge les profils et les classe."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable

from sonotheque.search.criteria import SearchCriteria
from sonotheque.search.scoring import ScoreResult, SoundProfile, rank


def load_profiles(
    conn: sqlite3.Connection, only_ids: Iterable[int] | None = None, removed: bool = False
) -> list[SoundProfile]:
    """Charge les profils (éventuellement limités à une liste : favoris, collection).

    Les sons retirés sont exclus, sauf avec `removed=True` (liste « Sons retirés »).
    """
    where, params = "WHERE removed_at IS NOT NULL" if removed else "WHERE removed_at IS NULL", []
    if only_ids is not None:
        ids = list(only_ids)
        if not ids:
            return []
        where += f" AND id IN ({','.join('?' * len(ids))})"
        params = ids

    # Plus de traits ni d'étiquettes subjectives depuis la refonte : seules les infos techniques comptent.
    rates = dict(conn.execute("SELECT sound_id, sample_rate FROM sound_meta WHERE sample_rate IS NOT NULL"))

    cats: dict[int, dict[str, float]] = defaultdict(dict)
    user: dict[int, dict[str, float]] = defaultdict(dict)
    for sid, cat, conf, origin in conn.execute("SELECT sound_id, category, confidence, origin FROM sound_categories"):
        (user if origin == "utilisateur" else cats)[sid][cat] = conf
    cats.update(user)  # ton choix l'emporte sur le nom du fichier et sur l'IA

    profiles = []
    for r in conn.execute(f"SELECT * FROM sounds {where}", params):
        sid = r["id"]
        profiles.append(
            SoundProfile(
                id=sid,
                name=r["name"],
                sound_type=r["sound_type"],
                categories=cats.get(sid, {}),
                duration_s=r["duration_s"],
                bpm=r["bpm"],
                musical_key=r["musical_key"],
                audio_format=r["audio_format"],
                sample_rate=rates.get(sid),
                keywords=" ".join([r["source"] or "", r["sound_type"] or "", *cats.get(sid, {})]),
            )
        )
    return profiles


def search(
    conn: sqlite3.Connection,
    criteria: SearchCriteria,
    within: Iterable[int] | None = None,
    limit: int | None = 500,
) -> list[ScoreResult]:
    """Recherche dans toute la bibliothèque, ou seulement dans `within` (favoris, collection)."""
    return rank(load_profiles(conn, within), criteria, limit)
