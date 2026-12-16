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
    b.subtypes["FX"].buttons["Risers"].click()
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
    assert b.subtypes["FX"].buttons["Risers"].isChecked() and b.moods.buttons["Industriel"].isChecked()
    assert b.sliders["Tension"].toggle.isChecked() and b.sliders["Tension"].slider.value() == 8
    assert b.dur_max.value() == 10 and b.fx_section.isVisibleTo(window)


def test_inspecteur_et_glisser_vers_fl_studio(window):
    window.table.selectRow(0)
    window.show_inspector(window.table.currentIndex())
    assert window.insp_title.text() == window.model.rows[0].name
    assert "Droits non vérifiés" in window.insp_origin.text()
    mime = window.model.mimeData([window.model.index(0, 1)])
    assert mime.urls()[0].toLocalFile().endswith(".wav")


def _select(w, name):
    row = names(w).index(name)
    w.table.selectRow(row)
    w.table.setCurrentIndex(w.model.index(row, 1))
    QApplication.processEvents()


def test_categories_hierarchiques_dans_la_colonne_de_gauche(window):
    from sonotheque.ui.main_window import NAV_TYPE

    fx = window._find_nav_item((NAV_TYPE, "FX"))
    assert fx is not None and fx.text(1) == "2"
    children = {fx.child(i).text(0) for i in range(fx.childCount())}
    assert {"Risers", "Impacts"} <= children
    window._go((NAV_TYPE, "FX"))
    assert sorted(names(window)) == ["Big Impact", "Dark Riser"]
    window._go((NAV_TYPE, "Risers"))
    assert names(window) == ["Dark Riser"]
    assert window.model.rows[0].sound_type == "Risers"


def test_sous_types_dans_le_constructeur(window):
    b = window.builder
    b.types.buttons["FX"].click()
    sub = b.subtypes["FX"]
    assert sub.isVisibleTo(window)
    sub.buttons["Impacts"].click()
    window.run_search()
    assert "Impacts" in b.criteria.types
    assert names(window)[0] == "Big Impact"


def test_retirer_puis_restaurer_un_son(window):
    from sonotheque.ui.main_window import NAV_REMOVED
    from sonotheque.ui.results import COL_REMOVE

    _select(window, "Soft Pad")
    row = window.model.rows[names(window).index("Soft Pad")]
    window.table.remove_clicked.emit(row)
    assert "Soft Pad" not in names(window)
    assert window.undo_btn.isVisible()
    removed = window._find_nav_item((NAV_REMOVED, None))
    assert removed.text(1) == "1"
    window._go((NAV_REMOVED, None))
    assert names(window) == ["Soft Pad"]
    assert window.model.data(window.model.index(0, COL_REMOVE)) == "↺"
    window.table.remove_clicked.emit(window.model.rows[0])
    assert names(window) == []
    window._go(("all", None))
    assert "Soft Pad" in names(window)
    # Annuler depuis la barre d'état
    window.remove_sounds([row.sound_id])
    window.undo_btn.click()
    assert "Soft Pad" in names(window)
    # Le retrait persiste dans la base
    window.remove_sounds([row.sound_id])
    window.reload_library()
    assert "Soft Pad" not in names(window)


def test_clavier_pc_joue_le_son_selectionne(window):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    played = []
    window.keys.engine.note_on = lambda n, v: played.append(n)
    window.keys._audio_ok = True
    _select(window, "Soft Pad")
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a")
    assert not window.keys.handle_key(ev, True)  # clavier désactivé
    window.keys.toggle.click()
    window._instrument_timer.timeout.emit()
    assert window.keys.engine.sample is not None
    assert "Soft Pad" in window.keys.info.text()
    assert window.keys.handle_key(ev, True)
    window.keys.handle_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.NoModifier, "z"), True)
    assert played == [60, 62]  # A = Do5, Z = Ré5
    window.keys.up.click()
    window.keys.handle_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_E, Qt.KeyboardModifier.NoModifier, "e"), True)
    assert played[-1] == 76  # Mi6


