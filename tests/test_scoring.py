from sonotheque.search.criteria import SearchCriteria, TechnicalFilters
from sonotheque.search.engine import search
from sonotheque.search.scoring import SoundProfile, rank, score
from tests.conftest import add_sound


def test_recherche_vide_sans_effet():
    a = SoundProfile(1, "A", sound_type="Kick")
    b = SoundProfile(2, "B", sound_type="Riser")
    vide = SearchCriteria()
    assert score(a, vide).score == score(b, vide).score == 1.0


def test_type_sur_passe_devant_type_probable():
    c = SearchCriteria(types={"808"})
    sur = SoundProfile(1, "Sûr", categories={"808": 0.95})
    probable = SoundProfile(2, "Probable", categories={"808": 0.5})
    autre = SoundProfile(3, "Autre", categories={"Kick": 0.9})
    res = rank([probable, autre, sur], c)
    assert [r.sound_id for r in res] == [1, 2]
    assert res[0].label == "Très pertinent"


def test_filtres_stricts_et_inconnus():
    c = SearchCriteria(types={"FX"}, technical=TechnicalFilters(duration_max=4.0, sample_rate=44100))
    impact = SoundProfile(1, "Impact", sound_type="Impact", duration_s=2.0, sample_rate=44100)
    long = SoundProfile(2, "Long", sound_type="Riser", duration_s=16.0)
    basse = SoundProfile(3, "Basse", sound_type="Synth Bass", duration_s=1.0)
    autre_frequence = SoundProfile(4, "48 k", sound_type="Whoosh", duration_s=1.0, sample_rate=48000)
    mystere = SoundProfile(5, "Mystère")  # tout inconnu : conservé
    ids = [r.sound_id for r in rank([impact, long, basse, autre_frequence, mystere], c)]
    assert ids == [1, 5]


def test_texte_et_recherche_dans_la_base(conn):
    a = add_sound(conn, "Dark Tension Riser", sound_type="Riser", duration_s=8.0)
    b = add_sound(conn, "Soft Pad Air", sound_type="Pad", duration_s=6.0)
    c = SearchCriteria(text="tension riser")
    res = search(conn, c)
    assert res[0].sound_id == a and res[0].score > res[1].score
    # Recherche limitée aux favoris / à une collection
    assert [r.sound_id for r in search(conn, c, within=[b])] == [b]
    assert search(conn, c, within=[]) == []
    c.technical = TechnicalFilters(duration_max=7.0)
    assert [r.sound_id for r in search(conn, c)] == [b]
