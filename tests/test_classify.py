"""Classement IA testé sans le modèle audio : on utilise comme « sons » les
vecteurs CLAP de descriptions connues (même espace que l'audio)."""

import numpy as np

import pytest

from sonotheque.analysis import identify as ident
from sonotheque.analysis.identify import Features, _prompt_vectors, identify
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

    assert sorted(_prompt_vectors()) == sorted(all_prompts()), "relancer tools/build_prompts.py"


@pytest.fixture
def sans_references(monkeypatch):
    """Les « sons » des tests sont des descriptions : on ne les compare qu'aux descriptions."""
    monkeypatch.setattr(ident, "_references", lambda: None)


def frappe(**kw):
    base = dict(duration=0.5, attack=0.002, decay=0.2, sustained=0.1, f0=55.0, tonal=0.5, glide=0.0, centroid=300.0,
                low=0.6, high=0.01, flatness=0.05, onsets=1, regular=0.0, rising=-20.0, brightening=-0.2, tail_end=-40.0,
                peak_pos=0.02)
    return Features(**{**base, **kw})


def test_type_reconnu_a_l_ecoute(sans_references):
    res = identify(vec("a kick drum one shot"), frappe())
    assert res.sub == "Kick" and res.family == "Drums & Percussions"


def test_mesures_rendent_un_type_improbable():
    from sonotheque.analysis.identify import compatible

    # Un son de 3 s qui monte et finit au maximum n'a pas l'allure d'une frappe.
    riser = frappe(duration=3.0, attack=1.5, decay=0.0, rising=12.0, brightening=0.8, peak_pos=0.95, tail_end=-1.0)
    assert compatible("Kick", riser) is False and compatible("Riser", riser) is True
    assert compatible("Kick", frappe()) is True and compatible("Riser", frappe()) is False


def test_rien_de_net_rien_d_invente(sans_references):
    rng = np.random.default_rng(0)
    noise = rng.standard_normal(512).astype(np.float32)
    res = identify(noise / np.linalg.norm(noise), frappe(), "track 01")
    assert res.sub is None and res.reason.startswith("hésitation")


def test_categorie_annoncee_confirmee_seulement_par_l_ecoute(sans_references):
    kick = vec("a kick drum one shot")
    assert identify(kick, frappe(), declared="Kick").sub == "Kick"
    # Un dossier « Pads » ne fait pas d'un kick un pad, ni d'ailleurs un kick : l'écoute contredit, on vérifie.
    res = identify(kick, frappe(), declared="Pad")
    assert res.sub is None and res.reason.startswith("annoncé Pad")
    # Le nom du fichier sert d'annonce quand la banque ne dit rien.
    assert identify(kick, frappe(), "Pad 01").sub is None


def test_boucle_rejetee():
    loop = frappe(duration=4.0, onsets=16, regular=0.9)
    assert identify(None, loop).reject == "boucle"


def test_sons_de_reference(monkeypatch):
    subs, *_ = ident._type_matrix()
    rng = np.random.default_rng(1)
    centre = rng.standard_normal(512).astype(np.float32)
    refs = centre + 0.05 * rng.standard_normal((12, 512)).astype(np.float32)
    monkeypatch.setattr(ident, "_references", lambda: (refs / np.linalg.norm(refs, axis=1, keepdims=True),
                                                       np.full(12, subs.index("808"))))
    p = ident.probabilities(centre / np.linalg.norm(centre))
    assert subs[int(np.argmax(p))] == "808"


def test_reclassement_bibliotheque_et_recherche(conn, sans_references):
    kick = add_sound(conn, "track 01")  # nom muet : seule l'écoute peut le classer
    snare = add_sound(conn, "Snare Tight", sound_type="Snare")
    with conn:
        conn.execute("INSERT INTO sound_categories VALUES (?, 'Snare', 1.0, 'utilisateur')", (snare,))
        for sid, p in ((kick, "a kick drum one shot"), (snare, "a snare drum hit")):
            conn.execute("INSERT INTO sound_embeddings VALUES (?, ?, ?)", (sid, MODEL_ID, vec(p).tobytes()))
    assert missing_embeddings(conn) == []
    monkeypatch_features = {kick: frappe(), snare: frappe(centroid=2500, low=0.1)}
    from sonotheque.analysis import pipeline

    orig = pipeline._features_for
    pipeline._features_for = lambda _c, sid, _p: monkeypatch_features[sid]
    try:
        assert reclassify(conn) == 1  # le choix fait à la main n'est pas refait
    finally:
        pipeline._features_for = orig
    cats = {r[0]: r[1] for r in conn.execute("SELECT category, origin FROM sound_categories WHERE sound_id = ?", (kick,))}
    assert cats == {"Kick": "ia", "Drums & Percussions": "ia"}  # famille ajoutée
    assert {r.sound_id for r in search(conn, SearchCriteria(types={"Drums & Percussions"}))} == {kick, snare}
    assert [r.sound_id for r in search(conn, SearchCriteria(types={"Kick"}))] == [kick]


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
    assert set(cats["Kick 01"].split(",")) == {"Kick", "Drums & Percussions"}
    assert set(cats["sample 12"].split(",")) == {"Synth Bass", "Bass"}
    assert conn.execute("SELECT sound_type FROM sounds WHERE name = 'Kick 01'").fetchone()[0] == "Kick"
    conn.close()
