"""Panneau « Construire ma recherche » : boutons, curseurs et filtres.

Chaque action modifie un `SearchCriteria` et émet `changed` : la liste des
résultats se met à jour immédiatement, sans recommencer la recherche.
"""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from sonotheque.search.criteria import (
    TOP_TYPES,
    TECH_LABELS,
    SearchCriteria,
    TechnicalFilters,
)
from sonotheque.search.categories import CATEGORY_TREE, PARENT
from sonotheque.ui.flow import FlowLayout

ANY = "Indifférent"


class ChipGroup(QWidget):
    """Boutons à sélection multiple. Deuxième clic = désélection."""

    toggled = Signal(str, bool)

    def __init__(self, labels: tuple[str, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = FlowLayout(self)
        self.buttons: dict[str, QPushButton] = {}
        for label in labels:
            b = QPushButton(label)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.toggled.connect(lambda on, lab=label: self.toggled.emit(lab, on))
            layout.addWidget(b)
            self.buttons[label] = b

    def set_selected(self, selected: set[str]) -> None:
        for label, b in self.buttons.items():
            with QSignalBlocker(b):
                b.setChecked(label in selected)


class Section(QWidget):
    """Section repliable avec un titre."""

    def __init__(self, title: str, content: QWidget, expanded: bool = True) -> None:
        super().__init__()
        self.content = content
        self.header = QToolButton()
        self.header.setText(title.upper())
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.header.setStyleSheet("QToolButton{border:0;color:#9ba5ab;font-size:8pt;padding:8px 0 4px 0;}")
        self.header.toggled.connect(self.set_expanded)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(4)
        layout.addWidget(self.header)
        layout.addWidget(content)
        content.setVisible(expanded)

    def set_expanded(self, on: bool) -> None:
        with QSignalBlocker(self.header):
            self.header.setChecked(on)
        self.header.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.content.setVisible(on)


def _combo(options: tuple[str, ...] | list[str]) -> QComboBox:
    c = QComboBox()
    c.addItem(ANY)
    c.addItems(list(options))
    return c


def _spin(maximum: float, suffix: str, decimals: int = 1) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setSpecialValueText(ANY)  # 0 = indifférent
    return s


class SearchBuilder(QScrollArea):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.criteria = SearchCriteria()
        self.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(14, 6, 14, 14)
        lay.setSpacing(2)

        self.types = ChipGroup(TOP_TYPES)
        self.types.toggled.connect(lambda lab, on: self._toggle(self.criteria.toggle_type, lab))
        lay.addWidget(Section("Type de son", self.types))
        # Sous-catégories : affichées pour chaque type choisi qui en a (ex. Percussions -> Kicks, Snares…)
        subs = QWidget()
        sv = QVBoxLayout(subs)
        sv.setContentsMargins(0, 0, 0, 0)
        self.subtypes: dict[str, ChipGroup] = {}
        self.subtype_labels: dict[str, QLabel] = {}
        for parent, children in CATEGORY_TREE.items():
            if not children:
                continue
            label = QLabel(f"{parent} :")
            label.setObjectName("muted")
            group = ChipGroup(children)
            group.toggled.connect(lambda lab, on: self._toggle(self.criteria.toggle_type, lab))
            sv.addWidget(label)
            sv.addWidget(group)
            label.hide()
            group.hide()
            self.subtypes[parent] = group
            self.subtype_labels[parent] = label
        self.sub_section = Section("Précise le type", subs)
        self.sub_section.hide()
        lay.addWidget(self.sub_section)

        tech = QWidget()
        t = QGridLayout(tech)
        t.setContentsMargins(0, 0, 0, 0)
        self.dur_min, self.dur_max = _spin(600, " s"), _spin(600, " s")
        self.bpm_min, self.bpm_max = _spin(300, " BPM", 0), _spin(300, " BPM", 0)
        self.key = QLineEdit()
        self.key.setPlaceholderText(ANY + " (ex. Fa mineur)")
        self.fmt = _combo(("wav", "aiff", "flac", "ogg", "mp3", "sf2", "sfz"))
        self.rate = _combo(("22050", "32000", "44100", "48000", "88200", "96000"))
        rows = [
            ("Durée min.", self.dur_min), ("Durée max.", self.dur_max), ("Tempo min.", self.bpm_min),
            ("Tempo max.", self.bpm_max), ("Tonalité", self.key), ("Format audio", self.fmt),
            ("Fréquence d'échantillonnage", self.rate),
        ]
        for i, (label, w) in enumerate(rows):
            t.addWidget(QLabel(label), i, 0)
            t.addWidget(w, i, 1)
        self.tech_section = Section("Filtres techniques", tech, expanded=True)
        lay.addWidget(self.tech_section)
        lay.addStretch(1)
        self.setWidget(body)

        for combo in (self.fmt, self.rate):
            combo.currentIndexChanged.connect(self._read_technical)
        for spin in (self.dur_min, self.dur_max, self.bpm_min, self.bpm_max):
            spin.valueChanged.connect(self._read_technical)
        self.key.editingFinished.connect(self._read_technical)

    # --- Lecture des widgets -------------------------------------------------
    def _toggle(self, fn, label: str) -> None:
        fn(label)
        self._refresh_fx()
        self.changed.emit()

    @staticmethod
    def _val(combo: QComboBox) -> str | None:
        return None if combo.currentIndex() == 0 else combo.currentText()

    def _read_technical(self, *_: object) -> None:
        rate = self._val(self.rate)
        self.criteria.technical = TechnicalFilters(
            duration_min=self.dur_min.value() or None,
            duration_max=self.dur_max.value() or None,
            bpm_min=self.bpm_min.value() or None,
            bpm_max=self.bpm_max.value() or None,
            musical_key=self.key.text().strip() or None,
            audio_format=self._val(self.fmt),
            sample_rate=int(rate) if rate else None,
        )
        self.changed.emit()

    def _refresh_subtypes(self) -> None:
        chosen = self.criteria.types
        any_visible = False
        for parent, group in self.subtypes.items():
            show = parent in chosen or any(PARENT.get(c) == parent for c in chosen)
            group.setVisible(show)
            self.subtype_labels[parent].setVisible(show)
            any_visible |= show
        self.sub_section.setVisible(any_visible)

    def _refresh_fx(self) -> None:
        self._refresh_subtypes()

    # --- Écriture des widgets (recherche enregistrée, réinitialisation) ------
    def set_criteria(self, criteria: SearchCriteria) -> None:
        self.criteria = criteria
        self.types.set_selected(criteria.types)
        for group in self.subtypes.values():
            group.set_selected(criteria.types)
        self._refresh_subtypes()
        t = criteria.technical

        def set_combo(c: QComboBox, value: str | None) -> None:
            with QSignalBlocker(c):
                c.setCurrentIndex(max(0, c.findText(value)) if value else 0)

        def set_spin(s: QDoubleSpinBox, value: float | None) -> None:
            with QSignalBlocker(s):
                s.setValue(value or 0)

        set_spin(self.dur_min, t.duration_min)
        set_spin(self.dur_max, t.duration_max)
        set_spin(self.bpm_min, t.bpm_min)
        set_spin(self.bpm_max, t.bpm_max)
        with QSignalBlocker(self.key):
            self.key.setText(t.musical_key or "")
        set_combo(self.fmt, t.audio_format)
        set_combo(self.rate, str(t.sample_rate) if t.sample_rate else None)
        if t.active():
            self.tech_section.set_expanded(True)
        self.changed.emit()

    def remove_label(self, label: str) -> None:
        """Retire un critère depuis la ligne « Critères actifs »."""
        c = self.criteria
        if label in c.types:
            c.types.discard(label)
        else:
            for key in list(c.technical.active()):
                if label.startswith(f"{TECH_LABELS[key]} : "):
                    setattr(c.technical, key, None)
        self.set_criteria(c)
