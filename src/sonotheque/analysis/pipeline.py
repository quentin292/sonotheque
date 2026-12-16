"""Analyse IA de la bibliothèque, en arrière-plan.

1. Calcule l'empreinte CLAP des sons qui n'en ont pas encore (une seule fois par son).
2. Reclasse toute la bibliothèque à partir des empreintes : catégories,
   ambiances, caractéristiques (rapide : quelques millisecondes pour des milliers de sons).
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable

import numpy as np

from sonotheque.analysis.classify import classify_many, merge_traits
from sonotheque.analysis.clap import MODEL_ID
from sonotheque.search.categories import with_parents

log = logging.getLogger(__name__)


def missing_embeddings(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    rows = conn.execute(
        """SELECT s.id, s.path FROM sounds s
           LEFT JOIN sound_embeddings e ON e.sound_id = s.id AND e.model = ?
           WHERE e.sound_id IS NULL AND s.removed_at IS NULL ORDER BY s.id""",
        (MODEL_ID,),
    )
    return [(r[0], r[1]) for r in rows]


def compute_embeddings(
    conn: sqlite3.Connection,
    encoder,
    progress: Callable[[int, int, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> int:
    todo = missing_embeddings(conn)
    done = 0
    for i, (sid, path) in enumerate(todo, start=1):
        if should_stop and should_stop():
            break
        if progress:
            progress(i, len(todo), os.path.basename(path))
        try:
            vec = encoder.embed_file(path)
        except Exception as exc:  # noqa: BLE001 — fichier absent ou illisible
            log.warning("Analyse IA impossible pour %s : %s", path, exc)
            continue
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO sound_embeddings(sound_id, model, vector) VALUES (?, ?, ?)",
                (sid, MODEL_ID, vec.astype(np.float32).tobytes()),
            )
        done += 1
    return done


def load_embeddings(conn: sqlite3.Connection) -> tuple[list[int], np.ndarray]:
    rows = conn.execute("SELECT sound_id, vector FROM sound_embeddings WHERE model = ? ORDER BY sound_id", (MODEL_ID,))
    ids, vecs = [], []
    for sid, blob in rows:
        ids.append(sid)
        vecs.append(np.frombuffer(blob, dtype=np.float32))
    return ids, (np.stack(vecs) if vecs else np.zeros((0, 512), np.float32))


def reclassify(conn: sqlite3.Connection) -> int:
    """Recalcule catégories IA, ambiances et caractéristiques pour toute la bibliothèque."""
    ids, E = load_embeddings(conn)
    labels = classify_many(E)
    dsp: dict[int, dict[str, tuple[float, float]]] = {}
    for sid, trait, value, conf in conn.execute(
        "SELECT sound_id, trait, value, confidence FROM sound_trait_sources WHERE origin = 'dsp'"
    ):
        dsp.setdefault(sid, {})[trait] = (value, conf)
    name_cats: dict[int, set[str]] = {}
    for sid, cat in conn.execute("SELECT sound_id, category FROM sound_categories WHERE origin IN ('nom', 'utilisateur')"):
        name_cats.setdefault(sid, set()).add(cat)

    with conn:
        conn.execute("DELETE FROM sound_categories WHERE origin = 'ia'")
        conn.execute("DELETE FROM sound_trait_sources WHERE origin = 'ia'")
        for sid, lab in zip(ids, labels):
            known = name_cats.get(sid, set())
            ia = {c: p for c, p in lab.categories.items() if c not in known}
            # Les catégories principales sont implicites : on les ajoute pour la navigation.
            for c in with_parents(set(ia)) - set(ia) - known:
                ia[c] = max(p for k, p in ia.items() if k in set(ia)) if ia else 0.5
            conn.executemany(
                "INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, ?, 'ia')",
                [(sid, c, p) for c, p in ia.items()],
            )
            conn.execute("DELETE FROM sound_tags WHERE sound_id = ? AND kind = 'mood'", (sid,))
            conn.executemany(
                "INSERT INTO sound_tags(sound_id, kind, tag, weight) VALUES (?, 'mood', ?, ?)",
                [(sid, m, w) for m, w in lab.moods.items()],
            )
            conn.executemany(
                "INSERT INTO sound_trait_sources(sound_id, trait, origin, value, confidence) VALUES (?, ?, 'ia', ?, ?)",
                [(sid, t, v, c) for t, (v, c) in lab.traits.items()],
            )
            merged = merge_traits(dsp.get(sid, {}), lab.traits)
            conn.execute("DELETE FROM sound_traits WHERE sound_id = ?", (sid,))
            conn.executemany(
                "INSERT INTO sound_traits(sound_id, trait, value, confidence) VALUES (?, ?, ?, ?)",
                [(sid, t, float(np.clip(v, 1, 10)), float(np.clip(c, 0, 1))) for t, (v, c) in merged.items()],
            )
            if not known and lab.categories:
                best = max(lab.categories, key=lab.categories.get)
                conn.execute("UPDATE sounds SET sound_type = ? WHERE id = ? AND sound_type IS NULL", (best, sid))
    return len(ids)
