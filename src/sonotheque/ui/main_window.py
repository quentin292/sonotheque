"""Fenêtre principale : disposition « Atelier » avec le constructeur de recherche à droite."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sonotheque import APP_NAME, updater
from sonotheque.audio.player import Player, PlayerUnavailable
from sonotheque.library import db, packs
from sonotheque.library.favorites import CollectionError, Collections, Favorites
from sonotheque.library.importer import import_folder
from sonotheque.search.criteria import SOUND_TYPES
from sonotheque.search.engine import load_profiles
from sonotheque.search.saved import SavedSearches, SavedSearchError
from sonotheque.search.scoring import rank
from sonotheque.ui.banks import BanksController, BanksDialog
from sonotheque.ui.builder import SearchBuilder
from sonotheque.ui.flow import FlowLayout
from sonotheque.ui.results import ResultRow, ResultsModel, ResultsView
from sonotheque.ui.theme import GOLD

# Éléments de la colonne de gauche : (genre, valeur)
NAV_ALL, NAV_FAV, NAV_COLLECTION, NAV_TYPE = "all", "fav", "collection", "type"


class ImportWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)

    def __init__(self, db_path: Path, folder: str) -> None:
        super().__init__()
        self.db_path, self.folder, self._stop = db_path, folder, False

    def run(self) -> None:
        conn = db.connect(self.db_path)  # connexion propre au fil d'import
        try:
            report = import_folder(conn, self.folder, progress=self.progress.emit, should_stop=lambda: self._stop)
        finally:
            conn.close()
        self.finished.emit(report)

    def stop(self) -> None:
        self._stop = True


class MainWindow(QMainWindow):
    def __init__(self, db_path: Path | None = None, auto_banks: bool | None = None) -> None:
        super().__init__()
        self.db_path = db_path or db.default_path()
        self.conn: sqlite3.Connection = db.connect(self.db_path)
        self.favorites = Favorites(self.conn)
        self.collections = Collections(self.conn)
        self.saved = SavedSearches(self.conn)
        self.player = Player()
        self.profiles = load_profiles(self.conn)
        self.paths = self._paths()
        self.nav = (NAV_ALL, None)
        self.current_saved_id: int | None = None
        self._import_thread: QThread | None = None

        self.version = updater.current_version()
        self.setWindowTitle(f"{APP_NAME} {self.version}")
        self.resize(1440, 900)

        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._build_header())
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(1)
        split.addWidget(self._build_sidebar())
        split.addWidget(self._build_center())
        split.addWidget(self._build_right())
        split.setSizes([230, 800, 420])
        split.setStretchFactor(1, 1)
        v.addWidget(split, 1)
        v.addWidget(self._build_player())
        self.setCentralWidget(root)
        self._build_menus()

        self._debounce = QTimer(self, singleShot=True, interval=120)
        self._debounce.timeout.connect(self.run_search)
        self.builder.changed.connect(self._debounce.start)

        self.refresh_sidebar()
        self.run_search()

        # Mises à jour automatiques (inchangé).
        self.restart_button = QPushButton("Redémarrer pour mettre à jour")
        self.restart_button.setVisible(False)
        self.restart_button.clicked.connect(updater.restart_to_apply)
        self.statusBar().addPermanentWidget(self.restart_button)
        self._manual = False
        self.updates = updater.UpdateController(self)
        self.updates.result.connect(self._on_update_result)
        self.updates.check()

        # Banques de sons intégrées : téléchargées et importées en arrière-plan.
        self.banks_label = QLabel(objectName="muted")
        self.banks_bar = QProgressBar(maximum=1000, textVisible=False)
        self.banks_bar.setFixedWidth(140)
        self.banks_label.hide()
        self.banks_bar.hide()
        self.statusBar().addPermanentWidget(self.banks_label)
        self.statusBar().addPermanentWidget(self.banks_bar)
        self.banks = BanksController(self.db_path, self)
        self.banks.progress.connect(self._on_banks_progress)
        self.banks.pack_done.connect(self._on_bank_done)
        self.banks.finished.connect(self._on_banks_finished)
        if auto_banks is None:
            auto_banks = db_path is None and packs.auto_enabled()
        if auto_banks:
            QTimer.singleShot(1500, self.banks.start)

    # ------------------------------------------------------------------ construction
    def _build_header(self) -> QWidget:
        bar = QFrame(objectName="header")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 8, 12, 8)
        h.addWidget(QLabel(APP_NAME, objectName="brand"))
        self.query = QLineEdit(placeholderText="Décris un son ou tape un nom (facultatif)…")
        self.query.setAccessibleName("Rechercher")
        self.query.returnPressed.connect(self.run_search)
        h.addWidget(self.query, 1)
        self.search_btn = QPushButton("Rechercher", objectName="primary")
        self.search_btn.clicked.connect(self.run_search)
        self.reset_btn = QPushButton("Réinitialiser")
        self.reset_btn.clicked.connect(self.reset_search)
        self.save_btn = QPushButton("Enregistrer cette recherche")
        self.save_btn.clicked.connect(self.save_search)
        self.saved_btn = QPushButton("Mes recherches ▾")
        self.saved_menu = QMenu(self)
        self.saved_menu.aboutToShow.connect(self._fill_saved_menu)
        self.saved_btn.setMenu(self.saved_menu)
        self.import_btn = QPushButton("Ajouter un dossier…")
        self.import_btn.clicked.connect(self.choose_import_folder)
        for b in (self.search_btn, self.reset_btn, self.save_btn, self.saved_btn, self.import_btn):
            h.addWidget(b)
        return bar

    def _build_sidebar(self) -> QWidget:
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setIndentation(12)
        self.tree.setMinimumWidth(200)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._sidebar_menu)
        self.tree.itemClicked.connect(self._on_nav)
        self.tree.setAcceptDrops(False)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        head.resizeSection(1, 40)
        return self.tree

    def _build_center(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.active_bar = QFrame(objectName="activeBar")
        self.active_layout = FlowLayout(self.active_bar)
        self.active_layout.setContentsMargins(12, 8, 12, 8)
        v.addWidget(self.active_bar)
        self.result_info = QLabel(objectName="muted")
        self.result_info.setContentsMargins(12, 6, 12, 6)
        v.addWidget(self.result_info)
        self.model = ResultsModel()
        self.table = ResultsView(self.model)
        self.table.play_requested.connect(self.play)
        self.table.favorite_clicked.connect(self.toggle_favorite)
        self.table.selectionModel().currentRowChanged.connect(lambda cur, _prev: self.show_inspector(cur))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._results_menu)
        v.addWidget(self.table, 1)
        self.empty_hint = QLabel(
            "Ta bibliothèque est vide.\nLes banques de sons intégrées se téléchargent en arrière-plan "
            "(Fichier › Banques de sons…).\nTu peux aussi cliquer sur « Ajouter un dossier… » pour importer tes sons.",
            alignment=Qt.AlignmentFlag.AlignCenter,
            objectName="muted",
        )
        v.addWidget(self.empty_hint)
        return w

    def _build_right(self) -> QWidget:
        self.tabs = QTabWidget()
        self.builder = SearchBuilder()
        self.tabs.addTab(self.builder, "Construire ma recherche")
        insp = QWidget()
        iv = QVBoxLayout(insp)
        iv.setContentsMargins(14, 12, 14, 12)
        self.insp_title = QLabel("Aucun son sélectionné", objectName="title", wordWrap=True)
        self.insp_meta = QLabel(objectName="muted", wordWrap=True)
        self.insp_traits = QLabel(wordWrap=True)
        self.insp_traits.setTextFormat(Qt.TextFormat.RichText)
        self.insp_why = QLabel(objectName="muted", wordWrap=True)
        self.insp_origin = QLabel(objectName="muted", wordWrap=True)
        self.insp_origin.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.insp_collections = QLabel(wordWrap=True)
        row = QHBoxLayout()
        self.insp_fav = QPushButton("☆ Favori")
        self.insp_fav.clicked.connect(lambda: self._current_row() and self.toggle_favorite(self._current_row()))
        self.insp_collect = QPushButton("Ajouter à une collection ▾")
        self.insp_collect_menu = QMenu(self)
        self.insp_collect_menu.aboutToShow.connect(lambda: self._fill_collection_menu(self.insp_collect_menu, self._selected_ids()))
        self.insp_collect.setMenu(self.insp_collect_menu)
        self.insp_folder = QPushButton("Ouvrir le dossier")
        self.insp_folder.clicked.connect(self.open_folder)
        row.addWidget(self.insp_collect, 1)
        row.addWidget(self.insp_folder)
        for w in (self.insp_title, self.insp_meta, self.insp_traits, self.insp_why, self.insp_origin, self.insp_collections):
            iv.addWidget(w)
        iv.addSpacing(6)
        iv.addWidget(self.insp_fav)
        iv.addLayout(row)
        iv.addStretch(1)
        self.tabs.addTab(insp, "Inspecteur du son")
        self._set_inspector_enabled(False)
        return self.tabs

    def _build_player(self) -> QWidget:
        bar = QFrame(objectName="playerBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 8, 12, 8)
        self.play_btn = QPushButton("▶  Écouter", objectName="primary")
        self.play_btn.clicked.connect(lambda: self._current_row() and self.play(self._current_row()))
        self.stop_btn = QPushButton("■  Stop")
        self.stop_btn.clicked.connect(self.stop)
        self.now_playing = QLabel("Rien en lecture", objectName="muted")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setTextVisible(False)
        self.progress.hide()
        self.progress_label = QLabel(objectName="muted")
        self.cancel_import_btn = QPushButton("Arrêter l'import")
        self.cancel_import_btn.hide()
        self.cancel_import_btn.clicked.connect(lambda: self._import_worker.stop())
        for w in (self.play_btn, self.stop_btn, self.now_playing):
            h.addWidget(w)
        h.addStretch(1)
        for w in (self.progress_label, self.progress, self.cancel_import_btn):
            h.addWidget(w)
        return bar

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&Fichier")
        file_menu.addAction("Ajouter un dossier de sons…", self.choose_import_folder)
        file_menu.addAction("Banques de sons…", self.show_banks)
        file_menu.addSeparator()
        file_menu.addAction("Quitter", self.close)
        help_menu = self.menuBar().addMenu("&Aide")
        self.check_action = help_menu.addAction("Rechercher des mises à jour", self._manual_check)
        help_menu.addAction(f"À propos de {APP_NAME}", self._about)
        space = QAction(self)
        space.setShortcut(QKeySequence(Qt.Key.Key_Space))
        space.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        space.triggered.connect(self._space)
        self.table.addAction(space)

    # ------------------------------------------------------------------ données
    def _paths(self) -> dict[int, tuple[str, str | None, float | None, str | None, str | None]]:
        rows = self.conn.execute("SELECT id, path, sound_type, duration_s, source, license FROM sounds")
        return {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in rows}

    def reload_library(self) -> None:
        self.profiles = load_profiles(self.conn)
        self.paths = self._paths()
        self.refresh_sidebar()
        self.run_search()

    # ------------------------------------------------------------------ navigation
    def refresh_sidebar(self) -> None:
        self.tree.clear()

        def item(parent, text, count, key, value=None, bold=False):
            it = QTreeWidgetItem(parent, [text, "" if count is None else str(count)])
            it.setData(0, Qt.ItemDataRole.UserRole, (key, value))
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight)
            it.setForeground(1, QColor("#7d878d"))
            if bold:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            return it

        fav = item(self.tree, "★  Favoris", self.favorites.count(), NAV_FAV, bold=True)
        fav.setForeground(0, QColor(GOLD))
        cols = QTreeWidgetItem(self.tree, ["COLLECTIONS", "＋"])
        cols.setData(0, Qt.ItemDataRole.UserRole, ("new_collection", None))
        cols.setToolTip(1, "Nouvelle collection")
        for c in self.collections.list():
            item(cols, c.name, c.count, NAV_COLLECTION, c.id)
        lib = QTreeWidgetItem(self.tree, ["BIBLIOTHÈQUE", ""])
        lib.setData(0, Qt.ItemDataRole.UserRole, (None, None))
        item(lib, "Tous les sons", len(self.profiles), NAV_ALL)
        counts: dict[str | None, int] = {}
        for p in self.profiles:
            counts[p.sound_type] = counts.get(p.sound_type, 0) + 1
        for t in SOUND_TYPES:
            if counts.get(t):
                item(lib, t, counts[t], NAV_TYPE, t)
        if counts.get(None):
            item(lib, "Non classés", counts[None], NAV_TYPE, None)
        self.tree.expandAll()
        # Resélectionne l'entrée courante
        it = self._find_nav_item(self.nav)
        if it is not None:
            self.tree.setCurrentItem(it)

    def _find_nav_item(self, nav):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            if it.data(0, Qt.ItemDataRole.UserRole) == nav:
                return it
            stack += [it.child(i) for i in range(it.childCount())]
        return None

    def _on_nav(self, it: QTreeWidgetItem, column: int) -> None:
        key, value = it.data(0, Qt.ItemDataRole.UserRole) or (None, None)
        if key == "new_collection":
            self.new_collection()
            return
        if key is None:
            return
        self.nav = (key, value)
        self.run_search()

    def _scope_ids(self) -> list[int] | None:
        key, value = self.nav
        if key == NAV_FAV:
            return self.favorites.ids()
        if key == NAV_COLLECTION:
            return self.collections.items(value)
        return None

    def _scope_label(self) -> str:
        key, value = self.nav
        if key == NAV_FAV:
            return "Favoris"
        if key == NAV_COLLECTION:
            return next((c.name for c in self.collections.list() if c.id == value), "Collection")
        if key == NAV_TYPE:
            return value or "Non classés"
        return "Tous les sons"

    # ------------------------------------------------------------------ recherche
    def run_search(self) -> None:
        c = self.builder.criteria
        c.text = self.query.text()
        scope = self._scope_ids()
        profiles = self.profiles
        if scope is not None:
            wanted = set(scope)
            profiles = [p for p in profiles if p.id in wanted]
        key, value = self.nav
        if key == NAV_TYPE:
            profiles = [p for p in profiles if p.sound_type == value]
        results = rank(profiles, c, limit=1000)
        if scope is not None and c.is_empty():  # favoris / collection : ordre d'ajout
            order = {sid: i for i, sid in enumerate(scope)}
            results.sort(key=lambda r: order.get(r.sound_id, 0))
        favs = self.favorites.marked(r.sound_id for r in results)
        names = {p.id: p.name for p in profiles}
        rows = []
        for r in results:
            path, stype, dur, _src, _lic = self.paths[r.sound_id]
            why = ""
            if r.matched:
                why = "Correspond : " + ", ".join(r.matched[:4])
            if r.unknown:
                why += ("\n" if why else "") + "Inconnu pour ce son : " + ", ".join(r.unknown[:4])
            rows.append(ResultRow(r.sound_id, names[r.sound_id], path, stype, dur, r.percent, r.label, why, r.sound_id in favs))
        self.model.set_rows(rows, show_score=not c.is_empty())
        self.last_results = {r.sound_id: r for r in results}
        self._refresh_active_bar()
        total = len(self.profiles)
        self.empty_hint.setVisible(total == 0)
        self.table.setVisible(total > 0)
        info = f"{len(rows)} résultat{'s' if len(rows) > 1 else ''} · {self._scope_label()}"
        if not c.is_empty():
            info += " · triés par pertinence"
        self.result_info.setText(info)

    def _refresh_active_bar(self) -> None:
        self.active_layout.clear()
        labels = [lab for lab in self.builder.criteria.active_labels() if not lab.startswith("« ")]
        title = QLabel(f"Critères actifs ({len(labels)}) :" if labels else "Aucun critère : utilise le panneau de droite pour construire ta recherche.", objectName="muted")
        self.active_layout.addWidget(title)
        for lab in labels:
            b = QPushButton(f"{lab}  ✕", objectName="activeChip")
            b.setToolTip("Retirer ce critère")
            b.clicked.connect(lambda _=False, lab=lab: self.builder.remove_label(lab))
            self.active_layout.addWidget(b)
        self.active_bar.updateGeometry()

    def reset_search(self) -> None:
        from sonotheque.search.criteria import SearchCriteria

        self.query.clear()
        self.current_saved_id = None
        self.builder.set_criteria(SearchCriteria())
        self.run_search()

    # ------------------------------------------------------------------ recherches enregistrées
    def save_search(self) -> None:
        name, ok = QInputDialog.getText(self, "Enregistrer cette recherche", "Nom de la recherche :")
        if not ok:
            return
        c = self.builder.criteria
        c.text = self.query.text()
        try:
            self.current_saved_id = self.saved.save(name, c)
            self.statusBar().showMessage(f"Recherche « {name.strip()} » enregistrée.", 5000)
        except SavedSearchError as exc:
            QMessageBox.warning(self, "Enregistrer cette recherche", str(exc))

    def load_saved(self, search_id: int) -> None:
        s = self.saved.get(search_id)
        self.current_saved_id = s.id
        self.query.setText(s.criteria.text)
        self.builder.set_criteria(s.criteria)
        self.tabs.setCurrentIndex(0)
        self.run_search()
        self.statusBar().showMessage(f"Recherche « {s.name} » chargée.", 5000)

    def _fill_saved_menu(self) -> None:
        m = self.saved_menu
        m.clear()
        searches = self.saved.list()
        if not searches:
            a = m.addAction("Aucune recherche enregistrée")
            a.setEnabled(False)
        for s in searches:
            sub = m.addMenu(s.name)
            sub.addAction("Charger", lambda sid=s.id: self.load_saved(sid))
            sub.addAction("Remplacer par les critères actuels", lambda sid=s.id: self._update_saved(sid))
            sub.addAction("Renommer…", lambda sid=s.id, n=s.name: self._rename_saved(sid, n))
            sub.addAction("Supprimer", lambda sid=s.id, n=s.name: self._delete_saved(sid, n))

    def _update_saved(self, sid: int) -> None:
        c = self.builder.criteria
        c.text = self.query.text()
        self.saved.update(sid, c)
        self.statusBar().showMessage("Recherche mise à jour.", 4000)

    def _rename_saved(self, sid: int, old: str) -> None:
        name, ok = QInputDialog.getText(self, "Renommer la recherche", "Nouveau nom :", text=old)
        if ok:
            try:
                self.saved.rename(sid, name)
            except SavedSearchError as exc:
                QMessageBox.warning(self, "Renommer", str(exc))

    def _delete_saved(self, sid: int, name: str) -> None:
        if QMessageBox.question(self, "Supprimer", f"Supprimer la recherche « {name} » ?") == QMessageBox.StandardButton.Yes:
            self.saved.delete(sid)

    # ------------------------------------------------------------------ favoris et collections
    def _selected_ids(self) -> list[int]:
        rows = self.table.selected_rows()
        if not rows and self._current_row():
            rows = [self._current_row()]
        return [r.sound_id for r in rows]

    def toggle_favorite(self, row: ResultRow) -> None:
        on = self.favorites.toggle(row.sound_id)
        self.model.set_favorite({row.sound_id}, on)
        self._after_favorites_change()

    def set_favorites(self, ids: list[int], on: bool) -> None:
        if on:
            for i in ids:
                self.favorites.add(i)
        else:
            self.favorites.remove(ids)
        self.model.set_favorite(set(ids), on)
        self._after_favorites_change()

    def _after_favorites_change(self) -> None:
        self.refresh_sidebar()
        if self.nav[0] == NAV_FAV:
            self.run_search()
        self.show_inspector(self.table.currentIndex())

    def new_collection(self, add_ids: list[int] | None = None) -> int | None:
        name, ok = QInputDialog.getText(self, "Nouvelle collection", "Nom de la collection :")
        if not ok:
            return None
        try:
            cid = self.collections.create(name)
        except CollectionError as exc:
            QMessageBox.warning(self, "Nouvelle collection", str(exc))
            return None
        if add_ids:
            self.collections.add(cid, add_ids)
        self.refresh_sidebar()
        return cid

    def _fill_collection_menu(self, menu: QMenu, ids: list[int]) -> None:
        menu.clear()
        for c in self.collections.list():
            menu.addAction(c.name, lambda cid=c.id: self._add_to_collection(cid, ids))
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction("Nouvelle collection…", lambda: self.new_collection(ids))

    def _add_to_collection(self, cid: int, ids: list[int]) -> None:
        if ids:
            self.collections.add(cid, ids)
            self.refresh_sidebar()
            self.show_inspector(self.table.currentIndex())

    def _results_menu(self, pos) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        m = QMenu(self)
        n = len(ids)
        suffix = f" ({n} sons)" if n > 1 else ""
        m.addAction("▶  Écouter", lambda: self._current_row() and self.play(self._current_row()))
        m.addAction("★  Ajouter aux favoris" + suffix, lambda: self.set_favorites(ids, True))
        m.addAction("☆  Retirer des favoris" + suffix, lambda: self.set_favorites(ids, False))
        self._fill_collection_menu(m.addMenu("Ajouter à une collection" + suffix), ids)
        if self.nav[0] == NAV_COLLECTION:
            m.addAction("Retirer de cette collection" + suffix, lambda: self._remove_from_collection(ids))
        m.addSeparator()
        m.addAction("Ouvrir le dossier", self.open_folder)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _remove_from_collection(self, ids: list[int]) -> None:
        self.collections.remove(self.nav[1], ids)
        self.refresh_sidebar()
        self.run_search()

    def _sidebar_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None:
            return
        key, value = it.data(0, Qt.ItemDataRole.UserRole) or (None, None)
        m = QMenu(self)
        if key == "new_collection":
            m.addAction("Nouvelle collection…", self.new_collection)
        elif key == NAV_COLLECTION:
            m.addAction("Renommer…", lambda: self._rename_collection(value, it.text(0)))
            m.addAction("Supprimer la collection", lambda: self._delete_collection(value, it.text(0)))
        elif key == NAV_FAV:
            m.addAction("Vider les favoris…", self._clear_favorites)
        else:
            return
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _rename_collection(self, cid: int, old: str) -> None:
        name, ok = QInputDialog.getText(self, "Renommer la collection", "Nouveau nom :", text=old)
        if ok:
            try:
                self.collections.rename(cid, name)
            except CollectionError as exc:
                QMessageBox.warning(self, "Renommer", str(exc))
            self.refresh_sidebar()

    def _delete_collection(self, cid: int, name: str) -> None:
        msg = f"Supprimer la collection « {name} » ?\nLes sons eux-mêmes ne sont pas supprimés."
        if QMessageBox.question(self, "Supprimer", msg) == QMessageBox.StandardButton.Yes:
            self.collections.delete(cid)
            if self.nav == (NAV_COLLECTION, cid):
                self.nav = (NAV_ALL, None)
            self.refresh_sidebar()
            self.run_search()

    def _clear_favorites(self) -> None:
        n = self.favorites.count()
        if n and QMessageBox.question(self, "Favoris", f"Retirer les {n} sons des favoris ?") == QMessageBox.StandardButton.Yes:
            self.set_favorites(self.favorites.ids(), False)

    # ------------------------------------------------------------------ inspecteur
    def _current_row(self) -> ResultRow | None:
        idx = self.table.currentIndex()
        return idx.data(Qt.ItemDataRole.UserRole) if idx.isValid() else None

    def _set_inspector_enabled(self, on: bool) -> None:
        for b in (self.insp_fav, self.insp_collect, self.insp_folder):
            b.setEnabled(on)

    def show_inspector(self, index) -> None:
        row = index.data(Qt.ItemDataRole.UserRole) if index is not None and index.isValid() else None
        if row is None:
            self.insp_title.setText("Aucun son sélectionné")
            for lab in (self.insp_meta, self.insp_traits, self.insp_why, self.insp_origin, self.insp_collections):
                lab.clear()
            self._set_inspector_enabled(False)
            return
        self._set_inspector_enabled(True)
        profile = next(p for p in self.profiles if p.id == row.sound_id)
        path, stype, dur, src, lic = self.paths[row.sound_id]
        meta = [stype or "Type inconnu"]
        if dur is not None:
            meta.append(f"{dur:.2f} s")
        for v in (profile.bpm and f"{profile.bpm:g} BPM", profile.evolution, profile.freq_band, profile.audio_format and profile.audio_format.upper()):
            if v:
                meta.append(v)
        self.insp_title.setText(row.name)
        self.insp_meta.setText(" · ".join(meta))
        if profile.traits:
            lines = []
            for trait, (value, conf) in sorted(profile.traits.items()):
                margin = round(2 * (1 - conf))
                lines.append(f"{trait} : <b>{value:.0f}</b>" + (f" ±{margin}" if margin else ""))
            self.insp_traits.setText("<br>".join(lines) + "<br><span style='color:#9ba5ab'>Estimations automatiques (± = incertitude).</span>")
        else:
            self.insp_traits.setText("<span style='color:#9ba5ab'>Caractéristiques pas encore estimées.</span>")
        self.insp_why.setText(row.why)
        genres = ", ".join(sorted(profile.genres)) or "—"
        self.insp_origin.setText(f"Genres : {genres}\nSource : {src or '—'}\nLicence : {lic or 'Droits non vérifiés'}\nFichier : {path}")
        cols = [c.name for c in self.collections.of_sound(row.sound_id)]
        self.insp_collections.setText("Collections : " + (", ".join(cols) if cols else "aucune"))
        fav = self.favorites.contains(row.sound_id)
        self.insp_fav.setText("★ Retirer des favoris" if fav else "☆ Ajouter aux favoris")

    def open_folder(self) -> None:
        row = self._current_row()
        if row is None:
            return
        path = os.path.normpath(row.path)
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", path])  # noqa: S603, S607
        else:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    # ------------------------------------------------------------------ lecture
    def play(self, row: ResultRow) -> None:
        if self.model.playing_id == row.sound_id:
            self.stop()
            return
        try:
            duration = self.player.play(row.path)
        except PlayerUnavailable as exc:
            QMessageBox.warning(self, "Lecture", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 — fichier déplacé, illisible…
            QMessageBox.warning(self, "Lecture", f"Impossible de lire ce fichier :\n{row.path}\n\n{exc}")
            return
        self.model.set_playing(row.sound_id)
        self.now_playing.setText(f"En lecture : {row.name} · {duration:.2f} s")
        QTimer.singleShot(int(duration * 1000) + 100, lambda sid=row.sound_id: self._finished(sid))

    def _finished(self, sid: int) -> None:
        if self.model.playing_id == sid:
            self.model.set_playing(None)
            self.now_playing.setText("Rien en lecture")

    def stop(self) -> None:
        self.player.stop()
        self.model.set_playing(None)
        self.now_playing.setText("Rien en lecture")

    def _space(self) -> None:
        row = self._current_row()
        if row is not None:
            self.play(row)

    # ------------------------------------------------------------------ import
    def choose_import_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choisir un dossier de sons")
        if folder:
            self.start_import(folder)

    def start_import(self, folder: str) -> None:
        if self._import_thread is not None:
            return
        self.import_btn.setEnabled(False)
        self.progress.show()
        self.cancel_import_btn.show()
        self._import_thread = QThread()
        self._import_worker = ImportWorker(self.db_path, folder)
        self._import_worker.moveToThread(self._import_thread)
        self._import_thread.started.connect(self._import_worker.run)
        self._import_worker.progress.connect(self._on_import_progress)
        self._import_worker.finished.connect(self._on_import_done)
        self._import_thread.start()

    def _on_import_progress(self, i: int, n: int, name: str) -> None:
        self.progress.setMaximum(n)
        self.progress.setValue(i)
        self.progress_label.setText(f"Import {i}/{n} : {name}")

    def _on_import_done(self, report) -> None:
        self._import_thread.quit()
        self._import_thread.wait()
        self._import_thread = None
        self.import_btn.setEnabled(True)
        self.progress.hide()
        self.cancel_import_btn.hide()
        self.progress_label.clear()
        msg = f"Import terminé : {report.added} ajoutés, {report.updated} mis à jour"
        if report.failed:
            msg += f", {report.failed} illisibles"
        self.statusBar().showMessage(msg + ".", 10000)
        self.reload_library()

    # ------------------------------------------------------------------ banques de sons
    def show_banks(self) -> None:
        BanksDialog(self.banks, self.conn, self).exec()

    def _on_banks_progress(self, text: str, fraction: float) -> None:
        self.banks_label.setText(text)
        self.banks_bar.setValue(int(fraction * 1000))
        self.banks_label.show()
        self.banks_bar.show()

    def _on_bank_done(self, name: str, count: int) -> None:
        self.statusBar().showMessage(f"Banque « {name} » ajoutée : {count} sons.", 8000)
        self.reload_library()

    def _on_banks_finished(self, errors) -> None:
        self.banks_label.hide()
        self.banks_bar.hide()
        if errors:
            names = ", ".join(name for name, _ in errors[:3]) + ("…" if len(errors) > 3 else "")
            self.statusBar().showMessage(
                f"{len(errors)} banque(s) non installée(s) ({names}). Nouvel essai au prochain démarrage.", 15000
            )

    # ------------------------------------------------------------------ mises à jour
    def _manual_check(self) -> None:
        self._manual = True
        self.statusBar().showMessage("Recherche de mises à jour…")
        self.updates.check()

    def _on_update_result(self, res: updater.UpdateResult) -> None:
        manual, self._manual = self._manual, False
        if res.state is updater.UpdateState.READY:
            self.statusBar().showMessage(f"La version {res.version} est prête. Elle sera installée au prochain démarrage.")
            self.restart_button.setVisible(True)
        else:
            self.statusBar().showMessage(res.message, 8000)
        if manual and res.state is not updater.UpdateState.READY:
            QMessageBox.information(self, "Mises à jour", res.message)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            f"À propos de {APP_NAME}",
            f"<b>{APP_NAME}</b> {self.version}<br>Moteur de recherche intelligent de sons, instruments et FX.<br>"
            "Mises à jour automatiques depuis GitHub.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._import_thread is not None:
            self._import_worker.stop()
            self._import_thread.quit()
            self._import_thread.wait(10_000)
        self.player.stop()
        self.banks.shutdown()
        self.updates.shutdown()
        self.conn.close()
        super().closeEvent(event)
