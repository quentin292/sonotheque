"""Classement IA testé sans le modèle audio : on utilise comme « sons » les
vecteurs CLAP de descriptions connues (même espace que l'audio)."""

import numpy as np

from sonotheque.analysis.classify import _prompt_vectors, classify_many, merge_traits
from sonotheque.analysis.clap import MODEL_ID
from sonotheque.analysis.pipeline import missing_embeddings, reclassify
from sonotheque.library.curation import forget_sounds, remove_sounds, removed_ids, restore_sounds
from sonotheque.library.favorites import Favorites
from sonotheque.search.criteria import SearchCriteria
from sonotheque.search.engine import search
from tests.conftest import add_sound


def vec(prompt):
    return _prompt_vectors()[prompt]


def test_prompts_a_jour():
    from sonotheque.analysis.labels import all_prompts

    assert sorted(_prompt_vectors()) == all_prompts(), "relancer tools/build_prompts.py"


def test_categories_multiples_et_confiance():
    kick, riser, pad = classify_many(np.stack([vec("a techno kick drum"), vec("a rising build up sound effect"), vec("a soft evolving pad")]))
    assert max(kick.categories, key=kick.categories.get) == "Kicks"
    assert max(riser.categories, key=riser.categories.get) == "Risers"
    assert "Pads" in pad.categories
    for lab in (kick, riser, pad):
        assert all(0 < p <= 1 for p in lab.categories.values())
    # Deux catégories presque aussi proches : le son est rangé dans les deux.
    from sonotheque.analysis.classify import select_categories

    names = ["Kicks", "Impacts", "Percussions", "Pads"]
    got = select_categories(np.array([0.50, 0.48, 0.47, 0.30]), names)
    assert set(got) == {"Kicks", "Impacts"} and got["Kicks"] == 1.0 and 0.3 < got["Impacts"] < 1
    assert select_categories(np.array([0.1, 0.09, 0.0, 0.0]), names) == {}


def test_rien_de_net_rien_d_invente():
    rng = np.random.default_rng(0)
    noise = rng.standard_normal(512).astype(np.float32)
    assert classify_many((noise / np.linalg.norm(noise))[None])[0].categories == {}


def test_caracteristiques_classees_dans_la_bibliotheque():
    prompts = ["an aggressive harsh distorted sound", "a gentle soft calm sound"] + ["a sound"] * 30
    labels = classify_many(np.stack([vec(p) for p in prompts]))
    agg = [lab.traits["Agressivité"][0] for lab in labels]
    assert agg[0] == max(agg) and agg[1] == min(agg)
    assert all(1 <= v <= 10 for v in agg)
    assert "Agressif" in labels[0].moods


def test_fusion_mesure_et_ia():
    merged = merge_traits({"Luminosité": (2.0, 0.6)}, {"Luminosité": (6.0, 0.2), "Tension": (7.0, 0.5)})
    assert 2.0 < merged["Luminosité"][0] < 4.0 and merged["Tension"] == (7.0, 0.5)


def test_reclassement_bibliotheque_et_recherche(conn):
    kick = add_sound(conn, "track 01")  # nom muet : seule l'IA peut le classer
    snare = add_sound(conn, "Snare Tight", sound_type="Snares")
    with conn:
        conn.execute("INSERT INTO sound_categories VALUES (?, 'Snares', 1.0, 'nom')", (snare,))
        for sid, p in ((kick, "a kick drum"), (snare, "a snare drum")):
            conn.execute("INSERT INTO sound_embeddings VALUES (?, ?, ?)", (sid, MODEL_ID, vec(p).tobytes()))
    assert missing_embeddings(conn) == []
    assert reclassify(conn) == 2
    cats = {r[0]: r[1] for r in conn.execute("SELECT category, origin FROM sound_categories WHERE sound_id = ?", (kick,))}
    assert cats.get("Kicks") == "ia" and cats.get("Percussions") == "ia"  # catégorie principale ajoutée
    # Le nom reste prioritaire et n'est pas dupliqué par l'IA
    assert conn.execute("SELECT origin FROM sound_categories WHERE sound_id = ? AND category = 'Snares'", (snare,)).fetchone()[0] == "nom"
    # Choisir « Percussions » trouve les deux ; « Kicks » seulement le kick
    assert {r.sound_id for r in search(conn, SearchCriteria(types={"Percussions"}))} == {kick, snare}
    assert [r.sound_id for r in search(conn, SearchCriteria(types={"Kicks"}))] == [kick]


def test_retirer_restaurer_et_pas_de_reimport(conn, tmp_path):
    import soundfile as sf

    from sonotheque.library.importer import import_folder
    from tests.test_import_analyse import SR, impact

    sf.write(tmp_path / "Kick A.wav", impact(), SR)
    sf.write(tmp_path / "Kick B.wav", impact(), SR)
    import_folder(conn, tmp_path, analyse=False)
    a, b = (r[0] for r in conn.execute("SELECT id FROM sounds ORDER BY name"))
    Favorites(conn).add(a)
    assert remove_sounds(conn, a) == 1
    assert [r.sound_id for r in search(conn, SearchCriteria())] == [b]
    assert removed_ids(conn) == [a]
    import_folder(conn, tmp_path, analyse=False)  # réimport : reste retiré
    assert removed_ids(conn) == [a] and conn.execute("SELECT COUNT(*) FROM sounds").fetchone()[0] == 2
    restore_sounds(conn, a)
    assert {r.sound_id for r in search(conn, SearchCriteria())} == {a, b}
    assert Favorites(conn).ids() == [a]  # les favoris sont conservés
    assert forget_sounds(conn, [b])[0].endswith("Kick B.wav")


def test_migration_v1_reclasse_avec_les_nouvelles_categories(tmp_path):
    import sqlite3

    from sonotheque.library import db

    path = tmp_path / "ancienne.db"
    old = sqlite3.connect(path)
    old.executescript(db.MIGRATIONS[0])
    old.execute("PRAGMA user_version = 1")
    old.execute("INSERT INTO sounds (path, name, sound_type) VALUES (?, ?, ?)", (str(tmp_path / "Kick 01.wav"), "Kick 01", "Percussions"))
    old.execute("INSERT INTO sounds (path, name, sound_type) VALUES (?, ?, ?)", (str(tmp_path / "sample 12.wav"), "sample 12", "Basses"))
    old.commit()
    old.close()
    conn = db.connect(path)
    cats = dict(conn.execute("SELECT s.name, group_concat(c.category) FROM sounds s JOIN sound_categories c ON c.sound_id = s.id GROUP BY s.id"))
    assert cats == {"Kick 01": "Kicks", "sample 12": "Basses"}
    assert conn.execute("SELECT sound_type FROM sounds WHERE name = 'Kick 01'").fetchone()[0] == "Kicks"
    conn.close()
