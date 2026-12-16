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
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from sonotheque.search.criteria import (
    EVOLUTIONS,
    GENRES,
    MOODS,
    TOP_TYPES,
    TRAITS,
    USAGES,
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


class TraitSlider(QWidget):
    """Curseur de 1 à 10 avec un bouton Neutre / Actif."""

    changed = Signal(str, object)  # trait, valeur ou None (neutre)

    def __init__(self, trait: str) -> None:
        super().__init__()
        self.trait = trait
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel(trait)
        self.label.setMinimumWidth(150)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, 10)
        self.slider.setValue(5)
        self.slider.setPageStep(1)
        self.slider.setAccessibleName(f"{trait}, de 1 à 10")
        self.value = QLabel("—")
        self.value.setFixedWidth(24)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.toggle = QPushButton("Neutre")
        self.toggle.setObjectName("toggle")
        self.toggle.setCheckable(True)
        self.toggle.setFixedWidth(60)
        self.toggle.setToolTip("Neutre : ce critère n'influence pas les résultats.")
        for w in (self.label, self.slider, self.value, self.toggle):
            row.addWidget(w)
        row.setStretch(1, 1)
        self.toggle.toggled.connect(self._on_toggle)
        self.slider.valueChanged.connect(self._on_value)
        # Toucher un curseur neutre l'active directement.
        self.slider.sliderPressed.connect(lambda: self.toggle.setChecked(True))
        self._paint(None)

    def _paint(self, value: int | None) -> None:
        active = value is not None
        self.slider.setEnabled(True)
        self.slider.setProperty("neutral", not active)
        self.slider.setStyleSheet("" if active else "QSlider::sub-page:horizontal{background:#1f2529;} QSlider::handle:horizontal{background:#3a4349;}")
        self.value.setText(str(value) if active else "—")
        color = "#dfe4e6" if active else "#7d878d"
        self.label.setStyleSheet(f"color:{color}")
        self.value.setStyleSheet(f"color:{color}")
        self.toggle.setText("Actif" if active else "Neutre")

    def _on_toggle(self, on: bool) -> None:
        value = self.slider.value() if on else None
        self._paint(value)
        self.changed.emit(self.trait, value)

    def _on_value(self, value: int) -> None:
        if self.toggle.isChecked():
            self._paint(value)
            self.changed.emit(self.trait, value)

    def set_value(self, value: int | None) -> None:
        with QSignalBlocker(self.slider), QSignalBlocker(self.toggle):
            if value is not None:
                self.slider.setValue(value)
            self.toggle.setChecked(value is not None)
        self._paint(value)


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

        # Critères propres aux FX, visibles dès qu'un type FX est choisi.
        fx = QWidget()
        g = QGridLayout(fx)
        g.setContentsMargins(0, 0, 0, 0)
        self.evolution = _combo(EVOLUTIONS)
        self.usage = _combo(USAGES)
        g.addWidget(QLabel("Fonction (évolution)"), 0, 0)
        g.addWidget(self.evolution, 0, 1)
        g.addWidget(QLabel("Usage dans le morceau"), 1, 0)
        g.addWidget(self.usage, 1, 1)
        self.fx_section = Section("Critères FX", fx)
        self.fx_section.setVisible(False)
        lay.addWidget(self.fx_section)

        self.moods = ChipGroup(MOODS)
        self.moods.toggled.connect(lambda lab, on: self._toggle(self.criteria.toggle_mood, lab))
        lay.addWidget(Section("Ambiance", self.moods))

        sliders = QWidget()
        sl = QVBoxLayout(sliders)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(4)
        self.sliders: dict[str, TraitSlider] = {}
        for trait in TRAITS:
            w = TraitSlider(trait)
            w.changed.connect(self._on_slider)
            sl.addWidget(w)
            self.sliders[trait] = w
        lay.addWidget(Section("Caractère (1 à 10)", sliders))

        self.genres = ChipGroup(GENRES)
        self.genres.toggled.connect(lambda lab, on: self._toggle(self.criteria.toggle_genre, lab))
        lay.addWidget(Section("Genres", self.genres, expanded=False))

        tech = QWidget()
        t = QGridLayout(tech)
        t.setContentsMargins(0, 0, 0, 0)
        self.dur_min, self.dur_max = _spin(600, " s"), _spin(600, " s")
        self.bpm_min, self.bpm_max = _spin(300, " BPM", 0), _spin(300, " BPM", 0)
        self.key = QLineEdit()
        self.key.setPlaceholderText(ANY + " (ex. Fa mineur)")
        self.freq = _combo(("sub", "grave", "médium", "aigu"))
        self.synthesis = _combo(("analogique", "numérique", "FM", "wavetable", "modulaire", "échantillonné"))
        self.polyphony = _combo(("mono", "poly"))
        self.fmt = _combo(("wav", "aiff", "flac", "ogg", "mp3", "sf2", "sfz"))
        self.effects = _combo(("avec effets", "sans effets"))
        self.articulation = _combo(("percussif", "mélodique"))
        rows = [
            ("Durée min.", self.dur_min), ("Durée max.", self.dur_max), ("Tempo min.", self.bpm_min),
            ("Tempo max.", self.bpm_max), ("Tonalité", self.key), ("Fréquence dominante", self.freq),
            ("Type de synthèse", self.synthesis), ("Mono / Poly", self.polyphony), ("Format audio", self.fmt),
            ("Effets", self.effects), ("Percussif / mélodique", self.articulation),
        ]
        for i, (label, w) in enumerate(rows):
            t.addWidget(QLabel(label), i, 0)
            t.addWidget(w, i, 1)
        self.tech_section = Section("Filtres techniques", tech, expanded=False)
        lay.addWidget(self.tech_section)
        lay.addStretch(1)
        self.setWidget(body)

        for combo in (self.evolution, self.usage, self.freq, self.synthesis, self.polyphony, self.fmt, self.effects, self.articulation):
            combo.currentIndexChanged.connect(self._read_technical)
        for spin in (self.dur_min, self.dur_max, self.bpm_min, self.bpm_max):
            spin.valueChanged.connect(self._read_technical)
        self.key.editingFinished.connect(self._read_technical)

    # --- Lecture des widgets -------------------------------------------------
    def _toggle(self, fn, label: str) -> None:
        fn(label)
        self._refresh_fx()
        self.changed.emit()

    def _on_slider(self, trait: str, value: int | None) -> None:
        self.criteria.set_slider(trait, value)
        self.changed.emit()

    @staticmethod
    def _val(combo: QComboBox) -> str | None:
        return None if combo.currentIndex() == 0 else combo.currentText()

    def _read_technical(self, *_: object) -> None:
        effects = self._val(self.effects)
        self.criteria.technical = TechnicalFilters(
            duration_min=self.dur_min.value() or None,
            duration_max=self.dur_max.value() or None,
            bpm_min=self.bpm_min.value() or None,
            bpm_max=self.bpm_max.value() or None,
            musical_key=self.key.text().strip() or None,
            freq_band=self._val(self.freq),
            synthesis=self._val(self.synthesis),
            polyphony=self._val(self.polyphony),
            audio_format=self._val(self.fmt),
            has_effects=None if effects is None else effects == "avec effets",
            articulation=self._val(self.articulation),
            evolution=self._val(self.evolution) if self.criteria.is_fx else None,
            usage=self._val(self.usage) if self.criteria.is_fx else None,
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
        was = self.fx_section.isVisible()
        self.fx_section.setVisible(self.criteria.is_fx)
        if self.criteria.is_fx and not was:
            self.tech_section.set_expanded(True)  # durée et évolution utiles pour les FX
        if not self.criteria.is_fx:
            self.criteria.technical.evolution = None
            self.criteria.technical.usage = None

    # --- Écriture des widgets (recherche enregistrée, réinitialisation) ------
    def set_criteria(self, criteria: SearchCriteria) -> None:
        self.criteria = criteria
        self.types.set_selected(criteria.types)
        for group in self.subtypes.values():
            group.set_selected(criteria.types)
        self._refresh_subtypes()
        self.moods.set_selected(criteria.moods)
        self.genres.set_selected(criteria.genres)
        for trait, w in self.sliders.items():
            w.set_value(criteria.sliders.get(trait))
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
        for c, v in ((self.freq, t.freq_band), (self.synthesis, t.synthesis), (self.polyphony, t.polyphony),
                     (self.fmt, t.audio_format), (self.articulation, t.articulation),
                     (self.evolution, t.evolution), (self.usage, t.usage)):
            set_combo(c, v)
        set_combo(self.effects, None if t.has_effects is None else ("avec effets" if t.has_effects else "sans effets"))
        self.fx_section.setVisible(criteria.is_fx)
        if t.active():
            self.tech_section.set_expanded(True)
        self.changed.emit()

    def remove_label(self, label: str) -> None:
        """Retire un critère depuis la ligne « Critères actifs »."""
        c = self.criteria
        if label in c.types or label in c.moods or label in c.genres:
            c.types.discard(label)
            c.moods.discard(label)
            c.genres.discard(label)
        else:
            for trait in list(c.sliders):
                if label == f"{trait} {c.sliders[trait]}/10":
                    c.sliders.pop(trait)
            for key in list(c.technical.active()):
                if label.startswith(f"{TECH_LABELS[key]} : "):
                    setattr(c.technical, key, None)
        self.set_criteria(c)
