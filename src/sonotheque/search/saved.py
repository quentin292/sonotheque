"""Recherches enregistrées sous un nom personnalisé."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from sonotheque.search.criteria import SearchCriteria


class SavedSearchError(ValueError):
    pass


@dataclass(frozen=True)
class SavedSearch:
    id: int
    name: str
    criteria: SearchCriteria
    updated_at: str


class SavedSearches:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def _clean(name: str) -> str:
        name = " ".join(name.split())
        if not name:
            raise SavedSearchError("Le nom de la recherche est vide.")
        return name

    def save(self, name: str, criteria: SearchCriteria) -> int:
        """Crée une recherche enregistrée."""
        name = self._clean(name)
        try:
            with self.conn:
                cur = self.conn.execute(
                    "INSERT INTO saved_searches(name, criteria) VALUES (?, ?)", (name, criteria.to_json())
                )
        except sqlite3.IntegrityError as exc:
            raise SavedSearchError(f"Une recherche « {name} » existe déjà.") from exc
        return cur.lastrowid

    def update(self, search_id: int, criteria: SearchCriteria) -> None:
        """Remplace les critères d'une recherche existante (modifier)."""
        with self.conn:
            cur = self.conn.execute(
                "UPDATE saved_searches SET criteria = ?, updated_at = datetime('now') WHERE id = ?",
                (criteria.to_json(), search_id),
            )
        if cur.rowcount == 0:
            raise SavedSearchError("Recherche introuvable.")

    def rename(self, search_id: int, name: str) -> None:
        name = self._clean(name)
        try:
            with self.conn:
                cur = self.conn.execute(
                    "UPDATE saved_searches SET name = ?, updated_at = datetime('now') WHERE id = ?", (name, search_id)
                )
        except sqlite3.IntegrityError as exc:
            raise SavedSearchError(f"Une recherche « {name} » existe déjà.") from exc
        if cur.rowcount == 0:
            raise SavedSearchError("Recherche introuvable.")

    def delete(self, search_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,))

    def get(self, search_id: int) -> SavedSearch:
        row = self.conn.execute("SELECT * FROM saved_searches WHERE id = ?", (search_id,)).fetchone()
        if row is None:
            raise SavedSearchError("Recherche introuvable.")
        return SavedSearch(row["id"], row["name"], SearchCriteria.from_json(row["criteria"]), row["updated_at"])

    def list(self) -> list[SavedSearch]:
        rows = self.conn.execute("SELECT * FROM saved_searches ORDER BY name COLLATE NOCASE")
        return [SavedSearch(r["id"], r["name"], SearchCriteria.from_json(r["criteria"]), r["updated_at"]) for r in rows]
