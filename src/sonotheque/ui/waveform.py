"""Forme d'onde du son sélectionné (inspecteur), avec la tête de lecture pendant l'écoute.

Clic sur la forme d'onde : écoute. Pour un instrument SF2/SFZ, on affiche la note jouée à l'écoute.
"""

from __future__ import annotations

import logging
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QElapsedTimer, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from sonotheque.ui.theme import ACCENT

log = logging.getLogger(__name__)
COLUMNS = 400
MAX_SECONDS = 60.0  # au-delà (longues boucles), on n'affiche que la première minute


def peaks(data: np.ndarray, columns: int = COLUMNS) -> np.ndarray:
    """(colonnes, 2) : minimum et maximum de chaque tranche, canaux mélangés."""
    mono = data.mean(axis=1) if data.ndim == 2 else data
    if len(mono) == 0:
        return np.zeros((columns, 2), np.float32)
    edges = np.linspace(0, len(mono), columns + 1).astype(int)
    out = np.zeros((columns, 2), np.float32)
    for i in range(columns):
        a, b = edges[i], max(edges[i + 1], edges[i] + 1)
        seg = mono[a:b]
        if len(seg):
            out[i] = seg.min(), seg.max()
    return out


class WaveformWidget(QWidget):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(72)
        self.setMaximumHeight(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clique pour écouter")
        self.data: np.ndarray | None = None
        self.duration = 0.0
        self.shown_seconds = 0.0
        self.message = ""
        self._cache: OrderedDict[str, tuple[np.ndarray, float, float]] = OrderedDict()
        self._clock = QElapsedTimer()
        self._play_len = 0.0
        self._timer = QTimer(self, interval=30)
        self._timer.timeout.connect(self._tick)

    def set_path(self, path: str | None) -> None:
        self.stop_playhead()
        if not path:
            self.data, self.message = None, ""
            self.update()
            return
        if path in self._cache:
            self._cache.move_to_end(path)
            self.data, self.duration, self.shown_seconds = self._cache[path]
            self.message = ""
        else:
            try:
                from sonotheque.audio.instrument import read_audio

                audio, sr, duration = read_audio(path, MAX_SECONDS)
                self.data = peaks(audio)
                self.duration, self.shown_seconds = duration, len(audio) / sr
                self.message = ""
                self._cache[path] = (self.data, self.duration, self.shown_seconds)
                if len(self._cache) > 64:
                    self._cache.popitem(last=False)
            except Exception as exc:  # noqa: BLE001 — fichier déplacé, illisible…
                log.info("Forme d'onde indisponible pour %s : %s", path, exc)
                self.data, self.message = None, "Forme d'onde indisponible"
        self.update()

    # --- tête de lecture --------------------------------------------------
    def start_playhead(self, seconds: float) -> None:
        self._play_len = seconds
        self._clock.start()
        self._timer.start()

    def stop_playhead(self) -> None:
        self._timer.stop()
        self._play_len = 0.0
        self.update()

    def _tick(self) -> None:
        if self._clock.elapsed() / 1000 >= self._play_len:
            self.stop_playhead()
        self.update()

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    # --- dessin -------------------------------------------------------------
    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#13171a"))
        mid = h / 2
        p.setPen(QPen(QColor("#252b30"), 1))
        p.drawLine(0, int(mid), w, int(mid))
        if self.data is None:
            p.setPen(QColor("#7d878d"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        scale = (h / 2 - 4) / max(1e-6, float(np.abs(self.data).max()))
        n = len(self.data)
        path = QPainterPath()
        path.moveTo(0, mid - self.data[0, 1] * scale)
        for i in range(1, n):
            path.lineTo(i * w / (n - 1), mid - self.data[i, 1] * scale)
        for i in range(n - 1, -1, -1):
            path.lineTo(i * w / (n - 1), mid - self.data[i, 0] * scale)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT).darker(140))
        p.drawPath(path)
        if self._timer.isActive() and self.shown_seconds > 0:
            x = min(1.0, self._clock.elapsed() / 1000 / self.shown_seconds) * w
            p.setPen(QPen(QColor("#dfe4e6"), 1.5))
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        p.setPen(QColor("#9ba5ab"))
        label = f"{self.duration:.2f} s" + (" (début)" if self.duration > self.shown_seconds + 0.05 else "")
        p.drawText(self.rect().adjusted(6, 4, -6, -4), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, label)
