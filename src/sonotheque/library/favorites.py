"""Favoris et collections personnalisées.

Un son peut être en favori et appartenir à plusieurs collections.
Tout est enregistré immédiatement dans la base : rien n'est perdu à la
fermeture du logiciel.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass


class CollectionError(ValueError):
    """Nom vide ou déjà utilisé, collection introuvable…"""


@dataclass(frozen=True)
class Collection:
    id: int
    name: str
    count: int


class Favorites:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def add(self, sound_id: int) -> None:
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO favorites(sound_id) VALUES (?)", (sound_id,))

    def remove(self, sound_ids: int | Iterable[int]) -> int:
        """Retire un ou plusieurs sons des favoris. Renvoie le nombre retiré."""
        ids = [sound_ids] if isinstance(sound_ids, int) else list(sound_ids)
        with self.conn:
            cur = self.conn.executemany("DELETE FROM favorites WHERE sound_id = ?", [(i,) for i in ids])
        return cur.rowcount

    def toggle(self, sound_id: int) -> bool:
        """Ajoute ou retire. Renvoie True si le son est maintenant en favori."""
        if self.contains(sound_id):
            self.remove(sound_id)
            return False
        self.add(sound_id)
        return True

    def contains(self, sound_id: int) -> bool:
        return self.conn.execute("SELECT 1 FROM favorites WHERE sound_id = ?", (sound_id,)).fetchone() is not None

    def ids(self) -> list[int]:
        """Favoris, du plus récent au plus ancien."""
        rows = self.conn.execute("SELECT sound_id FROM favorites ORDER BY added_at DESC, rowid DESC")
        return [r[0] for r in rows]

    def marked(self, sound_ids: Iterable[int]) -> set[int]:
        """Parmi ces sons, lesquels sont en favori (pour l'affichage de l'étoile)."""
        ids = list(sound_ids)
        if not ids:
            return set()
        marks = ",".join("?" * len(ids))
        rows = self.conn.execute(f"SELECT sound_id FROM favorites WHERE sound_id IN ({marks})", ids)
        return {r[0] for r in rows}

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0]


class Collections:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def _clean(name: str) -> str:
        name = " ".join(name.split())
        if not name:
            raise CollectionError("Le nom de la collection est vide.")
        return name

    def create(self, name: str) -> int:
        name = self._clean(name)
        try:
            with self.conn:
                cur = self.conn.execute("INSERT INTO collections(name) VALUES (?)", (name,))
        except sqlite3.IntegrityError as exc:
            raise CollectionError(f"Une collection « {name} » existe déjà.") from exc
        return cur.lastrowid

    def rename(self, collection_id: int, name: str) -> None:
        name = self._clean(name)
        try:
            with self.conn:
                cur = self.conn.execute("UPDATE collections SET name = ? WHERE id = ?", (name, collection_id))
        except sqlite3.IntegrityError as exc:
            raise CollectionError(f"Une collection « {name} » existe déjà.") from exc
        if cur.rowcount == 0:
            raise CollectionError("Collection introuvable.")

    def delete(self, collection_id: int) -> None:
        """Supprime la collection (les sons eux-mêmes ne sont pas touchés)."""
        with self.conn:
            self.conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))

    def list(self) -> list[Collection]:
        rows = self.conn.execute(
            """SELECT c.id, c.name, COUNT(i.sound_id) AS n
               FROM collections c LEFT JOIN collection_items i ON i.collection_id = c.id
               GROUP BY c.id ORDER BY c.name COLLATE NOCASE"""
        )
        return [Collection(r["id"], r["name"], r["n"]) for r in rows]

    def add(self, collection_id: int, sound_ids: int | Iterable[int]) -> None:
        ids = [sound_ids] if isinstance(sound_ids, int) else list(sound_ids)
        with self.conn:
            self.conn.executemany(
                "INSERT OR IGNORE INTO collection_items(collection_id, sound_id) VALUES (?, ?)",
                [(collection_id, i) for i in ids],
            )

    def remove(self, collection_id: int, sound_ids: int | Iterable[int]) -> None:
        ids = [sound_ids] if isinstance(sound_ids, int) else list(sound_ids)
        with self.conn:
            self.conn.executemany(
                "DELETE FROM collection_items WHERE collection_id = ? AND sound_id = ?",
                [(collection_id, i) for i in ids],
            )

    def items(self, collection_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT sound_id FROM collection_items WHERE collection_id = ? ORDER BY added_at DESC, rowid DESC",
            (collection_id,),
        )
        return [r[0] for r in rows]

    def of_sound(self, sound_id: int) -> list[Collection]:
        """Collections contenant ce son."""
        ids = {r[0] for r in self.conn.execute("SELECT collection_id FROM collection_items WHERE sound_id = ?", (sound_id,))}
        return [c for c in self.list() if c.id in ids]
