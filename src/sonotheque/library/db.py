"""Base de données SQLite locale.

Un seul fichier (`library.db`) contient l'index des sons, leurs profils,
les favoris, les collections et les recherches enregistrées. Il se
sauvegarde par simple copie. Le schéma évolue par migrations numérotées :
une mise à jour de l'application ne perd jamais les données.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1 — sons, profils, favoris, collections, recherches enregistrées
    """
    CREATE TABLE sounds (
        id              INTEGER PRIMARY KEY,
        path            TEXT NOT NULL UNIQUE,
        name            TEXT NOT NULL,
        sound_type      TEXT,            -- Basses, Leads, Risers, Impacts… (voir search.criteria.SOUND_TYPES)
        family          TEXT,            -- instrument | sample | fx
        duration_s      REAL,
        bpm             REAL,
        musical_key     TEXT,            -- ex. « Fa mineur »
        freq_band       TEXT,            -- sub | grave | médium | aigu | large
        synthesis       TEXT,            -- analogique, FM, wavetable, échantillonné…
        polyphony       TEXT,            -- mono | poly
        audio_format    TEXT,            -- wav, flac, mp3, sf2, sfz…
        has_effects     INTEGER,         -- 1 / 0 / NULL si inconnu
        articulation    TEXT,            -- percussif | mélodique | mixte
        evolution       TEXT,            -- montée | descente | impact | texture | stable
        usage           TEXT,            -- usages séparés par des virgules : intro,build-up,break,drop,transition,outro
        source          TEXT,
        license         TEXT,
        added_at        TEXT NOT NULL DEFAULT (datetime('now'))
    );
    -- Caractéristiques subjectives estimées (1 à 10) avec leur confiance (0 à 1).
    CREATE TABLE sound_traits (
        sound_id    INTEGER NOT NULL REFERENCES sounds(id) ON DELETE CASCADE,
        trait       TEXT NOT NULL,
        value       REAL NOT NULL CHECK (value BETWEEN 1 AND 10),
        confidence  REAL NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1),
        PRIMARY KEY (sound_id, trait)
    );
    -- Ambiances (mood) et genres (genre) associés à un son, avec un poids de 0 à 1.
    CREATE TABLE sound_tags (
        sound_id    INTEGER NOT NULL REFERENCES sounds(id) ON DELETE CASCADE,
        kind        TEXT NOT NULL CHECK (kind IN ('mood', 'genre')),
        tag         TEXT NOT NULL,
        weight      REAL NOT NULL DEFAULT 1.0,
        PRIMARY KEY (sound_id, kind, tag)
    );
    CREATE TABLE favorites (
        sound_id    INTEGER PRIMARY KEY REFERENCES sounds(id) ON DELETE CASCADE,
        added_at    TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE collections (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
        created_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE collection_items (
        collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
        sound_id      INTEGER NOT NULL REFERENCES sounds(id) ON DELETE CASCADE,
        added_at      TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (collection_id, sound_id)
    );
    CREATE TABLE saved_searches (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
        criteria    TEXT NOT NULL,       -- JSON (search.criteria.SearchCriteria)
        created_at  TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX idx_sounds_type ON sounds(sound_type);
    CREATE INDEX idx_tags_tag ON sound_tags(kind, tag);
    """,
    # 2 — catégories multiples, empreintes CLAP, sources des caractéristiques, sons retirés
    """
    CREATE TABLE sound_categories (
        sound_id    INTEGER NOT NULL REFERENCES sounds(id) ON DELETE CASCADE,
        category    TEXT NOT NULL,
        confidence  REAL NOT NULL DEFAULT 1.0,
        origin      TEXT NOT NULL CHECK (origin IN ('nom', 'ia', 'utilisateur')),
        PRIMARY KEY (sound_id, category)
    );
    CREATE INDEX idx_categories ON sound_categories(category);
    CREATE TABLE sound_embeddings (
        sound_id    INTEGER PRIMARY KEY REFERENCES sounds(id) ON DELETE CASCADE,
        model       TEXT NOT NULL,
        vector      BLOB NOT NULL
    );
    -- Valeurs brutes par origine ('dsp' = mesure, 'ia' = CLAP), fusionnées dans sound_traits.
    CREATE TABLE sound_trait_sources (
        sound_id    INTEGER NOT NULL REFERENCES sounds(id) ON DELETE CASCADE,
        trait       TEXT NOT NULL,
        origin      TEXT NOT NULL,
        value       REAL NOT NULL,
        confidence  REAL NOT NULL,
        PRIMARY KEY (sound_id, trait, origin)
    );
    INSERT INTO sound_trait_sources SELECT sound_id, trait, 'dsp', value, confidence FROM sound_traits;
    INSERT INTO sound_categories SELECT id, sound_type, 1.0, 'nom' FROM sounds WHERE sound_type IS NOT NULL;
    -- Sons retirés par l'utilisateur : masqués, restaurables, jamais réimportés comme nouveaux.
    ALTER TABLE sounds ADD COLUMN removed_at TEXT;
    """,
    # 3 — refonte : métadonnées techniques objectives, provenance, statut du classement
    """
    CREATE TABLE sound_meta (
        sound_id      INTEGER PRIMARY KEY REFERENCES sounds(id) ON DELETE CASCADE,
        sample_rate   INTEGER,
        channels      INTEGER,
        bit_depth     INTEGER,
        sha1          TEXT,             -- empreinte du contenu (doublons exacts)
        original_path TEXT,             -- fichier d'origine dans la banque téléchargée
        status        TEXT,             -- ok | à vérifier
        candidates    TEXT,             -- JSON : meilleures hypothèses de classement
        features      TEXT              -- JSON : mesures du signal (analysis.identify.Features)
    );
    CREATE INDEX idx_meta_sha1 ON sound_meta(sha1);
    """,
]


def connect(path: Path | str) -> sqlite3.Connection:
    """Ouvre (et crée ou met à niveau si besoin) la base."""
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        with conn:
            conn.executescript(script)
            conn.execute(f"PRAGMA user_version = {number}")
    if 0 < version < 2:
        # Bibliothèque existante : on reclasse les noms de fichiers avec les catégories précises (808, Kicks…).
        from sonotheque.library.importer import refresh_name_categories

        refresh_name_categories(conn)
    if 0 < version < 3:
        remap_legacy_categories(conn)


def remap_legacy_categories(conn: sqlite3.Connection) -> None:
    """Anciennes catégories (Kicks, Basses…) -> classement par type (Kick, Synth Bass…), familles ajoutées."""
    from sonotheque.library.taxonomy import FAMILY_OF, LEGACY

    rows = conn.execute("SELECT sound_id, category, confidence, origin FROM sound_categories").fetchall()
    with conn:
        conn.execute("DELETE FROM sound_categories")
        for sid, cat, conf, origin in rows:
            new = LEGACY.get(cat, cat if cat in FAMILY_OF else None)
            if not new:
                continue
            for c in (new, FAMILY_OF[new]):
                conn.execute(
                    "INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, ?, ?)",
                    (sid, c, conf, origin),
                )
        for sid, cat in conn.execute("SELECT id, sound_type FROM sounds WHERE sound_type IS NOT NULL").fetchall():
            conn.execute("UPDATE sounds SET sound_type = ? WHERE id = ?", (LEGACY.get(cat, cat if cat in FAMILY_OF else None), sid))
        # Ambiances et caractéristiques subjectives : supprimées.
        conn.execute("DELETE FROM sound_tags")
        conn.execute("DELETE FROM sound_traits")
        conn.execute("DELETE FROM sound_trait_sources")


def default_path() -> Path:
    from sonotheque.paths import data_dir

    return data_dir() / "library.db"
