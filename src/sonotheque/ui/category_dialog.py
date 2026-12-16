"""Corriger les catégories d'un ou plusieurs sons à la main."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from sonotheque.search.categories import CATEGORY_TREE


class CategoryDialog(QDialog):
    """Arbre à cocher des catégories. Ton choix remplace celui du nom de fichier et de l'IA."""

    RESET = 2  # code de retour : revenir au classement automatique

    def __init__(self, title: str, checked: set[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Modifier les catégories")
        self.resize(380, 560)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(title, objectName="title", wordWrap=True))
        v.addWidget(
            QLabel(
                "Coche une ou plusieurs catégories. Ton choix l'emporte sur le nom du fichier et sur l'IA.",
                objectName="muted",
                wordWrap=True,
            )
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.items: dict[str, QTreeWidgetItem] = {}
        for parent, children in CATEGORY_TREE.items():
            top = QTreeWidgetItem(self.tree, [parent])
            self._checkable(top, parent in checked)
            self.items[parent] = top
            for child in children:
                it = QTreeWidgetItem(top, [child])
                self._checkable(it, child in checked)
                self.items[child] = it
            top.setExpanded(parent in checked or any(c in checked for c in children))
        v.addWidget(self.tree, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        reset = QPushButton("Classement automatique")
        reset.setToolTip("Oublie ton choix : le nom du fichier et l'IA décident à nouveau")
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(lambda: self.done(self.RESET))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    @staticmethod
    def _checkable(it: QTreeWidgetItem, on: bool) -> None:
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def selected(self) -> list[str]:
        return [name for name, it in self.items.items() if it.checkState(0) == Qt.CheckState.Checked]

    def set_checked(self, names: set[str]) -> None:
        for name, it in self.items.items():
            it.setCheckState(0, Qt.CheckState.Checked if name in names else Qt.CheckState.Unchecked)
