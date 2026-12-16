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


def user_categories(conn: sqlite3.Connection, sound_id: int) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT category FROM sound_categories WHERE sound_id = ? AND origin = 'utilisateur'", (sound_id,)
    )]


def set_user_categories(conn: sqlite3.Connection, sound_ids: int | Iterable[int], categories: Iterable[str]) -> None:
    """Catégories choisies à la main : elles remplacent celles du nom et de l'IA pour ces sons.

    Une liste vide rend la main au classement automatique (nom du fichier, puis IA).
    """
    from pathlib import Path

    from sonotheque.library.importer import guess_categories
    from sonotheque.search.categories import CATEGORY_TREE

    ids = _ids(sound_ids)
    cats = list(dict.fromkeys(categories))
    precise = [c for c in cats if c not in CATEGORY_TREE] or cats
    with conn:
        for sid in ids:
            conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin = 'utilisateur'", (sid,))
            if cats:
                conn.executemany(
                    "INSERT OR REPLACE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, 1.0, 'utilisateur')",
                    [(sid, c) for c in cats],
                )
                conn.execute("UPDATE sounds SET sound_type = ? WHERE id = ?", (precise[0], sid))
                continue
            # Retour à l'automatique : on refait la déduction d'après le nom du fichier.
            row = conn.execute("SELECT path FROM sounds WHERE id = ?", (sid,)).fetchone()
            auto = guess_categories(Path(row[0])) if row else []
            conn.executemany(
                "INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, 1.0, 'nom')",
                [(sid, c) for c in auto],
            )
            best = auto[0] if auto else conn.execute(
                "SELECT category FROM sound_categories WHERE sound_id = ? ORDER BY confidence DESC LIMIT 1", (sid,)
            ).fetchone()
            conn.execute("UPDATE sounds SET sound_type = ? WHERE id = ?", (best if isinstance(best, str) or best is None else best[0], sid))
