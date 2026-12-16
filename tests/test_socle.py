import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SONOTHEQUE_DATA_DIR", str(tmp_path / "data"))
    from sonotheque.paths import data_dir, logs_dir

    assert data_dir() == tmp_path / "data"
    assert logs_dir().is_dir()


def test_updates_unavailable_from_sources():
    """Lancée depuis les sources, l'application ne doit ni planter ni prétendre être à jour."""
    from sonotheque.updater import UpdateState, check_and_download

    assert check_and_download().state is UpdateState.UNAVAILABLE


def test_main_window_starts(tmp_path, monkeypatch, qtbot=None):
    monkeypatch.setenv("SONOTHEQUE_DATA_DIR", str(tmp_path))
    from PySide6.QtWidgets import QApplication

    from sonotheque.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    assert "Sonothèque" in window.windowTitle()
    window.updates.check()  # n'est pas relancée si déjà en cours
    window.close()
