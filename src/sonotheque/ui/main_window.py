"""Fenêtre principale : disposition « Atelier » avec le constructeur de recherche à droite."""

from __future__ import annotations

import html
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QFile, QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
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
from sonotheque.library import curation, db, packs
from sonotheque.library.favorites import CollectionError, Collections, Favorites
from sonotheque.library.importer import import_folder
from sonotheque.library.taxonomy import FAMILY_OF, is_melodic
from sonotheque.search.categories import CATEGORY_TREE, expand, with_parents
from sonotheque.search.engine import load_profiles
from sonotheque.search.saved import SavedSearches, SavedSearchError
from sonotheque.search.similar import SimilarityIndex, find_similar
from sonotheque.search.scoring import SoundProfile, rank, sound_categories
from sonotheque.ui.ai import AnalysisController, ai_enabled, set_ai_enabled
from sonotheque.ui.banks import BanksController, BanksDialog
from sonotheque.ui.builder import SearchBuilder
from sonotheque.ui.category_dialog import CategoryDialog
from sonotheque.ui.waveform import WaveformWidget
from sonotheque.ui.fl import FlDragButton, copy_files, fl_target
from sonotheque.ui.flow import FlowLayout
from sonotheque.ui.keyboard import KeyboardPanel, KeyFilter
from sonotheque.ui.results import ResultRow, ResultsModel, ResultsView
from sonotheque.ui import settings as prefs
from sonotheque.ui import theme
from sonotheque.ui.theme import GOLD

