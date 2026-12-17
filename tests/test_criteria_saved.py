import json

import pytest

from sonotheque.search.criteria import SearchCriteria, TechnicalFilters
from sonotheque.search.saved import SavedSearches, SavedSearchError


def exemple():
    c = SearchCriteria(text="drop")
    c.toggle_type("Impact")
    c.toggle_type("808")
    c.technical = TechnicalFilters(duration_max=4.0, sample_rate=44100, audio_format="wav")
    return c


def test_boutons_bascule():
    c = SearchCriteria()
    assert c.toggle_type("Kick") is True
    assert c.toggle_type("Kick") is False  # deuxième clic : désactivé
    assert c.is_empty()
    with pytest.raises(KeyError):
        c.toggle_type("Agressif")  # plus de critères subjectifs


def test_libelles_et_reinitialisation():
    labels = exemple().active_labels()
    assert {"Impact", "808", "Durée max. : 4 s", "Fréquence d'échantillonnage : 44100 Hz"} <= set(labels)
    c = exemple()
    c.reset()
    assert c.is_empty()


def test_json_aller_retour():
    c = exemple()
    assert SearchCriteria.from_json(c.to_json()) == c


def test_ancienne_recherche_relue_sans_criteres_subjectifs():
    old = json.dumps({"version": 1, "text": "x", "sliders": {"Agressivité": 9}, "moods": ["Sombre"],
                      "genres": ["Techno"], "types": ["Impacts", "Kicks"], "technical": {"usage": "drop", "duration_max": 3}})
    c = SearchCriteria.from_json(old)
    assert c.types == {"Impact", "Kick"}  # catégories renommées à la refonte
    assert c.technical == TechnicalFilters(duration_max=3)


def test_recherches_enregistrees(conn):
    saved = SavedSearches(conn)
    sid = saved.save("Impacts pour drop", exemple())
    assert saved.get(sid).criteria == exemple()  # tous les réglages reviennent

    modifie = exemple()
    modifie.toggle_type("808")
    saved.update(sid, modifie)
    assert "808" not in saved.get(sid).criteria.types

    saved.rename(sid, "Impacts drop")
    saved.save("Pads", SearchCriteria(types={"Pad"}))
    assert [s.name for s in saved.list()] == ["Impacts drop", "Pads"]
    with pytest.raises(SavedSearchError):
        saved.save("PADS", SearchCriteria())
    saved.delete(sid)
    assert len(saved.list()) == 1
