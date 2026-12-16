import pytest

from sonotheque.search.criteria import SearchCriteria, TechnicalFilters
from sonotheque.search.saved import SavedSearches, SavedSearchError


def exemple():
    c = SearchCriteria(text="drop")
    c.set_slider("Agressivité", 9)
    c.set_slider("Caractère électronique", 12)  # borné à 10
    c.set_slider("Luminosité", 3)
    c.toggle_mood("Sombre")
    c.toggle_mood("Industriel")
    c.toggle_genre("Hard Techno")
    c.toggle_type("Impacts")
    c.technical = TechnicalFilters(duration_max=4.0, usage="drop")
    return c


def test_boutons_bascule_et_curseur_neutre():
    c = SearchCriteria()
    assert c.toggle_mood("Sombre") is True
    assert c.toggle_mood("Sombre") is False  # deuxième clic : désactivé
    c.set_slider("Tension", 7)
    c.set_slider("Tension", None)  # retour au neutre
    assert c.is_empty()
    with pytest.raises(KeyError):
        c.toggle_genre("Polka")


def test_criteres_fx_et_libelles():
    c = exemple()
    assert c.is_fx
    assert c.sliders["Caractère électronique"] == 10
    labels = c.active_labels()
    assert "Sombre" in labels and "Agressivité 9/10" in labels and "Durée max. : 4 s" in labels and "Usage : drop" in labels
    c.reset()
    assert c.is_empty() and not c.is_fx


def test_json_aller_retour():
    c = exemple()
    assert SearchCriteria.from_json(c.to_json()) == c


def test_recherches_enregistrees(conn):
    saved = SavedSearches(conn)
    sid = saved.save("FX industriels pour drop", exemple())
    assert saved.get(sid).criteria == exemple()  # tous les réglages reviennent

    modifie = exemple()
    modifie.set_slider("Agressivité", None)
    saved.update(sid, modifie)
    assert "Agressivité" not in saved.get(sid).criteria.sliders

    saved.rename(sid, "Impacts drop hard techno")
    saved.save("Pad sombre et atmosphérique", SearchCriteria(moods={"Sombre", "Atmosphérique"}))
    assert [s.name for s in saved.list()] == ["Impacts drop hard techno", "Pad sombre et atmosphérique"]
    with pytest.raises(SavedSearchError):
        saved.save("pad SOMBRE et atmosphérique", SearchCriteria())
    saved.delete(sid)
    assert len(saved.list()) == 1
