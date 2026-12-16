from sonotheque.search.criteria import SearchCriteria, TechnicalFilters
from sonotheque.search.engine import search
from sonotheque.search.scoring import SoundProfile, rank, score, slider_match
from tests.conftest import add_sound


def crit(**sliders):
    c = SearchCriteria()
    for k, v in sliders.items():
        c.set_slider(k.replace("_", " "), v)
    return c


def test_valeur_visee_et_non_maximum():
    # Un curseur à 5 favorise 5, pas 10.
    assert slider_match(5, 5, 1.0) == 1.0
    assert slider_match(5, 10, 1.0) < slider_match(5, 6, 1.0)
    # L'incertitude élargit la tolérance.
    assert slider_match(5, 7, 0.0) > slider_match(5, 7, 1.0)


def test_curseur_neutre_sans_effet():
    a = SoundProfile(1, "A", traits={"Agressivité": (9, 0.9)})
    b = SoundProfile(2, "B", traits={"Agressivité": (2, 0.9)})
    vide = SearchCriteria()
    assert score(a, vide).score == score(b, vide).score == 1.0


def test_classement_combine():
    c = crit(Agressivité=9, Luminosité=3)
    c.toggle_mood("Industriel")
    c.toggle_genre("Hard Techno")
    bon = SoundProfile(1, "Bon", traits={"Agressivité": (9, 0.9), "Luminosité": (3, 0.8)}, moods={"Industriel": 1.0}, genres={"Hard Techno": 0.9})
    moyen = SoundProfile(2, "Moyen", traits={"Agressivité": (6, 0.8), "Luminosité": (5, 0.6)}, genres={"Techno": 1.0})
    mauvais = SoundProfile(3, "Mauvais", traits={"Agressivité": (1, 0.9), "Luminosité": (10, 0.9)}, moods={"Aérien": 1.0}, genres={"Ambient": 1.0})
    res = rank([mauvais, moyen, bon], c)
    assert [r.sound_id for r in res] == [1, 2, 3]
    assert res[0].percent >= 90 and res[0].label == "Très pertinent"
    assert "Agressivité 9/10" in res[0].matched


def test_inconnu_non_penalise_mais_derriere_un_son_qui_correspond():
    c = crit(Agressivité=9)
    c.toggle_mood("Sombre")
    connu_bon = SoundProfile(1, "Connu", traits={"Agressivité": (9, 0.9), "Luminosité": (2, 0.8)})
    inconnu = SoundProfile(2, "Inconnu")
    connu_mauvais = SoundProfile(3, "Contraire", traits={"Agressivité": (1, 0.9), "Luminosité": (9, 0.9)})
    res = {r.sound_id: r for r in rank([connu_bon, inconnu, connu_mauvais], c)}
    assert res[1].score > res[2].score > res[3].score
    assert res[2].known_ratio == 0 and len(res[2].unknown) == 2
    # « Sombre » est déduit de la luminosité quand l'étiquette manque.
    assert "Sombre" in res[1].matched


def test_filtres_stricts_et_inconnus():
    c = SearchCriteria(types={"FX"}, technical=TechnicalFilters(duration_max=4.0, usage="drop"))
    impact = SoundProfile(1, "Impact", sound_type="Impacts", duration_s=2.0, usage=frozenset({"drop"}))
    long = SoundProfile(2, "Long", sound_type="Risers", duration_s=16.0)
    basse = SoundProfile(3, "Basse", sound_type="Basses", duration_s=1.0)
    mystere = SoundProfile(4, "Mystère")  # tout inconnu : conservé
    ids = [r.sound_id for r in rank([impact, long, basse, mystere], c)]
    assert ids == [1, 4]


def test_texte_et_recherche_dans_la_base(conn):
    a = add_sound(conn, "Dark Tension Riser", sound_type="Risers", duration_s=8.0, usage="build-up,transition")
    b = add_sound(conn, "Soft Pad Air", sound_type="Pads", duration_s=12.0)
    with conn:
        conn.execute("INSERT INTO sound_traits VALUES (?, 'Tension', 9, 0.8)", (a,))
        conn.execute("INSERT INTO sound_traits VALUES (?, 'Tension', 2, 0.8)", (b,))
        conn.execute("INSERT INTO sound_tags VALUES (?, 'mood', 'Sombre', 1.0)", (a,))
    c = crit(Tension=8)
    c.text = "riser sombre"
    res = search(conn, c)
    assert res[0].sound_id == a and res[0].score > res[1].score
    # Recherche limitée aux favoris / à une collection
    assert [r.sound_id for r in search(conn, c, within=[b])] == [b]
    assert search(conn, c, within=[]) == []
    c.technical = TechnicalFilters(usage="build-up")
    assert [r.sound_id for r in search(conn, c)] == [a, b]  # b : usage inconnu, conservé
