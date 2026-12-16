"""Tableau des résultats : écoute, nom, durée, pertinence, favori.

Sélection multiple, glisser-déposer des fichiers vers FL Studio (ou
l'Explorateur), clic sur l'étoile pour ajouter ou retirer un favori.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QStyleOptionViewItem, QTableView

from sonotheque.ui import theme
from sonotheque.ui.theme import GOLD

COL_PLAY, COL_NAME, COL_TYPE, COL_DUR, COL_SCORE, COL_FL, COL_FAV, COL_REMOVE = range(8)
HEADERS = ["", "Nom", "Type", "Durée", "Pertinence", "Vers FL", "", ""]


@dataclass
class ResultRow:
    sound_id: int
    name: str
    path: str
    sound_type: str | None
    duration_s: float | None
    percent: int
    label: str
    why: str
    favorite: bool


class ResultsModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[ResultRow] = []
        self.show_score = True
        self.playing_id: int | None = None
        self.removed_view = False  # liste « Sons retirés » : la croix devient « Restaurer »
        self.score_header = "Pertinence"

    def set_rows(self, rows: list[ResultRow], show_score: bool = True, removed_view: bool = False) -> None:
        self.beginResetModel()
        self.rows = rows
        self.show_score = show_score
        self.removed_view = removed_view
        self.endResetModel()

    def set_favorite(self, sound_ids: set[int], on: bool) -> None:
        for i, r in enumerate(self.rows):
            if r.sound_id in sound_ids:
                r.favorite = on
                idx = self.index(i, COL_FAV)
                self.dataChanged.emit(idx, idx)

    def set_playing(self, sound_id: int | None) -> None:
        self.playing_id = sound_id
        if self.rows:
            self.dataChanged.emit(self.index(0, COL_PLAY), self.index(len(self.rows) - 1, COL_PLAY))

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.score_header if section == COL_SCORE else HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        r = self.rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == COL_PLAY:
                return "■" if r.sound_id == self.playing_id else "▶"
            if col == COL_NAME:
                return r.name
            if col == COL_TYPE:
                return r.sound_type or "—"
            if col == COL_DUR:
                return "—" if r.duration_s is None else f"{r.duration_s:.2f} s"
            if col == COL_SCORE:
                return f"{r.percent} %" if self.show_score else ""
            if col == COL_FAV:
                return "★" if r.favorite else "☆"
            if col == COL_REMOVE:
                return "↺" if self.removed_view else "✕"
            if col == COL_FL:
                return "⇱ FL"
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == COL_SCORE and self.show_score:
                return f"{r.label}\n{r.why}" if r.why else r.label
            if col == COL_FAV:
                return "Retirer des favoris" if r.favorite else "Ajouter aux favoris"
            if col == COL_FL:
                from sonotheque.ui.fl import fl_target

                return f"Glisse ce son dans FL Studio (s'ouvre dans : {fl_target(r.path)}).\nClic : copie le fichier."
            if col == COL_REMOVE:
                return "Restaurer dans la bibliothèque" if self.removed_view else "Retirer ce son (il ne me plaît pas)"
            if col == COL_PLAY:
                return "Écouter"
            if col == COL_NAME:
                return r.path
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == COL_FAV:
                return QColor(GOLD if r.favorite else "#7d878d")
            if col == COL_FL:
                return QColor(theme.ACCENT)
            if col == COL_REMOVE:
                return QColor(theme.ACCENT if self.removed_view else "#6b747a")
            if col in (COL_TYPE, COL_DUR):
                return QColor("#b7c0c5")
            if col == COL_PLAY and r.sound_id == self.playing_id:
                return QColor(theme.ACCENT)
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (COL_PLAY, COL_FL, COL_FAV, COL_REMOVE):
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.UserRole:
            return r
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled

    def mimeTypes(self) -> list[str]:  # noqa: N802
        return ["text/uri-list"]

    def mimeData(self, indexes: list[QModelIndex]) -> QMimeData:  # noqa: N802
        """Glisser vers FL Studio : on transmet les fichiers, comme depuis l'Explorateur."""
        mime = QMimeData()
        rows = sorted({i.row() for i in indexes})
        mime.setUrls([QUrl.fromLocalFile(self.rows[i].path) for i in rows])
        return mime


class ScoreDelegate(QStyledItemDelegate):
    """Barre de pertinence + pourcentage."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        r: ResultRow = index.data(Qt.ItemDataRole.UserRole)
        model: ResultsModel = index.model()
        if not model.show_score:
            return super().paint(painter, option, index)
        painter.save()
        rect = option.rect.adjusted(6, 0, -6, 0)
        bar = QRect(rect.x(), rect.center().y() - 2, max(10, rect.width() - 44), 4)
        painter.fillRect(bar, QColor("#1f2529"))
        painter.fillRect(QRect(bar.x(), bar.y(), int(bar.width() * r.percent / 100), 4), QColor(theme.ACCENT))
        painter.setPen(QColor("#b7c0c5"))
        painter.drawText(QRect(bar.right() + 6, rect.y(), 40, rect.height()), Qt.AlignmentFlag.AlignVCenter, f"{r.percent} %")
        painter.restore()


class ResultsView(QTableView):
    play_requested = Signal(object)  # ResultRow
    favorite_clicked = Signal(object)  # ResultRow
    remove_clicked = Signal(object)  # ResultRow
    fl_clicked = Signal(object)  # ResultRow

    def __init__(self, model: ResultsModel) -> None:
        super().__init__()
        self.setModel(model)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(30)
        self.setItemDelegateForColumn(COL_SCORE, ScoreDelegate(self))
        h = self.horizontalHeader()
        h.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        for col, width in ((COL_PLAY, 34), (COL_TYPE, 130), (COL_DUR, 70), (COL_SCORE, 140), (COL_FL, 62), (COL_FAV, 34), (COL_REMOVE, 34)):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(col, width)
        self.clicked.connect(self._on_click)
        self.doubleClicked.connect(lambda idx: self.play_requested.emit(idx.data(Qt.ItemDataRole.UserRole)))

    def _on_click(self, index: QModelIndex) -> None:
        row = index.data(Qt.ItemDataRole.UserRole)
        if index.column() == COL_FAV:
            self.favorite_clicked.emit(row)
        elif index.column() == COL_FL:
            self.fl_clicked.emit(row)
        elif index.column() == COL_REMOVE:
            self.remove_clicked.emit(row)
        elif index.column() == COL_PLAY:
            self.play_requested.emit(row)

    def selected_rows(self) -> list[ResultRow]:
        model: ResultsModel = self.model()
        return [model.rows[i.row()] for i in self.selectionModel().selectedRows()]
