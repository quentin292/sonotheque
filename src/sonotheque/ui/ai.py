"""Analyse IA de la bibliothèque en arrière-plan (téléchargement du modèle, empreintes, classement)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QThread, Signal

from sonotheque.library import db

log = logging.getLogger(__name__)


def ai_enabled() -> bool:
    if os.environ.get("SONOTHEQUE_NO_AI") or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return QSettings().value("ia/active", True, type=bool)


def set_ai_enabled(on: bool) -> None:
    QSettings().setValue("ia/active", on)


class AnalysisWorker(QObject):
    progress = Signal(str, float)
    finished = Signal(object)  # (nombre de sons classés, message d'erreur ou None)

    def __init__(self, db_path: Path) -> None:
        super().__init__()
        self.db_path, self._stop = db_path, False

    def run(self) -> None:
        from sonotheque.analysis import clap
        from sonotheque.analysis.pipeline import compute_embeddings, missing_embeddings, reclassify

        conn = db.connect(self.db_path)
        try:
            if not missing_embeddings(conn) and not conn.execute("SELECT 1 FROM sound_embeddings LIMIT 1").fetchone():
                self.finished.emit((0, None))
                return
            if not clap.model_ready():
                self.progress.emit("Téléchargement du modèle d'IA (112 Mo)…", 0.0)
                clap.download_model(
                    progress=lambda d, t: self.progress.emit("Téléchargement du modèle d'IA…", d / t if t else 0.0),
                    should_stop=lambda: self._stop,
                )
            if missing_embeddings(conn):
                encoder = clap.ClapAudio()
                compute_embeddings(
                    conn,
                    encoder,
                    progress=lambda i, n, name: self.progress.emit(f"Analyse IA {i}/{n} : {name}", i / n),
                    should_stop=lambda: self._stop,
                )
            self.progress.emit("Classement de la bibliothèque…", 1.0)
            count = reclassify(conn)
            self.finished.emit((count, None))
        except Exception as exc:  # noqa: BLE001 — pas de réseau, modèle illisible…
            log.warning("Analyse IA interrompue : %s", exc)
            self.finished.emit((0, str(exc)))
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop = True


class AnalysisController(QObject):
    progress = Signal(str, float)
    finished = Signal(object)

    def __init__(self, db_path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._thread: QThread | None = None
        self._worker: AnalysisWorker | None = None
        self._again = False

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def start(self) -> None:
        """Lance l'analyse ; si elle tourne déjà, elle sera relancée à la fin (nouveaux sons)."""
        if self.busy:
            self._again = True
            return
        self._thread = QThread()
        self._worker = AnalysisWorker(self.db_path)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress)
        self._worker.finished.connect(self._on_finished)
        self._thread.start(QThread.Priority.LowPriority)

    def _on_finished(self, result) -> None:
        if self._thread is None:  # déjà arrêtée (shutdown)
            return
        self._thread.quit()
        self._thread.wait()
        self._thread = self._worker = None
        self.finished.emit(result)
        if self._again and result[1] is None:
            self._again = False
            self.start()

    def shutdown(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(15_000)
        self._thread = self._worker = None
        self._again = False
