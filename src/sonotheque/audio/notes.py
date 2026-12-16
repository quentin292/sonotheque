"""Noms des notes (Do Ré Mi…) et disposition du clavier d'ordinateur."""

from __future__ import annotations

from PySide6.QtCore import Qt

NOTE_NAMES = ("Do", "Do#", "Ré", "Ré#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si")


def note_name(midi: int) -> str:
    """60 -> « Do4 » (convention française : le La 440 Hz est La3 ; ici on suit FL Studio : 60 = Do5)."""
    return f"{NOTE_NAMES[midi % 12]}{midi // 12}"


def frequency(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


K = Qt.Key
# Clavier AZERTY, à la manière de FL Studio. Valeur = décalage en demi-tons par rapport au Do de l'octave choisie.
# Rangée du haut : A Z E R T Y U = Do Ré Mi Fa Sol La Si, puis I O P = Do Ré Mi de l'octave suivante.
# Rangée des chiffres : les dièses (é " ( - è puis ç à).
# Rangée du bas : W X C V B N , = Do Ré Mi Fa Sol La Si de l'octave inférieure, dièses sur S D G H J.
KEYMAP: dict[int, int] = {
    K.Key_A: 0, K.Key_Z: 2, K.Key_E: 4, K.Key_R: 5, K.Key_T: 7, K.Key_Y: 9, K.Key_U: 11,
    K.Key_I: 12, K.Key_O: 14, K.Key_P: 16,
    K.Key_Eacute: 1, K.Key_QuoteDbl: 3, K.Key_ParenLeft: 6, K.Key_Minus: 8, K.Key_Egrave: 10,
    K.Key_Ccedilla: 13, K.Key_Agrave: 15,
    # Mêmes touches physiques sur un clavier QWERTY (chiffres sans Maj)
    K.Key_2: 1, K.Key_3: 3, K.Key_5: 6, K.Key_6: 8, K.Key_7: 10, K.Key_9: 13, K.Key_0: 15,
    K.Key_W: -12, K.Key_X: -10, K.Key_C: -8, K.Key_V: -7, K.Key_B: -5, K.Key_N: -3, K.Key_Comma: -1,
    K.Key_S: -11, K.Key_D: -9, K.Key_G: -6, K.Key_H: -4, K.Key_J: -2,
}

# Libellé de touche affiché sur le clavier à l'écran (décalage -> touche AZERTY)
KEY_LABELS: dict[int, str] = {
    0: "A", 2: "Z", 4: "E", 5: "R", 7: "T", 9: "Y", 11: "U", 12: "I", 14: "O", 16: "P",
    1: "é", 3: '"', 6: "(", 8: "-", 10: "è", 13: "ç", 15: "à",
    -12: "W", -10: "X", -8: "C", -7: "V", -5: "B", -3: "N", -1: ",",
    -11: "S", -9: "D", -6: "G", -4: "H", -2: "J",
}
