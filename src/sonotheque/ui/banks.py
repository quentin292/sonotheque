"""Banques de sons intégrées : téléchargement en arrière-plan et fenêtre de gestion."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QInputDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from sonotheque.library import packs


class BanksWorker(QObject):
    progress = Signal(str, float)
    pack_done = Signal(str, int)  # nom, nombre de sons
    finished = Signal(object)  # liste d'erreurs (nom, message)

    def __init__(self, db_path: Path, catalogue: list[packs.Pack] | None = None) -> None:
        super().__init__()
        self.db_path, self.catalogue, self._stop = db_path, catalogue, False

    def run(self) -> None:
        errors = packs.sync(
            self.db_path,
            self.catalogue,
            progress=self.progress.emit,
            should_stop=lambda: self._stop,
            on_pack_done=lambda _p, totals: self.pack_done.emit("Bibliothèque NEXORA", int(totals.get("gardés", 0))),
        )
        self.finished.emit([(p.name, msg) for p, msg in errors])

    def stop(self) -> None:
        self._stop = True


class BanksController(QObject):
    """Lance l'installation des banques dans un fil séparé (connexion SQLite propre au fil)."""

    progress = Signal(str, float)
    pack_done = Signal(str, int)
    finished = Signal(object)

    def __init__(self, db_path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._thread: QThread | None = None
        self._worker: BanksWorker | None = None

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def start(self, catalogue: list[packs.Pack] | None = None) -> None:
        if self.busy:
            return
        self._thread = QThread()
        self._worker = BanksWorker(self.db_path, catalogue)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress)
        self._worker.pack_done.connect(self.pack_done)
        self._worker.finished.connect(self._on_finished)
        self._thread.start()

    def stop(self) -> None:
        if self._worker is not None:
            self._worker.stop()

    def shutdown(self) -> None:
        if self._thread is not None:
            self.stop()
            self._thread.quit()
            self._thread.wait(15_000)

    def _on_finished(self, errors) -> None:
        assert self._thread is not None
        self._thread.quit()
        self._thread.wait()
        self._thread = None
        self._worker = None
        self.finished.emit(errors)


def _size(mb: float) -> str:
    return f"{mb / 1000:.1f} Go" if mb >= 1000 else f"{mb:.0f} Mo"


