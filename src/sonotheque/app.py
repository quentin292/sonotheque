"""Fenêtre principale (socle).

L'interface définitive sera développée après le choix d'un des trois
concepts visuels. Ce socle ne contient que des fonctions réelles :
informations de version et mise à jour automatique.
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sonotheque import APP_NAME, updater
from sonotheque.paths import logs_dir

STYLE = """
QWidget { background: #16181b; color: #d7dade; font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; }
QMenuBar { background: #111315; }
QMenuBar::item:selected, QMenu::item:selected { background: #2a2e33; }
QMenu { background: #1c1f22; border: 1px solid #2a2e33; }
QStatusBar { background: #111315; color: #8b9096; }
QPushButton { background: #2a2e33; border: 1px solid #3a3f45; border-radius: 4px; padding: 4px 12px; }
QPushButton:hover { background: #33383e; }
QLabel#title { font-size: 22pt; font-weight: 300; color: #eef0f2; }
QLabel#subtitle { color: #8b9096; }
"""


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.version = updater.current_version()
        self.setWindowTitle(f"{APP_NAME} {self.version}")
        self.resize(1100, 700)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel(
            f"Version {self.version}\n"
            "Socle de l'application : l'interface de recherche arrive dans les prochaines versions."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        self.setCentralWidget(central)

        self.restart_button = QPushButton("Redémarrer pour mettre à jour")
        self.restart_button.setVisible(False)
        self.restart_button.clicked.connect(updater.restart_to_apply)
        self.statusBar().addPermanentWidget(self.restart_button)

        help_menu = self.menuBar().addMenu("&Aide")
        self.check_action = QAction("Rechercher des mises à jour", self)
        self.check_action.triggered.connect(self._manual_check)
        help_menu.addAction(self.check_action)
        about = QAction(f"À propos de {APP_NAME}", self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

        self._manual = False
        self.updates = updater.UpdateController(self)
        self.updates.result.connect(self._on_update_result)
        self.statusBar().showMessage("Recherche de mises à jour…")
        self.updates.check()

    def _manual_check(self) -> None:
        self._manual = True
        self.statusBar().showMessage("Recherche de mises à jour…")
        self.updates.check()

    def _on_update_result(self, res: updater.UpdateResult) -> None:
        manual, self._manual = self._manual, False
        if res.state is updater.UpdateState.READY:
            self.statusBar().showMessage(
                f"La version {res.version} est prête. Elle sera installée au prochain démarrage."
            )
            self.restart_button.setVisible(True)
        else:
            self.statusBar().showMessage(res.message, 8000)
        if manual and res.state is not updater.UpdateState.READY:
            QMessageBox.information(self, "Mises à jour", res.message)

    def closeEvent(self, event) -> None:  # noqa: N802 (API Qt)
        self.updates.shutdown()
        super().closeEvent(event)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            f"À propos de {APP_NAME}",
            f"<b>{APP_NAME}</b> {self.version}<br>"
            "Moteur de recherche intelligent de sons, instruments et FX.<br>"
            "Mises à jour automatiques depuis GitHub.",
        )


def run(argv: list[str]) -> int:
    logging.basicConfig(
        filename=logs_dir() / "sonotheque.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLE)
    app.setFont(QFont("Segoe UI", 10))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(run(sys.argv))
