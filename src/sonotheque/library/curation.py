"""Retirer des sons de la bibliothèque (et les restaurer).

Un son retiré disparaît des résultats, des favoris et des collections
affichés, et n'est pas réimporté : il va dans « Sons retirés », d'où il
peut être restauré. Le fichier n'est pas touché, sauf si l'utilisateur
choisit de l'envoyer à la Corbeille (`forget_sounds` + Corbeille côté interface).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable


def _ids(sound_ids: int | Iterable[int]) -> list[int]:
    return [sound_ids] if isinstance(sound_ids, int) else list(sound_ids)


def remove_sounds(conn: sqlite3.Connection, sound_ids: int | Iterable[int]) -> int:
    ids = _ids(sound_ids)
    with conn:
        cur = conn.executemany(
            "UPDATE sounds SET removed_at = datetime('now') WHERE id = ? AND removed_at IS NULL", [(i,) for i in ids]
        )
    return cur.rowcount


def restore_sounds(conn: sqlite3.Connection, sound_ids: int | Iterable[int]) -> int:
    ids = _ids(sound_ids)
    with conn:
        cur = conn.executemany("UPDATE sounds SET removed_at = NULL WHERE id = ?", [(i,) for i in ids])
    return cur.rowcount


def removed_ids(conn: sqlite3.Connection) -> list[int]:
    return [r[0] for r in conn.execute("SELECT id FROM sounds WHERE removed_at IS NOT NULL ORDER BY removed_at DESC")]


def forget_sounds(conn: sqlite3.Connection, sound_ids: int | Iterable[int]) -> list[str]:
    """Efface complètement les sons de la base (après envoi du fichier à la Corbeille). Renvoie leurs chemins."""
    ids = _ids(sound_ids)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    paths = [r[0] for r in conn.execute(f"SELECT path FROM sounds WHERE id IN ({marks})", ids)]
    with conn:
        conn.execute(f"DELETE FROM sounds WHERE id IN ({marks})", ids)
    return paths
