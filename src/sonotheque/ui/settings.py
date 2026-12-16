"""Paramètres : affichage (taille de fenêtre, couleur, texte), écoute, sons stockés."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from sonotheque.ui import theme

WINDOW_SIZES = {
    "Taille libre (mémorisée à la fermeture)": None,
    "Petite (1280 × 800)": (1280, 800),
    "Moyenne (1440 × 900)": (1440, 900),
    "Grande (1600 × 1000)": (1600, 1000),
    "Très grande (1920 × 1080)": (1920, 1080),
    "Plein écran (fenêtre agrandie)": "max",
}
TEXT_SIZES = {"Petit": 8.5, "Normal": theme.DEFAULT_TEXT_SIZE, "Grand": 10.5, "Très grand": 11.5}


# ----------------------------------------------------------------------------- valeurs enregistrées
def accent() -> str:
    value = QSettings().value("apparence/couleur", theme.DEFAULT_ACCENT, type=str)
    return value if QColor(value).isValid() else theme.DEFAULT_ACCENT


def text_size() -> float:
    return QSettings().value("apparence/texte", theme.DEFAULT_TEXT_SIZE, type=float)


def window_size() -> str:
    value = QSettings().value("fenetre/taille", next(iter(WINDOW_SIZES)), type=str)
    return value if value in WINDOW_SIZES else next(iter(WINDOW_SIZES))


def preview_on_c5() -> bool:
    return QSettings().value("ecoute/do5", True, type=bool)


def apply_appearance(app) -> None:
    theme.apply(app, accent(), text_size())


# ----------------------------------------------------------------------------- tailles sur le disque
def folder_size(path: Path) -> int:
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def human_size(n: int) -> str:
    if n >= 1024**3:
        return f"{n / 1024 ** 3:.1f} Go".replace(".", ",")
    if n >= 1024**2:
        return f"{n / 1024 ** 2:.0f} Mo"
    return f"{n / 1024:.0f} Ko"


# ----------------------------------------------------------------------------- fenêtre
class SettingsDialog(QDialog):
    def __init__(self, window, parent=None) -> None:
        super().__init__(parent or window)
        self.window_ = window
        self.setWindowTitle("Paramètres")
        self.resize(560, 470)
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._display_tab(), "Affichage")
        self.tabs.addTab(self._listen_tab(), "Écoute")
        self.tabs.addTab(self._storage_tab(), "Sons stockés")
        v.addWidget(self.tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Fermer")
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self.tabs.currentChanged.connect(lambda i: i == 2 and self.refresh_storage())

    # --- Affichage -------------------------------------------------------------
    def _display_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.size_box = QComboBox()
        self.size_box.addItems(list(WINDOW_SIZES))
        self.size_box.setCurrentText(window_size())
        self.size_box.currentTextChanged.connect(self._on_size)
        f.addRow("Taille de la fenêtre", self.size_box)

        self.color_box = QComboBox()
        for name, hexa in theme.ACCENTS.items():
            self.color_box.addItem(name, hexa)
            self.color_box.setItemData(self.color_box.count() - 1, QColor(hexa), Qt.ItemDataRole.DecorationRole)
        self.color_box.addItem("Personnalisée…", "")
        current = accent()
        idx = self.color_box.findData(current)
        if idx < 0:
            self.color_box.insertItem(self.color_box.count() - 1, f"Personnalisée ({current})", current)
            idx = self.color_box.count() - 2
        self.color_box.setCurrentIndex(idx)
        self.color_box.activated.connect(self._on_color)
        f.addRow("Couleur de l'interface", self.color_box)

        self.text_box = QComboBox()
        self.text_box.addItems(list(TEXT_SIZES))
        size = text_size()
        self.text_box.setCurrentText(min(TEXT_SIZES, key=lambda k: abs(TEXT_SIZES[k] - size)))
        self.text_box.currentTextChanged.connect(self._on_text)
        f.addRow("Taille du texte", self.text_box)

        reset = QPushButton("Rétablir l'affichage par défaut")
        reset.clicked.connect(self._reset_display)
        f.addRow("", reset)
        return w

    def _on_size(self, name: str) -> None:
        QSettings().setValue("fenetre/taille", name)
        self.window_.apply_window_size(name)

    def _on_color(self, index: int) -> None:
        value = self.color_box.itemData(index)
        if not value:  # Personnalisée…
            picked = QColorDialog.getColor(QColor(accent()), self, "Couleur de l'interface")
            if not picked.isValid():
                self.color_box.setCurrentIndex(max(0, self.color_box.findData(accent())))
                return
            value = picked.name()
            self.color_box.insertItem(self.color_box.count() - 1, f"Personnalisée ({value})", value)
            self.color_box.setCurrentIndex(self.color_box.count() - 2)
        self.set_accent(value)

    def set_accent(self, value: str) -> None:
        QSettings().setValue("apparence/couleur", value)
        self.window_.apply_appearance()

    def _on_text(self, name: str) -> None:
        QSettings().setValue("apparence/texte", TEXT_SIZES[name])
        self.window_.apply_appearance()

    def _reset_display(self) -> None:
        for key in ("apparence/couleur", "apparence/texte"):
            QSettings().remove(key)
        self.color_box.setCurrentIndex(0)
        self.text_box.setCurrentText("Normal")
        self.size_box.setCurrentIndex(0)
        self.window_.apply_appearance()

    # --- Écoute ------------------------------------------------------------------
    def _listen_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.c5_check = QCheckBox("Jouer les sons mélodiques sur Do 5 à l'écoute")
        self.c5_check.setChecked(preview_on_c5())
        self.c5_check.toggled.connect(lambda on: QSettings().setValue("ecoute/do5", on))
        v.addWidget(self.c5_check)
        v.addWidget(
            QLabel(
                "La note de chaque son mélodique (synthé, piano, pad, basse, voix…) est détectée puis ramenée sur "
                "Do 5, comme dans FL Studio : tous les sons se comparent à la même hauteur. Les instruments SF2/SFZ "
                "jouent toujours un Do 5. Les percussions, FX et sons sans note précise sont joués tels quels. "
                "Le fichier n'est jamais modifié.",
                objectName="muted",
                wordWrap=True,
            )
        )
        v.addStretch(1)
        return w

    # --- Sons stockés ----------------------------------------------------------
    def _storage_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.storage_info = QLabel(objectName="muted", wordWrap=True)
        self.storage_info.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.storage_info)
        v.addSpacing(8)

        v.addWidget(QLabel("Vérifier et mettre à jour", objectName="title"))
        v.addWidget(
            QLabel(
                "Vérifie que toutes les banques de base sont installées et complètes, retélécharge ce qui manque "
                "et installe les nouvelles versions.",
                objectName="muted",
                wordWrap=True,
            )
        )
        self.verify_btn = QPushButton("Vérifier et mettre à jour les banques", objectName="primary")
        self.verify_btn.clicked.connect(self._verify)
        row = QHBoxLayout()
        row.addWidget(self.verify_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addSpacing(12)

        v.addWidget(QLabel("Tout supprimer", objectName="title"))
        v.addWidget(
            QLabel(
                "Supprime du disque toutes les banques de sons installées et vide la bibliothèque "
                "(favoris et collections compris). Les dossiers que tu as importés toi-même ne sont pas effacés : "
                "ils sont seulement retirés de la bibliothèque. Les banques ne se retéléchargent plus d'elles-mêmes ; "
                "« Vérifier et mettre à jour » les réinstalle.",
                objectName="muted",
                wordWrap=True,
            )
        )
        self.remove_all_btn = QPushButton("Tout supprimer…", objectName="danger")
        self.remove_all_btn.clicked.connect(self._remove_all)
        row = QHBoxLayout()
        row.addWidget(self.remove_all_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return w

    def refresh_storage(self) -> None:
        s = self.window_.storage_summary()
        self.storage_info.setText(
            f"<b>{s['sounds']}</b> sons dans la bibliothèque · <b>{s['removed']}</b> retirés<br>"
            f"<b>{s['banks']}</b> banques installées · <b>{human_size(s['banks_bytes'])}</b> sur le disque<br>"
            f"Modèle d'IA : {human_size(s['model_bytes']) if s['model_bytes'] else 'pas encore téléchargé'}<br>"
            f"Dossier : {s['folder']}"
        )
        busy = self.window_.banks.busy
        self.verify_btn.setEnabled(not busy)
        self.verify_btn.setText("Mise à jour en cours…" if busy else "Vérifier et mettre à jour les banques")

    def _verify(self) -> None:
        self.window_.verify_banks()
        self.refresh_storage()

    def _remove_all(self) -> None:
        if self.window_.remove_all_sounds():
            self.refresh_storage()
