"""Tests de l'interface : chaque bouton, curseur et option fait réellement quelque chose."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import soundfile as sf
from PySide6.QtWidgets import QApplication

from sonotheque.library import db
from sonotheque.library.importer import import_folder
from tests.test_import_analyse import SR, impact, pad, riser


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("SONOTHEQUE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "Hard Techno Pack"
    (root / "FX").mkdir(parents=True)
    (root / "Pads").mkdir()
    sf.write(root / "FX" / "Dark Riser.wav", riser(), SR)
    sf.write(root / "FX" / "Big Impact.wav", impact(), SR)
    sf.write(root / "Pads" / "Soft Pad.wav", pad(), SR)
    db_path = tmp_path / "library.db"
    conn = db.connect(db_path)
    import_folder(conn, root)
    conn.close()

    from sonotheque.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    w = MainWindow(db_path)
    w.show()
    app.processEvents()
    yield w
    w.close()


def names(w):
    return [r.name for r in w.model.rows]


def test_bibliotheque_affichee(window):
    assert sorted(names(window)) == ["Big Impact", "Dark Riser", "Soft Pad"]
    assert not window.model.show_score  # pas de critère : pas de pertinence affichée


def test_boutons_de_type_et_criteres_fx(window):
    b = window.builder
    assert not b.fx_section.isVisibleTo(window)
    b.types.buttons["FX"].click()
    assert "FX" in b.criteria.types and b.fx_section.isVisibleTo(window)
    window.run_search()
    assert sorted(names(window)) == ["Big Impact", "Dark Riser"]
    b.evolution.setCurrentText("montée")
    window.run_search()
    assert names(window) == ["Dark Riser"]
    b.types.buttons["FX"].click()  # deuxième clic : désactivé
    window.run_search()
    assert len(names(window)) == 3 and b.criteria.technical.evolution is None


def test_curseur_neutre_puis_actif_change_le_classement(window):
    s = window.builder.sliders["Luminosité"]
    assert s.toggle.text() == "Neutre"
    s.toggle.click()
    s.slider.setValue(10)
    window.run_search()
    assert window.model.show_score and window.builder.criteria.sliders == {"Luminosité": 10}
    assert names(window)[0] == "Dark Riser"  # bruit : le plus lumineux
    s.slider.setValue(1)
    window.run_search()
    assert names(window)[0] != "Dark Riser"
    s.toggle.click()  # retour au neutre
    assert window.builder.criteria.sliders == {}


def test_criteres_actifs_et_reinitialiser(window):
    b = window.builder
    b.moods.buttons["Sombre"].click()
    b.genres.buttons["Hard Techno"].click()
    window.run_search()
    assert sorted(b.criteria.active_labels()) == ["Hard Techno", "Sombre"]
    b.remove_label("Sombre")  # ✕ sur un critère actif
    assert not b.moods.buttons["Sombre"].isChecked() and b.criteria.moods == set()
    window.reset_search()
    assert b.criteria.is_empty() and not b.genres.buttons["Hard Techno"].isChecked()


def test_favoris_et_collections(window):
    rows = {r.name: r for r in window.model.rows}
    window.toggle_favorite(rows["Dark Riser"])
    assert window.favorites.count() == 1
    window.nav = ("fav", None)
    window.run_search()
    assert names(window) == ["Dark Riser"] and window.model.rows[0].favorite
    window.set_favorites([rows["Dark Riser"].sound_id], False)
    assert names(window) == [] and window.favorites.count() == 0

    cid = window.collections.create("FX de transition")
    window._add_to_collection(cid, [rows["Dark Riser"].sound_id, rows["Big Impact"].sound_id])
    window.nav = ("collection", cid)
    window.run_search()
    assert sorted(names(window)) == ["Big Impact", "Dark Riser"]
    window._remove_from_collection([rows["Big Impact"].sound_id])
    assert names(window) == ["Dark Riser"]


def test_recherche_enregistree_restaure_tous_les_reglages(window):
    b = window.builder
    window.query.setText("riser")
    b.types.buttons["Risers"].click()
    b.moods.buttons["Industriel"].click()
    b.sliders["Tension"].set_value(8)
    b.criteria.set_slider("Tension", 8)
    b.dur_max.setValue(10)
    c = b.criteria
    c.text = window.query.text()
    sid = window.saved.save("FX industriels pour drop", c)

    window.reset_search()
    assert b.criteria.is_empty()
    window.load_saved(sid)
    assert window.query.text() == "riser"
    assert b.types.buttons["Risers"].isChecked() and b.moods.buttons["Industriel"].isChecked()
    assert b.sliders["Tension"].toggle.isChecked() and b.sliders["Tension"].slider.value() == 8
    assert b.dur_max.value() == 10 and b.fx_section.isVisibleTo(window)


def test_inspecteur_et_glisser_vers_fl_studio(window):
    window.table.selectRow(0)
    window.show_inspector(window.table.currentIndex())
    assert window.insp_title.text() == window.model.rows[0].name
    assert "Droits non vérifiés" in window.insp_origin.text()
    mime = window.model.mimeData([window.model.index(0, 1)])
    assert mime.urls()[0].toLocalFile().endswith(".wav")
