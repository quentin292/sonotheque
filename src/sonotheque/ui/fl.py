"""Transfert vers FL Studio : quel fichier glisser, et dans quel outil de FL il s'ouvre.

FL Studio accepte les fichiers glissés depuis l'Explorateur : un son va dans un
Sampler (ou sur la Playlist), une SoundFont s'ouvre dans Fruity SoundFont Player,
un SFZ dans DirectWave. On transmet le fichier d'origine, sans copie ni conversion.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl, Signal
from PySide6.QtGui import QDrag, QGuiApplication
from PySide6.QtWidgets import QApplication, QPushButton


def fl_target(path: str) -> str:
    """Outil de FL Studio qui recevra ce fichier."""
    ext = Path(path).suffix.lower()
    if ext == ".sf2":
        return "Fruity SoundFont Player"
    if ext == ".sfz":
        return "DirectWave"
    return "Sampler (ou la Playlist)"


def file_mime(paths: list[str]) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    mime.setText("\n".join(paths))
    return mime


def copy_files(paths: list[str]) -> None:
    """Copie les fichiers (Ctrl+V dans l'Explorateur ou le navigateur de FL)."""
    QGuiApplication.clipboard().setMimeData(file_mime(paths))


class FlDragButton(QPushButton):
    """Gros bouton à glisser dans FL Studio. Un simple clic copie le fichier."""

    copied = Signal(str)

    def __init__(self) -> None:
        super().__init__("⇱  Glisser vers FL Studio")
        self.setObjectName("flButton")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.path: str | None = None
        self._press: QPoint | None = None
        self.clicked.connect(self._copy)
        self.set_path(None)

    def set_path(self, path: str | None) -> None:
        self.path = path
        self.setEnabled(bool(path))
        if path:
            self.setToolTip(
                f"Maintiens le clic et dépose ce bouton dans FL Studio.\n"
                f"Fichier : {path}\nS'ouvre dans : {fl_target(path)}\n"
                "Un simple clic copie le fichier (Ctrl+V dans un dossier)."
            )
        else:
            self.setToolTip("")

    def _copy(self) -> None:
        if self.path:
            copy_files([self.path])
            self.copied.emit(self.path)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if (
            self.path
            and self._press is not None
            and (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._press = None
            self.setDown(False)
            drag = QDrag(self)
            drag.setMimeData(file_mime([self.path]))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            drag.exec(Qt.DropAction.CopyAction)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        super().mouseMoveEvent(e)