def test_inspecteur_affiche_les_categories(window):
    window.tabs.setCurrentIndex(1)
    _select(window, "Big Impact")
    assert "Impacts (d'après le nom)" in window.insp_meta.text()


def test_sons_similaires_caracteristiques_puis_ia(window):
    import numpy as np

    from sonotheque.ui.main_window import NAV_SIMILAR

    _select(window, "Dark Riser")
    window.find_similar_to_current()
    ref = next(p for p in window.profiles if p.name == "Dark Riser")
    assert window.nav == (NAV_SIMILAR, ref.id)
    assert "Dark Riser" not in names(window) and len(names(window)) == 2
    assert window.model.show_score and window._similar_method == "caractéristiques"
    # Avec des empreintes IA : la plus proche passe en tête
    ids = {p.name: p.id for p in window.profiles}
    vec = {"Dark Riser": [1, 0, 0], "Soft Pad": [0.9, 0.1, 0], "Big Impact": [0, 1, 0]}
    with window.conn:
        for n, v in vec.items():
            window.conn.execute(
                "INSERT INTO sound_embeddings VALUES (?, 'laion-clap-htsat-unfused', ?)",
                (ids[n], np.array(v + [0] * 509, np.float32).tobytes()),
            )
    window.reload_library()
    assert names(window) == ["Soft Pad", "Big Impact"] and window._similar_method == "ia"
    assert window.model.rows[0].percent > 90 and window.model.rows[1].percent == 0
    assert window._find_nav_item((NAV_SIMILAR, ref.id)) is not None


def test_modifier_les_categories_a_la_main(window, monkeypatch):
    from sonotheque.ui.category_dialog import CategoryDialog

    _select(window, "Soft Pad")
    sid = window._current_row().sound_id
    monkeypatch.setattr(CategoryDialog, "exec", lambda self: (self.set_checked({"Textures", "Drones"}), 1)[1])
    window.edit_categories([sid])
    p = window.by_id[sid]
    assert set(p.categories) == {"Textures", "Drones"} and p.sound_type == "Drones"
    window.tabs.setCurrentIndex(1)
    _select(window, "Soft Pad")
    assert "choisi par toi" in window.insp_meta.text()
    # L'IA ne remplace pas ce choix
    from sonotheque.analysis.pipeline import reclassify

    reclassify(window.conn)
    window.reload_library()
    assert set(window.by_id[sid].categories) == {"Textures", "Drones"}
    monkeypatch.setattr(CategoryDialog, "exec", lambda self: CategoryDialog.RESET)
    window.edit_categories([sid])
    assert set(window.by_id[sid].categories) == {"Pads"}


def test_export_et_forme_d_onde(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    dest = tmp_path / "vers FL"
    dest.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(dest))
    window.tabs.setCurrentIndex(1)
    _select(window, "Big Impact")
    assert window.waveform.data is not None and window.waveform.duration > 0
    window.insp_export.click()
    assert (dest / "Big Impact.wav").is_file()


def test_instrument_sf2_et_clavier_midi(window, tmp_path):
    from sonotheque.audio.midi import parse
    from tests.test_instrument import make_sf2, sine

    sf2 = make_sf2(tmp_path / "Bells.sf2", [("Bells", sine(440), 69, (0, 127)), ("Bass", sine(110), 45, (20, 60))])
    window.keys.load_sound(str(sf2), "Bells")
    assert window.keys.engine.instrument.kind == "sf2"
    assert window.keys.preset.count() == 2 and not window.keys.preset.isHidden()
    window.keys._on_preset(1)
    assert window.keys.engine.instrument.preset_index == 1
    played = []
    window.keys._audio_ok = True
    window.keys.engine.note_on = lambda n, v: played.append((n, v))
    assert parse([0x90, 60, 0]) == ("off", 60, 0) and parse([0xB0, 64, 127]) == ("sustain", 64, 127)
    window.keys.midi.handle([0x90, 48, 90])
    window.keys.midi.handle([0xB0, 64, 127])
    assert played == [(48, 90)] and window.keys.sustain.isChecked()


