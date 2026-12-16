import pytest

from sonotheque.library import db
from sonotheque.library.favorites import CollectionError, Collections, Favorites
from tests.conftest import add_sound


def test_favoris_ajout_retrait_et_persistance(tmp_path):
    path = tmp_path / "library.db"
    conn = db.connect(path)
    a, b, c = (add_sound(conn, n) for n in "abc")
    fav = Favorites(conn)
    assert fav.toggle(a) is True
    fav.add(b)
    fav.add(b)  # pas de doublon
    assert fav.count() == 2
    assert fav.marked([a, b, c]) == {a, b}
    conn.close()

    # Après fermeture et réouverture du logiciel
    conn = db.connect(path)
    fav = Favorites(conn)
    assert set(fav.ids()) == {a, b}
    assert fav.toggle(a) is False
    assert fav.ids() == [b]


def test_retirer_plusieurs_favoris(conn):
    ids = [add_sound(conn, f"s{i}") for i in range(5)]
    fav = Favorites(conn)
    for i in ids:
        fav.add(i)
    fav.remove(ids[:3])
    assert set(fav.ids()) == set(ids[3:])


def test_collections(conn):
    a, b = add_sound(conn, "basse"), add_sound(conn, "lead")
    col = Collections(conn)
    basses = col.create("Mes meilleures basses")
    techno = col.create("  Leads   techno ")
    col.add(basses, a)
    col.add(techno, [a, b])  # un son dans plusieurs collections
    assert {c.name for c in col.of_sound(a)} == {"Mes meilleures basses", "Leads techno"}
    assert {c.name: c.count for c in col.list()} == {"Leads techno": 2, "Mes meilleures basses": 1}

    with pytest.raises(CollectionError):
        col.create("mes MEILLEURES basses")
    with pytest.raises(CollectionError):
        col.create("   ")
    col.rename(techno, "Leads hard techno")
    col.remove(techno, a)
    assert col.items(techno) == [b]
    col.delete(basses)
    assert [c.name for c in col.list()] == ["Leads hard techno"]
    # Supprimer une collection ne supprime pas les sons
    assert conn.execute("SELECT COUNT(*) FROM sounds").fetchone()[0] == 2


def test_suppression_d_un_son_nettoie_favoris_et_collections(conn):
    a = add_sound(conn, "a")
    Favorites(conn).add(a)
    col = Collections(conn)
    cid = col.create("Inspirations")
    col.add(cid, a)
    with conn:
        conn.execute("DELETE FROM sounds WHERE id = ?", (a,))
    assert Favorites(conn).count() == 0
    assert col.items(cid) == []