# Éléments de la colonne de gauche : (genre, valeur)
NAV_ALL, NAV_FAV, NAV_COLLECTION, NAV_TYPE, NAV_REMOVED = "all", "fav", "collection", "type", "removed"
NAV_SIMILAR = "similar"
ORIGIN_LABELS = {"nom": "d'après le nom", "ia": "IA", "utilisateur": "choisi par toi"}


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
    def __init__(self, db_path: Path | None = None, auto_banks: bool | None = None, auto_ai: bool | None = None) -> None:
        super().__init__()
        app = QApplication.instance()
        if not app.organizationName():  # réglages (QSettings) rangés au même endroit partout
            app.setOrganizationName(APP_NAME)
            app.setApplicationName(APP_NAME)
        self.db_path = db_path or db.default_path()
        self.conn: sqlite3.Connection = db.connect(self.db_path)
        self.favorites = Favorites(self.conn)
        self.collections = Collections(self.conn)
        self.saved = SavedSearches(self.conn)
        self.player = Player()
        self._load_profiles()
        self.paths = self._paths()
        self.nav = (NAV_ALL, None)
        self.current_saved_id: int | None = None
        self._similar_method = ""
        self._import_thread: QThread | None = None

        self.version = updater.current_version()
        self.setWindowTitle(f"{APP_NAME} {self.version}")
        self.resize(1440, 900)
        self._restore_window_size()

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

        # Clavier PC (A = Do, Z = Ré…) : le son sélectionné devient l'instrument.
        self.key_filter = KeyFilter(self.keys)
        QApplication.instance().installEventFilter(self.key_filter)
        self.keys.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.keys.toggle.toggled.connect(lambda on: on and self._load_instrument())
        self._instrument_timer = QTimer(self, singleShot=True, interval=150)
        self._instrument_timer.timeout.connect(self._load_instrument)
        self.keys.midi_opened.connect(self._load_instrument)
        QApplication.instance().applicationStateChanged.connect(self._on_app_state)

        self.refresh_sidebar()
        self.run_search()

        # Mises à jour automatiques (inchangé).
        self.restart_button = QPushButton("Redémarrer pour mettre à jour")
        self.restart_button.setVisible(False)
        self.restart_button.clicked.connect(updater.restart_to_apply)
        self.statusBar().addPermanentWidget(self.restart_button)
        self.undo_btn = QPushButton()
        self.undo_btn.hide()
        self.undo_btn.clicked.connect(self._undo_remove)
        self.statusBar().addWidget(self.undo_btn)
        self._undo_timer = QTimer(self, singleShot=True, interval=10_000)
        self._undo_timer.timeout.connect(self.undo_btn.hide)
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

        # Analyse IA : reconnaît le type de chaque son (Kick, 808, Pad…) en arrière-plan.
        self.ai_label = QLabel(objectName="muted")
        self.ai_bar = QProgressBar(maximum=1000, textVisible=False)
        self.ai_bar.setFixedWidth(140)
        self.ai_label.hide()
        self.ai_bar.hide()
        self.statusBar().addPermanentWidget(self.ai_label)
        self.statusBar().addPermanentWidget(self.ai_bar)
        self.ai = AnalysisController(self.db_path, self)
        self.ai.progress.connect(self._on_ai_progress)
        self.ai.finished.connect(self._on_ai_finished)
        self.auto_ai = (db_path is None) if auto_ai is None else auto_ai
        self.ai_action.blockSignals(True)
        self.ai_action.setChecked(ai_enabled())
        self.ai_action.blockSignals(False)
        if self.auto_ai and ai_enabled():
            QTimer.singleShot(4000, self.ai.start)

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
        self.settings_btn = QPushButton("⚙  Paramètres")
        self.settings_btn.setToolTip("Paramètres : taille de la fenêtre, couleur, écoute, sons stockés")
        self.settings_btn.setAccessibleName("Paramètres")
        self.settings_btn.clicked.connect(self.show_settings)
        for b in (self.search_btn, self.reset_btn, self.save_btn, self.saved_btn, self.import_btn, self.settings_btn):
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
        self.table.remove_clicked.connect(self._remove_clicked)
        self.table.fl_clicked.connect(self._fl_clicked)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_changed)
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
        self.fl_button = FlDragButton()
        self.fl_button.copied.connect(lambda p: self._fl_copied([p]))
        self.fl_file = QLabel(objectName="muted", wordWrap=True)
        self.waveform = WaveformWidget()
        self.waveform.clicked.connect(lambda: self._current_row() and self.play(self._current_row()))
        self.insp_similar = QPushButton("≈ Sons similaires", objectName="primary")
        self.insp_similar.setToolTip("Affiche les sons de la bibliothèque qui ressemblent à celui-ci")
        self.insp_similar.clicked.connect(self.find_similar_to_current)
        self.insp_export = QPushButton("Exporter l'instrument…")
        self.insp_export.setToolTip("Copie le son ou l'instrument (SF2, SFZ avec ses échantillons) dans un dossier")
        self.insp_export.clicked.connect(lambda: self.export_sounds(self._selected_ids()))
        self.insp_cats = QPushButton("Modifier les catégories…")
        self.insp_cats.clicked.connect(lambda: self.edit_categories(self._selected_ids()))
        row.addWidget(self.insp_collect, 1)
        row.addWidget(self.insp_folder)
        iv.addWidget(self.insp_title)
        iv.addWidget(self.fl_button)
        iv.addWidget(self.fl_file)
        iv.addWidget(self.waveform)
        for w in (self.insp_meta, self.insp_traits, self.insp_why, self.insp_origin, self.insp_collections):
            iv.addWidget(w)
        iv.addSpacing(6)
        row0 = QHBoxLayout()
        row0.addWidget(self.insp_similar, 1)
        row0.addWidget(self.insp_fav, 1)
        iv.addLayout(row0)
        iv.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(self.insp_export, 1)
        row2.addWidget(self.insp_cats, 1)
        iv.addLayout(row2)
        iv.addStretch(1)
        self.tabs.addTab(insp, "Inspecteur du son")
        self._waveform_pending: str | None = None
        self.tabs.currentChanged.connect(self._on_tab)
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
        outer = QFrame(objectName="playerBar")
        v = QVBoxLayout(outer)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar.setObjectName("")
        v.addWidget(bar)
        self.keys = KeyboardPanel()
        self.keys.layout().setContentsMargins(12, 0, 12, 8)
        v.addWidget(self.keys)
        return outer

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&Fichier")
        file_menu.addAction("Ajouter un dossier de sons…", self.choose_import_folder)
        file_menu.addAction("Banques de sons…", self.show_banks)
        file_menu.addSeparator()
        file_menu.addAction("Quitter", self.close)
        tools = self.menuBar().addMenu("&Outils")
        self.ai_action = tools.addAction("Reconnaissance automatique des sons (IA)")
        self.ai_action.setCheckable(True)
        self.ai_action.toggled.connect(self._toggle_ai)
        tools.addAction("Relancer l'analyse IA maintenant", self._run_ai_now)
        tools.addSeparator()
        tools.addAction("Voir les sons retirés", lambda: self._go((NAV_REMOVED, None)))
        tools.addSeparator()
        settings_action = tools.addAction("Paramètres…", self.show_settings)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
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

    @property
    def similarity(self) -> SimilarityIndex:
        if self._similarity is None:
            self._similarity = SimilarityIndex.from_conn(self.conn)
        return self._similarity

    def _load_profiles(self) -> None:
        self._similarity: SimilarityIndex | None = None
        self.profiles: list[SoundProfile] = load_profiles(self.conn)
        self.removed_profiles: list[SoundProfile] = load_profiles(self.conn, removed=True)
        self._index_profiles()

    def _index_profiles(self) -> None:
        self.by_id = {p.id: p for p in self.profiles}
        self.by_id.update({p.id: p for p in self.removed_profiles})

    def reload_library(self) -> None:
        self._load_profiles()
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
        if self.nav[0] == NAV_SIMILAR and self.nav[1] in self.by_id:
            sim = item(lib, f"≈ Semblables à « {self.by_id[self.nav[1]].name} »", None, NAV_SIMILAR, self.nav[1])
            sim.setForeground(0, QColor(theme.ACCENT))
            sim.setToolTip(0, sim.text(0))
        counts: dict[str | None, int] = {}
        for p in self.profiles:
            cats = with_parents(sound_categories(p)) or {None}
            for c in cats:
                counts[c] = counts.get(c, 0) + 1
        for parent, children in CATEGORY_TREE.items():
            if not counts.get(parent):
                continue
            node = item(lib, parent, counts[parent], NAV_TYPE, parent)
            for child in children:
                if counts.get(child):
                    item(node, child, counts[child], NAV_TYPE, child)
            node.setExpanded(self.nav[0] == NAV_TYPE and self.nav[1] in (parent, *children))
        if counts.get(None):
            item(lib, "Non classés", counts[None], NAV_TYPE, None)
        removed = item(lib, "Sons retirés", len(self.removed_profiles), NAV_REMOVED)
        removed.setForeground(0, QColor("#9ba5ab"))
        removed.setToolTip(0, "Sons que tu as retirés : clic droit ou ↺ pour les restaurer")
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(True)
        lib.setExpanded(True)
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
        self._go((key, value))

    def _go(self, nav) -> None:
        self.nav = nav
        it = self._find_nav_item(nav)
        if it is not None:
            self.tree.setCurrentItem(it)
            if it.childCount():
                it.setExpanded(True)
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
        if key == NAV_REMOVED:
            return "Sons retirés"
        if key == NAV_SIMILAR:
            ref = self.by_id.get(value)
            return f"semblables à « {ref.name} »" if ref else "Sons similaires"
        return "Tous les sons"

    # ------------------------------------------------------------------ recherche
    def run_search(self) -> None:
        c = self.builder.criteria
        c.text = self.query.text()
        scope = self._scope_ids()
        key, value = self.nav
        profiles = self.removed_profiles if key == NAV_REMOVED else self.profiles
        if scope is not None:
            wanted = set(scope)
            profiles = [p for p in profiles if p.id in wanted]
        if key == NAV_TYPE:
            if value is None:
                profiles = [p for p in profiles if not sound_categories(p)]
            else:
                cats = expand({value})
                profiles = [p for p in profiles if sound_categories(p) & cats]
        similar: dict[int, float] | None = None
        if key == NAV_SIMILAR and value in self.by_id:
            similar, method = find_similar(self.by_id[value], profiles, self.similarity)
            self._similar_method = method
        results = rank(profiles, c, limit=None if similar is not None else 1000)
        if similar is not None:
            # Ressemblance d'abord ; les critères éventuels filtrent et départagent.
            for r in results:
                sim = similar.get(r.sound_id, 0.0)
                r.score = sim if c.is_empty() else 0.7 * sim + 0.3 * r.score
            results = [r for r in results if r.sound_id in similar]
            results.sort(key=lambda r: -r.score)
            results = results[:300]
        if scope is not None and c.is_empty():  # favoris / collection : ordre d'ajout
            order = {sid: i for i, sid in enumerate(scope)}
            results.sort(key=lambda r: order.get(r.sound_id, 0))
        favs = self.favorites.marked(r.sound_id for r in results)
        names = {p.id: p.name for p in profiles}
        rows = []
        for r in results:
            path, _stype, dur, _src, _lic = self.paths[r.sound_id]
            stype = _display_type(self.by_id[r.sound_id], value if key == NAV_TYPE else None)
            why = ""
            if similar is not None:
                how = "écoute par l'IA" if self._similar_method == "ia" else "caractéristiques estimées"
                why = f"Ressemblance avec « {self.by_id[value].name} » ({how})"
            if r.matched:
                why = "Correspond : " + ", ".join(r.matched[:4])
            if r.unknown:
                why += ("\n" if why else "") + "Inconnu pour ce son : " + ", ".join(r.unknown[:4])
            rows.append(ResultRow(r.sound_id, names[r.sound_id], path, stype, dur, r.percent, r.label, why, r.sound_id in favs))
        self.model.score_header = "Ressemblance" if similar is not None else "Pertinence"
        self.model.set_rows(rows, show_score=similar is not None or not c.is_empty(), removed_view=key == NAV_REMOVED)
        self.last_results = {r.sound_id: r for r in results}
        self._refresh_active_bar()
        total = len(self.profiles) + len(self.removed_profiles)
        self.empty_hint.setVisible(total == 0)
        self.table.setVisible(total > 0)
        info = f"{len(rows)} résultat{'s' if len(rows) > 1 else ''} · {self._scope_label()}"
        if similar is not None:
            info += " · du plus ressemblant au moins ressemblant"
        elif not c.is_empty():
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
        m.addAction("≈  Trouver des sons similaires", self.find_similar_to_current)
        m.addAction("Exporter l'instrument…" + suffix, lambda: self.export_sounds(ids))
        m.addAction("Modifier les catégories…" + suffix, lambda: self.edit_categories(ids))
        m.addSeparator()
        m.addAction("★  Ajouter aux favoris" + suffix, lambda: self.set_favorites(ids, True))
        m.addAction("☆  Retirer des favoris" + suffix, lambda: self.set_favorites(ids, False))
        self._fill_collection_menu(m.addMenu("Ajouter à une collection" + suffix), ids)
        if self.nav[0] == NAV_COLLECTION:
            m.addAction("Retirer de cette collection" + suffix, lambda: self._remove_from_collection(ids))
        m.addSeparator()
        if self.nav[0] == NAV_REMOVED:
            m.addAction("↺  Restaurer dans la bibliothèque" + suffix, lambda: self.restore_sounds(ids))
        else:
            m.addAction("✕  Retirer de la bibliothèque" + suffix, lambda: self.remove_sounds(ids))
        m.addAction("Supprimer le fichier (Corbeille)…" + suffix, lambda: self.trash_sounds(ids))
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
        elif key == NAV_REMOVED and self.removed_profiles:
            m.addAction("Tout restaurer", lambda: self.restore_sounds([p.id for p in self.removed_profiles]))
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
    def _on_tab(self, index: int) -> None:
        if index == 1 and self._waveform_pending:
            self.waveform.set_path(self._waveform_pending)
            self._waveform_pending = None

    def _current_row(self) -> ResultRow | None:
        idx = self.table.currentIndex()
        return idx.data(Qt.ItemDataRole.UserRole) if idx.isValid() else None

    def _set_inspector_enabled(self, on: bool) -> None:
        for b in (self.insp_fav, self.insp_collect, self.insp_folder, self.insp_similar, self.insp_export, self.insp_cats):
            b.setEnabled(on)

    def show_inspector(self, index) -> None:
        row = index.data(Qt.ItemDataRole.UserRole) if index is not None and index.isValid() else None
        if row is None:
            self.insp_title.setText("Aucun son sélectionné")
            for lab in (self.insp_meta, self.insp_traits, self.insp_why, self.insp_origin, self.insp_collections):
                lab.clear()
            self.waveform.set_path(None)
            self.fl_button.set_path(None)
            self.fl_file.clear()
            self._set_inspector_enabled(False)
            return
        self._set_inspector_enabled(True)
        profile = self.by_id[row.sound_id]
        path, _stype, dur, src, lic = self.paths[row.sound_id]
        meta = []
        if dur is not None:
            meta.append(f"{dur:.2f} s")
        for v in (profile.bpm and f"{profile.bpm:g} BPM", profile.musical_key, profile.audio_format and profile.audio_format.upper()):
            if v:
                meta.append(v)
        self.insp_title.setText(row.name)
        self.fl_button.set_path(path)
        self.fl_file.setText(f"Fichier à transférer : <b>{html.escape(Path(path).name)}</b> · s'ouvre dans {fl_target(path)}")
        if self.tabs.currentIndex() == 1:
            self.waveform.set_path(path)
        else:  # dessinée seulement quand l'inspecteur est affiché
            self._waveform_pending = path
        cats = self._categories_text(row.sound_id)
        self.insp_meta.setText(("Catégories : " + cats + "\n" if cats else "Catégorie inconnue\n") + " · ".join(meta))
        self.insp_traits.setText(self._technical_text(row.sound_id))
        self.insp_why.setText(row.why)
        self.insp_origin.setText(f"Source : {src or '—'}\nLicence : {lic or 'Droits non vérifiés'}\nFichier : {path}")
        cols = [c.name for c in self.collections.of_sound(row.sound_id)]
        self.insp_collections.setText("Collections : " + (", ".join(cols) if cols else "aucune"))
        fav = self.favorites.contains(row.sound_id)
        self.insp_fav.setText("★ Retirer des favoris" if fav else "☆ Ajouter aux favoris")

    def _categories_text(self, sound_id: int) -> str:
        rows = self.conn.execute(
            "SELECT category, origin, confidence FROM sound_categories WHERE sound_id = ? ORDER BY confidence DESC", (sound_id,)
        ).fetchall()
        parts, seen = [], set()
        for cat, origin, conf in rows:
            if cat in seen:
                continue
            seen.add(cat)
            label = ORIGIN_LABELS.get(origin, origin)
            if origin == "ia":
                label += f" {conf * 100:.0f} %"
            parts.append(f"{cat} ({label})")
        return ", ".join(parts)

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
            duration = self.player.play(row.path, tune_to=60 if self._is_melodic(row.sound_id) else None)
        except PlayerUnavailable as exc:
            QMessageBox.warning(self, "Lecture", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 — fichier déplacé, illisible…
            QMessageBox.warning(self, "Lecture", f"Impossible de lire ce fichier :\n{row.path}\n\n{exc}")
            return
        self.model.set_playing(row.sound_id)
        cur = self._current_row()
        if cur is not None and cur.sound_id == row.sound_id:
            self.waveform.start_playhead(duration)
        self.now_playing.setText(f"En lecture : {row.name} · {duration:.2f} s")
        QTimer.singleShot(int(duration * 1000) + 100, lambda sid=row.sound_id: self._finished(sid))

    def _finished(self, sid: int) -> None:
        if self.model.playing_id == sid:
            self.model.set_playing(None)
            self.now_playing.setText("Rien en lecture")

    def stop(self) -> None:
        self.waveform.stop_playhead()
        self.player.stop()
        self.model.set_playing(None)
        self.now_playing.setText("Rien en lecture")

    def _space(self) -> None:
        row = self._current_row()
        if row is not None:
            self.play(row)

    # ------------------------------------------------------------------ similaires, export, catégories
    def find_similar_to_current(self) -> None:
        row = self._current_row()
        if row is None:
            return
        self._go((NAV_SIMILAR, row.sound_id))
        self.refresh_sidebar()
        if self.model.rows:
            self.table.selectRow(0)
        if self._similar_method != "ia":
            self.statusBar().showMessage(
                "Ressemblance estimée avec les caractéristiques : elle sera plus fine une fois l'analyse IA terminée.", 8000
            )

    def export_sounds(self, ids: list[int]) -> None:
        from sonotheque.library.export import export_instrument

        ids = [i for i in ids if i in self.paths]
        if not ids:
            return
        last = QSettings().value("export/dossier", str(Path.home()), type=str)
        folder = QFileDialog.getExistingDirectory(self, "Exporter vers le dossier…", last)
        if not folder:
            return
        QSettings().setValue("export/dossier", folder)
        done, failed = [], []
        for sid in ids:
            try:
                done.append(export_instrument(self.paths[sid][0], folder))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{Path(self.paths[sid][0]).name} : {exc}")
        msg = f"{len(done)} exporté(s) dans {folder}."
        if failed:
            QMessageBox.warning(self, "Export", msg + "\n\nNon exportés :\n" + "\n".join(failed[:10]))
        else:
            self.statusBar().showMessage(msg, 10000)

    def edit_categories(self, ids: list[int]) -> None:
        ids = [i for i in ids if i in self.by_id]
        if not ids:
            return
        first = self.by_id[ids[0]]
        title = first.name if len(ids) == 1 else f"{len(ids)} sons"
        dlg = CategoryDialog(title, sound_categories(first), self)
        result = dlg.exec()
        if result == QDialog.DialogCode.Rejected:
            return
        chosen = [] if result == CategoryDialog.RESET else dlg.selected()
        curation.set_user_categories(self.conn, ids, chosen)
        current = self.table.currentIndex().row()
        self.reload_library()
        if self.model.rows and current >= 0:
            self.table.selectRow(min(current, len(self.model.rows) - 1))
        self.statusBar().showMessage(
            "Catégories enregistrées." if chosen else "Retour au classement automatique.", 6000
        )

    # ------------------------------------------------------------------ paramètres
    def show_settings(self) -> None:
        dlg = prefs.SettingsDialog(self)
        self._settings_dialog = dlg
        dlg.exec()
        self._settings_dialog = None

    def _restore_window_size(self) -> None:
        name = prefs.window_size()
        if prefs.WINDOW_SIZES[name] is None:
            geo = QSettings().value("fenetre/geometrie")
            if geo is not None:
                self.restoreGeometry(geo)
        else:
            QTimer.singleShot(0, lambda: self.apply_window_size(name))

    def apply_window_size(self, name: str) -> None:
        size = prefs.WINDOW_SIZES.get(name)
        if size == "max":
            self.showMaximized()
            return
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
        if size is None:
            return
        screen = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        w, h = min(size[0], screen.width()), min(size[1], screen.height())
        self.resize(w, h)
        self.move(screen.x() + (screen.width() - w) // 2, screen.y() + (screen.height() - h) // 2)

    def _technical_text(self, sound_id: int) -> str:
        """Infos objectives : format, fréquence, canaux, statut du classement à l'écoute."""
        r = self.conn.execute(
            "SELECT sample_rate, channels, bit_depth, status, candidates, original_path FROM sound_meta WHERE sound_id = ?",
            (sound_id,),
        ).fetchone()
        if r is None:
            return "<span style='color:#9ba5ab'>Infos techniques détaillées après la refonte de la bibliothèque.</span>"
        parts = []
        if r[0]:
            parts.append(f"{r[0]} Hz")
        if r[1]:
            parts.append("mono" if r[1] == 1 else "stéréo" if r[1] == 2 else f"{r[1]} canaux")
        if r[2]:
            parts.append(f"{r[2]} bits")
        lines = [" · ".join(parts)] if parts else []
        if r[3] == "à vérifier":
            lines.append(f"<b>À vérifier</b> : hésitation entre {html.escape(r[4] or '?')}")
        elif r[3]:
            lines.append(f"Classement à l'écoute : {html.escape(r[3])}")
        return "<br>".join(lines)

    def apply_appearance(self) -> None:
        prefs.apply_appearance(QApplication.instance())
        self.refresh_sidebar()
        self.table.viewport().update()
        self.keys.piano.update()
        self.waveform.update()

    def _is_melodic(self, sound_id: int) -> bool:
        """Son à jouer sur Do 5 : basse, synthé, instrument ou voix ; jamais une percussion ni un FX."""
        p = self.by_id.get(sound_id)
        if p is None or not prefs.preview_on_c5():
            return False
        cats = sound_categories(p)
        if any(FAMILY_OF.get(c) in ("Drums & Percussions", "FX") for c in cats):
            return False
        return any(is_melodic(c) for c in cats)

    def storage_summary(self) -> dict:
        from sonotheque.analysis import clap
        from sonotheque.paths import data_dir

        root = packs.banks_dir()
        model = clap.model_path()
        return {
            "sounds": len(self.profiles),
            "removed": len(self.removed_profiles),
            "banks": len(packs.installed_packs(root)),
            "banks_bytes": prefs.folder_size(root),
            "model_bytes": model.stat().st_size if model.is_file() else 0,
            "folder": str(data_dir()),
        }

    def verify_banks(self) -> None:
        """Vérifie les banques de base, marque à réinstaller ce qui manque, puis installe."""
        if self.banks.busy:
            return
        verify = getattr(packs, "verify", None)
        broken = verify(conn=self.conn) if verify else []
        missing = self._forget_missing_files()
        self.banks.start()
        text = "Vérification lancée : les banques manquantes ou incomplètes se réinstallent en arrière-plan."
        if broken:
            text = f"{len(broken)} banque(s) incomplète(s) : réinstallation en arrière-plan."
        if missing:
            text += f" {missing} son(s) introuvable(s) retiré(s) de la bibliothèque."
        self.statusBar().showMessage(text, 15000)

    def _forget_missing_files(self) -> int:
        """Retire de la bibliothèque les sons importés dont le fichier a disparu (hors banques, réinstallées)."""
        root = str(packs.banks_dir().resolve())
        gone = [sid for sid, (path, *_rest) in self.paths.items() if not path.startswith(root) and not Path(path).exists()]
        if gone:
            curation.forget_sounds(self.conn, gone)
            self.reload_library()
        return len(gone)

    def remove_all_sounds(self, confirm: bool = True) -> bool:
        """Supprime toutes les banques installées et vide la bibliothèque (après confirmation)."""
        summary = self.storage_summary()
        msg = (
            f"Supprimer les {summary['banks']} banques installées ({prefs.human_size(summary['banks_bytes'])}) "
            f"et retirer les {summary['sounds'] + summary['removed']} sons de la bibliothèque ?\n\n"
            "Les favoris et collections seront vidés. Les dossiers que tu as importés toi-même restent sur ton disque.\n"
            "Cette suppression est définitive (les banques peuvent être retéléchargées avec « Vérifier et mettre à jour »)."
        )
        box = QMessageBox(QMessageBox.Icon.Warning, "Tout supprimer", msg, parent=self)
        yes = box.addButton("Tout supprimer", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        if confirm:
            box.exec()
            if box.clickedButton() is not yes:
                return False
        self.stop()
        self.keys.all_off()
        self.banks.shutdown()
        self.ai.shutdown()
        remove_all = getattr(packs, "remove_all", None)
        if remove_all:
            remove_all(self.conn)
        else:  # repli : banque par banque
            for info in packs.installed_packs():
                packs.remove(info.get("id") or Path(info["path"]).name, self.conn)
        with self.conn:
            self.conn.execute("DELETE FROM sounds")
            self.conn.execute("DELETE FROM collection_items")
        self.nav = (NAV_ALL, None)
        self.reload_library()
        self.statusBar().showMessage("Toutes les banques et tous les sons ont été supprimés.", 15000)
        return True

    # ------------------------------------------------------------------ FL Studio
    def _fl_clicked(self, row: ResultRow) -> None:
        rows = self.table.selected_rows()
        paths = [r.path for r in rows] if row in rows else [row.path]
        copy_files(paths)
        self._fl_copied(paths)

    def _fl_copied(self, paths: list[str]) -> None:
        what = f"« {Path(paths[0]).name} »" if len(paths) == 1 else f"{len(paths)} fichiers"
        self.statusBar().showMessage(
            f"{what} copié. Pour FL Studio : glisse le bouton « Vers FL » (ou la ligne) dans FL, "
            "ou colle-le avec Ctrl+V dans un dossier.",
            10000,
        )

    # ------------------------------------------------------------------ clavier
    def _on_app_state(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.keys.resume_midi()
        else:
            self.keys.release_midi()  # FL Studio peut utiliser le clavier MIDI
    def _on_current_changed(self, current, _previous) -> None:
        self.show_inspector(current)
        if self.keys.active:
            self._instrument_timer.start()

    def _load_instrument(self) -> None:
        row = self._current_row()
        if row is not None and row.path != getattr(self, "_instrument_path", None):
            self._instrument_path = row.path
            self.keys.load_sound(row.path, row.name)

    # ------------------------------------------------------------------ retirer des sons
    def _remove_clicked(self, row: ResultRow) -> None:
        ids = [r.sound_id for r in self.table.selected_rows()]
        if row.sound_id not in ids:
            ids = [row.sound_id]
        if self.nav[0] == NAV_REMOVED:
            self.restore_sounds(ids)
        else:
            self.remove_sounds(ids)

    def _move(self, ids: list[int], removed: bool) -> None:
        wanted = set(ids)
        src, dst = (self.profiles, self.removed_profiles) if removed else (self.removed_profiles, self.profiles)
        moved = [p for p in src if p.id in wanted]
        src[:] = [p for p in src if p.id not in wanted]
        dst[:0] = moved
        self._index_profiles()
        current = self.table.currentIndex().row()
        self.refresh_sidebar()
        self.run_search()
        if self.model.rows:  # garde la sélection au même endroit pour enchaîner les tris
            self.table.selectRow(min(max(current, 0), len(self.model.rows) - 1))

    def remove_sounds(self, ids: list[int]) -> None:
        if not ids:
            return
        curation.remove_sounds(self.conn, ids)
        self._move(ids, removed=True)
        self._last_removed = list(ids)
        n = len(ids)
        self.undo_btn.setText(f"Annuler ({n} son{'s' if n > 1 else ''} retiré{'s' if n > 1 else ''})")
        self.undo_btn.show()
        self._undo_timer.start()

    def restore_sounds(self, ids: list[int]) -> None:
        if not ids:
            return
        curation.restore_sounds(self.conn, ids)
        self._move(ids, removed=False)
        self.statusBar().showMessage(f"{len(ids)} son(s) restauré(s) dans la bibliothèque.", 6000)

    def _undo_remove(self) -> None:
        self.undo_btn.hide()
        self.restore_sounds(getattr(self, "_last_removed", []))
        self._last_removed = []

    def trash_sounds(self, ids: list[int]) -> None:
        if not ids:
            return
        n = len(ids)
        msg = (
            f"Envoyer {'ces ' + str(n) + ' fichiers' if n > 1 else 'ce fichier'} à la Corbeille de Windows ?\n"
            "Ils disparaîtront de la bibliothèque. Tu pourras encore les récupérer depuis la Corbeille."
        )
        if QMessageBox.question(self, "Supprimer", msg) != QMessageBox.StandardButton.Yes:
            return
        self.stop()
        done, failed = [], []
        for sid in ids:
            path = self.paths.get(sid, (None,))[0]
            if path and (not Path(path).exists() or QFile.moveToTrash(path)[0]):
                done.append(sid)
            else:
                failed.append(path)
        curation.forget_sounds(self.conn, done)
        self.reload_library()
        text = f"{len(done)} fichier(s) envoyé(s) à la Corbeille."
        if failed:
            text += f" {len(failed)} n'ont pas pu être supprimés (fichier en cours d'utilisation ou protégé)."
        self.statusBar().showMessage(text, 10000)

    # ------------------------------------------------------------------ analyse IA
    def _toggle_ai(self, on: bool) -> None:
        set_ai_enabled(on)
        if on and self.auto_ai:
            self.ai.start()
        elif not on and self.ai.busy:
            self.ai.shutdown()

    def _run_ai_now(self) -> None:
        if not self.profiles:
            self.statusBar().showMessage("La bibliothèque est vide : rien à analyser.", 6000)
            return
        self.ai.start()

    def _start_ai_if_enabled(self) -> None:
        if self.auto_ai and ai_enabled():
            self.ai.start()

    def _on_ai_progress(self, text: str, fraction: float) -> None:
        self.ai_label.setText(text)
        self.ai_bar.setValue(int(fraction * 1000))
        self.ai_label.show()
        self.ai_bar.show()

    def _on_ai_finished(self, result) -> None:
        count, error = result
        self.ai_label.hide()
        self.ai_bar.hide()
        if error:
            self.statusBar().showMessage(f"Analyse IA interrompue : {error}. Nouvel essai au prochain démarrage.", 15000)
            return
        if count:
            self.statusBar().showMessage(f"Analyse IA terminée : {count} sons reconnus et classés.", 10000)
            self.reload_library()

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
        self._start_ai_if_enabled()

    # ------------------------------------------------------------------ banques de sons
    def show_banks(self) -> None:
        BanksDialog(self.banks, self.conn, self).exec()

    def _on_banks_progress(self, text: str, fraction: float) -> None:
        self.banks_label.setText(text)
        self.banks_bar.setValue(int(fraction * 1000))
        self.banks_label.show()
        self.banks_bar.show()

    def _on_bank_done(self, name: str, count: int) -> None:
        self.statusBar().showMessage(f"{name} : {count} sons triés et rangés.", 8000)
        self.reload_library()

    def _on_banks_finished(self, errors) -> None:
        self.banks_label.hide()
        self.banks_bar.hide()
        self.reload_library()  # le tri final (doublons, équilibre par thème) peut avoir retiré des sons
        self._start_ai_if_enabled()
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
        QSettings().setValue("fenetre/geometrie", self.saveGeometry())
        if self._import_thread is not None:
            self._import_worker.stop()
            self._import_thread.quit()
            self._import_thread.wait(10_000)
        self.player.stop()
        QApplication.instance().removeEventFilter(self.key_filter)
        self.keys.shutdown()
        self.ai.shutdown()
        self.banks.shutdown()
        self.updates.shutdown()
        self.conn.close()
        super().closeEvent(event)


def _display_type(profile: SoundProfile, nav_category: str | None) -> str | None:
    """Catégorie affichée dans la colonne « Type » : la plus précise (sous-catégorie)."""
    cats = sound_categories(profile)
    if not cats:
        return None
    if nav_category and nav_category in cats:
        precise = [c for c in cats if c in CATEGORY_TREE.get(nav_category, ())]
        if precise:
            return max(precise, key=lambda c: profile.categories.get(c, 1.0))
    children = [c for c in cats if c not in CATEGORY_TREE]
    pool = children or list(cats)
    if profile.sound_type in pool:
        return profile.sound_type
    return max(pool, key=lambda c: profile.categories.get(c, 1.0))