def test_bouton_vers_fl_studio(window):
    from PySide6.QtGui import QGuiApplication

    from sonotheque.ui.results import COL_FL

    window.tabs.setCurrentIndex(1)
    _select(window, "Big Impact")
    row = window._current_row()
    assert window.fl_button.isEnabled() and window.fl_button.path == row.path
    assert "Big Impact.wav" in window.fl_file.text() and "Sampler" in window.fl_file.text()
    window.fl_button.click()
    urls = QGuiApplication.clipboard().mimeData().urls()
    assert [os.path.normpath(u.toLocalFile()) for u in urls] == [os.path.normpath(row.path)]
    assert window.model.data(window.model.index(0, COL_FL)) == "⇱ FL"
    window.table.fl_clicked.emit(window.model.rows[1])
    got = [os.path.normpath(u.toLocalFile()) for u in QGuiApplication.clipboard().mimeData().urls()]
    assert got == [os.path.normpath(window.model.rows[1].path)]
    from sonotheque.ui.fl import fl_target

    assert fl_target("a.sf2") == "Fruity SoundFont Player" and fl_target("b.sfz") == "DirectWave"
    QGuiApplication.clipboard().clear()  # presse-papiers vidé avant la fermeture de Qt (plateforme de test)


def test_parametres_affichage_ecoute_et_sons_stockes(window, monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings

    from sonotheque.ui import settings as prefs
    from sonotheque.ui import theme
    from sonotheque.ui.settings import SettingsDialog

    QSettings().clear()
    dlg = SettingsDialog(window)
    # Couleur de l'interface : appliquée tout de suite et mémorisée
    dlg.color_box.setCurrentIndex(dlg.color_box.findData("#e0605a"))
    dlg._on_color(dlg.color_box.currentIndex())
    assert theme.ACCENT == "#e0605a" and prefs.accent() == "#e0605a"
    assert "#e0605a" in QApplication.instance().styleSheet()
    dlg.text_box.setCurrentText("Grand")
    assert "10.5pt" in QApplication.instance().styleSheet()
    # Taille de la fenêtre
    dlg.size_box.setCurrentText("Petite (1280 × 800)")
    assert prefs.window_size() == "Petite (1280 × 800)"
    assert window.width() <= max(1280, window.minimumSizeHint().width())
    dlg._reset_display()
    assert theme.ACCENT == theme.DEFAULT_ACCENT
    # Écoute sur Do 5 : seulement pour les sons mélodiques
    ids = {p.name: p.id for p in window.profiles}
    assert window._is_melodic(ids["Soft Pad"]) and not window._is_melodic(ids["Big Impact"])
    dlg.c5_check.setChecked(False)
    assert not window._is_melodic(ids["Soft Pad"])
    # Sons stockés
    dlg.tabs.setCurrentIndex(2)
    assert "3</b> sons" in dlg.storage_info.text()
    assert window.remove_all_sounds(confirm=False)
    assert window.profiles == [] and window.model.rows == []
    dlg.refresh_storage()
    assert "<b>0</b> sons" in dlg.storage_info.text()
    QSettings().clear()


def test_transposition_sur_do5():
    import numpy as np

    from sonotheque.audio.pitch import detect_midi
    from sonotheque.audio.player import transpose_to

    sr = 44100
    t = np.arange(sr) / sr
    la3 = (0.5 * np.sin(2 * np.pi * 220 * t))[:, None].astype("float32")  # La 3 = MIDI 57
    out = transpose_to(la3, sr, 60)
    assert abs(detect_midi(out, sr) - 60) < 0.3
    noise = np.random.default_rng(0).normal(0, 0.3, (sr, 1)).astype("float32")
    assert transpose_to(noise, sr, 60) is noise  # pas de note : joué tel quel
