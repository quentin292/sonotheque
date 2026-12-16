"""Mise à jour automatique depuis les Releases GitHub, via Velopack.

Fonctionnement :
1. Au démarrage, une vérification a lieu en arrière-plan.
2. Si une nouvelle version existe, elle est téléchargée en silence
   (mise à jour différentielle quand c'est possible).
3. Elle est appliquée au prochain démarrage, ou tout de suite si
   l'utilisateur clique sur « Redémarrer ».
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum, auto

from PySide6.QtCore import QObject, QThread, Signal

from sonotheque import REPO_URL, __version__

log = logging.getLogger(__name__)


class UpdateState(Enum):
    UNAVAILABLE = auto()  # Lancé depuis les sources : pas d'installation Velopack.
    UP_TO_DATE = auto()
    READY = auto()  # Une mise à jour est téléchargée et prête.
    ERROR = auto()


@dataclass
class UpdateResult:
    state: UpdateState
    message: str
    version: str | None = None


def _manager():
    import velopack

    return velopack.UpdateManager(velopack.GithubSource(REPO_URL))


def current_version() -> str:
    try:
        return _manager().get_current_version()
    except Exception:  # noqa: BLE001 — non installé : version des sources.
        return __version__


def check_and_download() -> UpdateResult:
    """Vérifie et télécharge une mise à jour. Bloquant : à appeler hors du fil de l'interface."""
    try:
        manager = _manager()
    except ImportError:
        return UpdateResult(UpdateState.UNAVAILABLE, "Module de mise à jour absent.")
    except Exception as exc:  # noqa: BLE001
        # Velopack refuse de fonctionner hors d'une installation (exécution depuis les sources).
        log.info("Mises à jour indisponibles : %s", exc)
        return UpdateResult(UpdateState.UNAVAILABLE, "Mises à jour indisponibles hors version installée.")

    try:
        pending = manager.get_update_pending_restart()
        if pending is not None:
            return UpdateResult(UpdateState.READY, "Mise à jour prête.", pending.Version)

        info = manager.check_for_updates()
        if info is None:
            return UpdateResult(UpdateState.UP_TO_DATE, "Application à jour.", manager.get_current_version())

        manager.download_updates(info)
        version = info.TargetFullRelease.Version
        return UpdateResult(UpdateState.READY, "Mise à jour prête.", version)
    except Exception as exc:  # noqa: BLE001 — réseau absent, GitHub indisponible…
        log.warning("Échec de la vérification des mises à jour : %s", exc)
        return UpdateResult(UpdateState.ERROR, "Impossible de vérifier les mises à jour (connexion ?).")


def restart_to_apply() -> None:
    manager = _manager()
    pending = manager.get_update_pending_restart()
    if pending is not None:
        manager.apply_updates_and_restart(pending)


class UpdateWorker(QObject):
    finished = Signal(object)  # UpdateResult

    def run(self) -> None:
        self.finished.emit(check_and_download())


class UpdateController(QObject):
    """Lance une vérification dans un fil séparé pour ne jamais bloquer l'interface."""

    result = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: QThread | None = None
        self._worker: UpdateWorker | None = None

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def check(self) -> None:
        if self.busy:
            return
        self._thread = QThread()
        self._worker = UpdateWorker()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_finished)
        self._thread.start()

    def shutdown(self) -> None:
        """Attend la fin d'une vérification en cours (appelé à la fermeture)."""
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(10_000)

    def _on_finished(self, res: UpdateResult) -> None:
        assert self._thread is not None
        self._thread.quit()
        self._thread.wait()
        self._thread = None
        self._worker = None
        self.result.emit(res)
