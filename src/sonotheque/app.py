"""Démarrage de l'application."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from sonotheque import APP_NAME
from sonotheque.paths import logs_dir
from sonotheque.ui.main_window import MainWindow
from sonotheque.ui.settings import apply_appearance

__all__ = ["MainWindow", "run"]


def run(argv: list[str]) -> int:
    logging.basicConfig(
        filename=logs_dir() / "sonotheque.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    apply_appearance(app)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(run(sys.argv))