class BanksDialog(QDialog):
    """Liste des banques : contenu, licence, taille, état. Activer / désactiver / supprimer."""

    COLS = ("Banque", "Contenu", "Licence", "Taille", "État")

    def __init__(self, controller: BanksController, conn, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Banques de sons")
        self.resize(1100, 620)
        self.controller, self.conn = controller, conn
        self.catalogue = packs.bundled_catalogue()
        v = QVBoxLayout(self)
        intro = QLabel(
            "Ces banques sont téléchargées automatiquement depuis leur source d'origine, puis triées (un son par "
            "instrument et articulation, sans boucles) et ajoutées à ta bibliothèque. Les banques « usage perso » "
            "(Sonniss) sont téléchargées directement sur ton PC : tu peux les utiliser dans tes morceaux, mais pas "
            "les redistribuer. Pour les licences « crédit obligatoire », cite l'auteur si tu publies ta musique.",
            wordWrap=True,
            objectName="muted",
        )
        v.addWidget(intro)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (0, 3, 4):
            head.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        head.resizeSection(2, 240)
        v.addWidget(self.table, 1)
        self.total = QLabel(objectName="muted")
        v.addWidget(self.total)
        row = QHBoxLayout()
        self.toggle_btn = QPushButton("Désactiver")
        self.toggle_btn.clicked.connect(self._toggle)
        self.remove_btn = QPushButton("Supprimer du disque")
        self.remove_btn.clicked.connect(self._remove)
        self.key_btn = QPushButton("Clé Freesound…")
        self.key_btn.clicked.connect(self._freesound_key)
        folder_btn = QPushButton("Ouvrir le dossier des banques")
        folder_btn.clicked.connect(self._open_folder)
        self.install_btn = QPushButton("Installer maintenant", objectName="primary")
        self.install_btn.clicked.connect(self._install)
        close_btn = QPushButton("Fermer")
        close_btn.clicked.connect(self.accept)
        for b in (self.toggle_btn, self.remove_btn, self.key_btn, folder_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.install_btn)
        row.addWidget(close_btn)
        v.addLayout(row)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        controller.pack_done.connect(lambda *_: self.refresh())
        controller.finished.connect(lambda *_: self.refresh())
        self.refresh()

    def _state_label(self, state: packs.State, p: packs.Pack) -> str:
        if state.is_disabled(p):
            return "Proposée (à activer)" if not p.default_enabled and p.id not in state.data["disabled"] else "Désactivée"
        if p.archive == "freesound" and not state.freesound_token:
            return "En attente de ta clé Freesound"
        entry = state.installed(p.id)
        if state.is_current(p):
            return f"Installée ({entry.get('sounds', 0)} sons)"
        if entry and entry.get("files"):
            return "Analyse en attente"
        return "En attente"

    def refresh(self) -> None:
        state = packs.State()
        self.table.setRowCount(len(self.catalogue))
        installed_mb = 0.0
        for r, p in enumerate(self.catalogue):
            label = self._state_label(state, p)
            if state.is_current(p):
                installed_mb += p.size_mb
            lic = ("Usage perso — " if p.personal else "") + p.license
            values = (p.name, p.description, lic, _size(p.size_mb), label)
            for c, text in enumerate(values):
                it = QTableWidgetItem(text)
                it.setToolTip(f"{p.description}\nAuteur : {p.author}\nSource : {p.source_url}\nLicence : {p.license}" + (f"\nCrédit : {p.credit}" if p.credit else ""))
                it.setData(Qt.ItemDataRole.UserRole, p.id)
                self.table.setItem(r, c, it)
        total = sum(p.size_mb for p in self.catalogue)
        active = sum(p.size_mb for p in self.catalogue if not state.is_disabled(p))
        self.total.setText(
            f"{len(self.catalogue)} banques ({_size(total)}), {_size(active)} activées, dont {_size(installed_mb)} installés."
        )
        self.install_btn.setEnabled(not self.controller.busy)
        self.install_btn.setText("Installation en cours…" if self.controller.busy else "Installer maintenant")
        self._sync_buttons()

    def _selected(self) -> packs.Pack | None:
        rows = self.table.selectionModel().selectedRows()
        return self.catalogue[rows[0].row()] if rows else None

    def _sync_buttons(self) -> None:
        p = self._selected()
        self.toggle_btn.setEnabled(p is not None)
        self.remove_btn.setEnabled(p is not None and not self.controller.busy)
        if p is not None:
            self.toggle_btn.setText("Activer" if packs.State().is_disabled(p) else "Désactiver")

    def _toggle(self) -> None:
        p = self._selected()
        if p is None:
            return
        state = packs.State()
        state.set_disabled(p.id, not state.is_disabled(p))
        self.refresh()

    def _freesound_key(self) -> None:
        from sonotheque.library import freesound

        state = packs.State()
        box = QMessageBox(self)
        box.setWindowTitle("Clé Freesound")
        box.setText(
            "Freesound demande une clé gratuite liée à ton compte.\n\n"
            "1. Crée un compte sur freesound.org (ou connecte-toi).\n"
            "2. Demande une clé sur la page qui va s'ouvrir (nom : Sonothèque, usage : personnel).\n"
            "3. Copie la « Client secret/Api key » et colle-la à l'étape suivante."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        QDesktopServices.openUrl(QUrl(freesound.APPLY_URL))
        token, ok = QInputDialog.getText(self, "Clé Freesound", "Colle ta clé Freesound :", text=state.freesound_token)
        if not ok:
            return
        token = token.strip()
        if token and not freesound.check_token(token):
            QMessageBox.warning(self, "Clé Freesound", "Cette clé est refusée par Freesound. Vérifie-la et réessaie.")
            return
        state.set_freesound_token(token)
        self.refresh()
        if token:
            QMessageBox.information(self, "Clé Freesound", "Clé enregistrée. Les sons Freesound vont se télécharger.")
            self._install()

    def _remove(self) -> None:
        p = self._selected()
        if p is None:
            return
        answer = QMessageBox.question(
            self,
            "Supprimer la banque",
            f"Supprimer « {p.name} » du disque et de la bibliothèque ?\n"
            "Ses sons disparaîtront aussi des favoris et collections. Tu pourras la réactiver plus tard.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            packs.remove(p.id, self.conn)
            self.refresh()
            parent = self.parent()
            if parent is not None and hasattr(parent, "reload_library"):
                parent.reload_library()

    def _open_folder(self) -> None:
        folder = str(packs.banks_dir())
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", folder])  # noqa: S603, S607

    def _install(self) -> None:
        packs.resume()
        self.controller.start()
        self.refresh()
