"""Analyse IA de la bibliothèque, en arrière-plan.

1. Calcule l'empreinte CLAP des sons qui n'en ont pas encore (une seule fois par son).
2. Classe chaque son par son type réel (empreinte CLAP + mesures du signal).
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable

import numpy as np

from sonotheque.analysis.clap import MODEL_ID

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


def _features_for(conn: sqlite3.Connection, sid: int, path: str):
    """Mesures du signal (calculées une fois, gardées dans sound_meta)."""
    import json

    from sonotheque.analysis.identify import Features, measure
    from sonotheque.audio.instrument import read_audio

    row = conn.execute("SELECT features FROM sound_meta WHERE sound_id = ?", (sid,)).fetchone()
    if row and row[0]:
        try:
            return Features(**json.loads(row[0]))
        except (TypeError, ValueError):
            pass
    try:
        data, sr, _ = read_audio(path, 10.0)
    except Exception:  # noqa: BLE001 — fichier absent ou illisible
        return None
    f = measure(data.mean(axis=1), sr)
    conn.execute("INSERT OR IGNORE INTO sound_meta(sound_id) VALUES (?)", (sid,))
    conn.execute("UPDATE sound_meta SET features = ? WHERE sound_id = ?", (json.dumps(f.as_dict()), sid))
    return f


def reclassify(conn: sqlite3.Connection, should_stop: Callable[[], bool] | None = None) -> int:
    """Classe chaque son par son type réel (écoute CLAP + mesures du signal ; le nom n'est qu'un indice).

    Les choix faits à la main (origine « utilisateur ») ne sont jamais remplacés. Un son dont le type
    reste incertain va dans « À vérifier ».
    """
    import json

    from sonotheque.analysis.identify import identify
    from sonotheque.library.taxonomy import FAMILY_OF, UNCERTAIN

    ids, E = load_embeddings(conn)
    emb = dict(zip(ids, E))
    user = {sid for (sid,) in conn.execute("SELECT DISTINCT sound_id FROM sound_categories WHERE origin = 'utilisateur'")}
    # Sons rangés par le tri de la bibliothèque : déjà classés à l'écoute, on ne refait pas le travail.
    user |= {sid for (sid,) in conn.execute("SELECT sound_id FROM sound_meta WHERE original_path IS NOT NULL")}
    rows = conn.execute(
        "SELECT id, path FROM sounds WHERE removed_at IS NULL AND lower(path) NOT LIKE '%.sfz' AND lower(path) NOT LIKE '%.sf2'"
    ).fetchall()
    done = 0
    for sid, path in rows:
        if should_stop and should_stop():
            break
        if sid in user or sid not in emb:
            continue
        f = _features_for(conn, sid, path)
        if f is None:
            continue
        res = identify(emb[sid], f, path.replace("\\", "/").rsplit("/", 2)[-2] + " " + os.path.basename(path))
        with conn:
            conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin IN ('nom', 'ia')", (sid,))
            if res.sub:
                conn.executemany(
                    "INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, ?, 'ia')",
                    [(sid, res.sub, res.confidence), (sid, FAMILY_OF[res.sub], res.confidence)],
                )
                conn.execute("UPDATE sounds SET sound_type = ? WHERE id = ?", (res.sub, sid))
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, 0, 'ia')",
                    (sid, UNCERTAIN),
                )
            conn.execute("INSERT OR IGNORE INTO sound_meta(sound_id) VALUES (?)", (sid,))
            conn.execute(
                "UPDATE sound_meta SET status = ?, candidates = ? WHERE sound_id = ?",
                ("ok" if res.sub else "à vérifier", json.dumps(res.candidates), sid),
            )
        done += 1
    return done
