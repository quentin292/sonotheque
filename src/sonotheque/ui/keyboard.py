"""Clavier : jouer le son sélectionné sur toutes les notes, avec le clavier du PC ou la souris.

Bouton « Clavier PC » pour activer/désactiver, octave − / +, vélocité,
sustain, et un clavier à l'écran qui montre les notes jouées (Do Ré Mi…)
et la touche du PC correspondante (A = Do, Z = Ré…).
"""

from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPen
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QWidget

from sonotheque.audio import instrument as ins
from sonotheque.audio.engine import SamplerEngine
from sonotheque.audio.midi import MidiInput
from sonotheque.audio.notes import KEY_LABELS, KEYMAP, NOTE_NAMES, note_name
from sonotheque.ui import theme

log = logging.getLogger(__name__)
WHITE = (0, 2, 4, 5, 7, 9, 11)
BLACK_AFTER = {0: 1, 2: 3, 5: 6, 7: 8, 9: 10}


class PianoWidget(QWidget):
    """Clavier à l'écran sur 3 octaves (octave du bas du clavier PC à l'octave du haut)."""

    pressed = Signal(int)
    released = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.base = 48  # premier Do affiché
        self.home = 60  # Do joué par la touche A
        self.active: set[int] = set()
        self.setMinimumHeight(74)
        self.setMinimumWidth(420)
        self._mouse_note: int | None = None

    def set_range(self, home: int) -> None:
        self.home = home
        self.base = home - 12
        self.update()

    def set_active(self, notes: set[int]) -> None:
        if notes != self.active:
            self.active = set(notes)
            self.update()

    def _layout(self):
        whites = [self.base + 12 * o + w for o in range(3) for w in WHITE] + [self.base + 36]
        ww = self.width() / len(whites)
        h = self.height()
        keys = []
        for i, n in enumerate(whites):
            keys.append((n, QRectF(i * ww, 0, ww, h), False))
        blacks = []
        for i, n in enumerate(whites[:-1]):
            if n % 12 in BLACK_AFTER:
                blacks.append((n + 1, QRectF((i + 1) * ww - ww * 0.32, 0, ww * 0.64, h * 0.6), True))
        return keys, blacks

    def note_at(self, pos) -> int | None:
        keys, blacks = self._layout()
        for n, r, _ in blacks + keys:
            if r.contains(pos):
                return n
        return None

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        keys, blacks = self._layout()
        small = QFont(self.font())
        small.setPointSizeF(7)
        p.setFont(small)
        for n, r, _ in keys:
            on = n in self.active
            p.setPen(QPen(QColor("#0f1214"), 1))
            p.setBrush(QColor(theme.ACCENT if on else "#d9dee1"))
            p.drawRoundedRect(r.adjusted(0.5, 0, -0.5, 0), 2, 2)
            p.setPen(QColor("#20262a"))
            label = NOTE_NAMES[n % 12] + (str(n // 12) if n % 12 == 0 else "")
            p.drawText(r.adjusted(0, 0, 0, -16), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, label)
            key = KEY_LABELS.get(n - self.home)
            if key:
                p.setPen(QColor("#5d676d"))
                p.drawText(r.adjusted(0, 0, 0, -3), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, key)
        for n, r, _ in blacks:
            on = n in self.active
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT if on else "#1b2024"))
            p.drawRoundedRect(r, 2, 2)
            key = KEY_LABELS.get(n - self.home)
            if key:
                p.setPen(QColor("#9ba5ab"))
                p.drawText(r.adjusted(0, 0, 0, -3), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, key)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        n = self.note_at(e.position())
        if n is not None:
            self._mouse_note = n
            self.pressed.emit(n)

    def mouseReleaseEvent(self, _e) -> None:  # noqa: N802
        if self._mouse_note is not None:
            self.released.emit(self._mouse_note)
            self._mouse_note = None


class KeyboardPanel(QWidget):
    """Commandes du clavier + clavier à l'écran + interception des touches du PC."""

    message = Signal(str)

    def __init__(self, engine: SamplerEngine | None = None) -> None:
        super().__init__()
        self.engine = engine or SamplerEngine()
        self.octave = 5  # A = Do5 (convention FL Studio : Do5 = note MIDI 60)
        self.velocity = 100
        self._held_keys: dict[int, int] = {}
        self._audio_ok: bool | None = None
        self.instrument_name: str | None = None

        self.setObjectName("keysPanel")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton("⌨  Clavier PC")
        self.toggle.setObjectName("toggle")
        self.toggle.setCheckable(True)
        self.toggle.setToolTip("Joue le son sélectionné avec le clavier de l'ordinateur : A = Do, Z = Ré, E = Mi…")
        self.toggle.toggled.connect(self._on_toggle)
        self.down = QPushButton("−")
        self.up = QPushButton("+")
        for b in (self.down, self.up):
            b.setFixedWidth(30)
            b.setObjectName("small")
        self.down.setToolTip("Octave inférieure")
        self.up.setToolTip("Octave supérieure")
        self.down.clicked.connect(lambda: self.set_octave(self.octave - 1))
        self.up.clicked.connect(lambda: self.set_octave(self.octave + 1))
        self.octave_label = QLabel()
        self.octave_label.setObjectName("muted")
        self.vel = QSlider(Qt.Orientation.Horizontal)
        self.vel.setRange(1, 127)
        self.vel.setValue(self.velocity)
        self.vel.setFixedWidth(80)
        self.vel.setToolTip("Vélocité (force de frappe)")
        self.vel.setAccessibleName("Vélocité")
        self.vel.valueChanged.connect(lambda v: setattr(self, "velocity", v))
        self.sustain = QPushButton("Sustain")
        self.sustain.setObjectName("toggle")
        self.sustain.setCheckable(True)
        self.sustain.toggled.connect(self.engine.set_sustain)
        self.piano = PianoWidget()
        self.piano.pressed.connect(self.note_on)
        self.piano.released.connect(self.note_off)
        self.info = QLabel("Sélectionne un son pour le jouer")
        self.info.setObjectName("muted")
        self.info.setMinimumWidth(170)
        self.info.setMaximumWidth(240)
        self.info.setWordWrap(True)
        # SoundFont : choix du son (préréglage) parmi ceux du fichier
        self.preset = QComboBox()
        self.preset.setToolTip("Sons contenus dans cette SoundFont")
        self.preset.setMaximumWidth(220)
        self.preset.hide()
        self.preset.activated.connect(self._on_preset)
        # Clavier MIDI USB
        self.midi = MidiInput(self)
        self.midi_box = _MidiCombo(self)
        self.midi_box.setToolTip(
            "Clavier MIDI USB. Il est libéré dès que tu passes sur FL Studio, pour qu'il puisse l'utiliser."
        )
        self.midi_box.setMaximumWidth(200)
        self.midi_box.activated.connect(self._on_midi_choice)
        self.midi.note_on.connect(self.note_on)
        self.midi.note_off.connect(self.note_off)
        self.midi.sustain.connect(self.sustain.setChecked)
        self.midi.connected.connect(self._on_midi_connected)
        self.midi_box.refresh()
        if not self.midi.available:
            self.midi_box.setEnabled(False)
            self.midi_box.setToolTip("MIDI indisponible sur cet ordinateur.")
        for w in (self.toggle, self.midi_box, self.down, self.octave_label, self.up, QLabel("Vél."), self.vel, self.sustain):
            lay.addWidget(w)
        lay.addWidget(self.piano, 1)
        lay.addWidget(self.preset)
        lay.addWidget(self.info)
        self.set_octave(self.octave)
        self.path: str | None = None

    # --- Réglages ----------------------------------------------------------
    def set_octave(self, octave: int) -> None:
        self.octave = max(1, min(8, octave))
        self.octave_label.setText(f"Octave {self.octave}")
        self.piano.set_range(12 * self.octave)

    def _ensure_audio(self) -> bool:
        if self._audio_ok is None:
            try:
                self.engine.start()
                self._audio_ok = True
            except Exception as exc:  # noqa: BLE001 — pas de carte son
                log.warning("Sortie audio indisponible : %s", exc)
                self._audio_ok = False
                self.message.emit("Aucune sortie audio disponible pour le clavier.")
        return self._audio_ok

    def _on_toggle(self, on: bool) -> None:
        if on:
            self._ensure_audio()
            self.message.emit("Clavier PC activé : A Z E R T Y U = Do Ré Mi Fa Sol La Si.")
        else:
            self.all_off()

    @property
    def active(self) -> bool:
        """Le son sélectionné doit-il être chargé comme instrument (clavier PC ou MIDI en service) ?"""
        return self.toggle.isChecked() or self.midi.is_open

    # --- MIDI ----------------------------------------------------------------
    def _on_midi_choice(self, index: int) -> None:
        name = self.midi_box.itemData(index) or ""
        QSettings().setValue("midi/port", name)
        if not name:
            self.midi.close()
            return
        if self.midi.open(name):
            self._ensure_audio()
            self.message.emit(f"Clavier MIDI connecté : {name}.")
        else:
            self.message.emit(f"Impossible d'ouvrir « {name} » : il est peut-être utilisé par un autre logiciel.")
            self.midi_box.refresh()

    def _on_midi_connected(self, name: str) -> None:
        self.midi_box.refresh()
        if name:
            self.midi_opened.emit()

    midi_opened = Signal()

    def resume_midi(self) -> None:
        """Rouvre le clavier MIDI choisi (quand la fenêtre redevient active)."""
        name = QSettings().value("midi/port", "", type=str)
        if name and not self.midi.is_open and name in self.midi.ports():
            self.midi.open(name)

    def release_midi(self) -> None:
        """Libère le clavier MIDI (quand on passe sur FL Studio) sans oublier le choix."""
        if self.midi.is_open:
            self.all_off()
            self.midi.close()

    # --- Instrument --------------------------------------------------------
    def _on_preset(self, index: int) -> None:
        if self.path:
            self.load_sound(self.path, self.instrument_name or "", preset=index)

    def load_sound(self, path: str, name: str, preset: int = 0) -> None:
        """Charge le son comme instrument (SF2/SFZ : multi-échantillons ; sinon détecte la note d'origine)."""
        import soundfile as sf

        from sonotheque.audio.pitch import detect_midi

        self.path = path
        if ins.is_instrument(path):
            try:
                inst = ins.load(path, preset)
            except Exception as exc:  # noqa: BLE001
                self.preset.hide()
                self.info.setText(f"Impossible de charger : {exc}")
                return
            self.engine.set_instrument(inst)
            self.instrument_name = name
            self.preset.blockSignals(True)
            self.preset.clear()
            self.preset.addItems(inst.presets)
            self.preset.setCurrentIndex(inst.preset_index)
            self.preset.blockSignals(False)
            self.preset.setVisible(len(inst.presets) > 1)
            lo, hi = inst.key_range
            kind = "SoundFont" if inst.kind == "sf2" else "SFZ"
            self.info.setText(f"{name}\n{kind} · {len(inst.zones)} échantillons · {note_name(lo)} à {note_name(hi)}")
            return
        self.preset.hide()

        try:
            info = sf.info(path)
            data, sr = sf.read(path, frames=int(min(info.frames, info.samplerate * 20)), dtype="float32", always_2d=True)
        except Exception as exc:  # noqa: BLE001
            self.info.setText(f"Impossible de charger : {exc}")
            return
        midi = detect_midi(data, sr)
        root = round(midi) if midi is not None else 60
        self.engine.load(data, sr, root)
        self.instrument_name = name
        origin = f"note d'origine {note_name(root)}" if midi is not None else "hauteur non détectée (joué tel quel sur Do5)"
        self.info.setText(f"{name}\n{origin}")

    # --- Notes -------------------------------------------------------------
    def note_on(self, note: int, velocity: int | None = None) -> None:
        if self.engine.instrument is None:
            self.message.emit("Sélectionne d'abord un son dans la liste.")
            return
        if self._ensure_audio():
            self.engine.note_on(note, self.velocity if velocity is None else velocity)
        self.piano.set_active(self.piano.active | {note})

    def note_off(self, note: int) -> None:
        self.engine.note_off(note)
        self.piano.set_active(self.piano.active - {note})

    def all_off(self) -> None:
        self.engine.all_notes_off()
        self._held_keys.clear()
        self.piano.set_active(set())

    # --- Clavier de l'ordinateur ---------------------------------------------
    def handle_key(self, event: QKeyEvent, pressed: bool) -> bool:
        """Renvoie True si la touche a été utilisée pour jouer."""
        if not self.toggle.isChecked() or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        key = event.key()
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown) and pressed:
            self.set_octave(self.octave + (1 if key == Qt.Key.Key_PageUp else -1))
            return True
        if key not in KEYMAP:
            return False
        if event.isAutoRepeat():
            return True
        if pressed:
            if key not in self._held_keys:
                note = 12 * self.octave + KEYMAP[key]
                self._held_keys[key] = note
                self.note_on(note)
        else:
            note = self._held_keys.pop(key, None)
            if note is not None:
                self.note_off(note)
        return True

    def shutdown(self) -> None:
        self.all_off()
        self.midi.close()
        self.engine.stop()


class _MidiCombo(QComboBox):
    """Liste des claviers MIDI, mise à jour à chaque ouverture (clavier branché en cours de route)."""

    def __init__(self, panel: KeyboardPanel) -> None:
        super().__init__()
        self.panel = panel

    def refresh(self) -> None:
        self.blockSignals(True)
        self.clear()
        self.addItem("MIDI : aucun", "")
        for name in self.panel.midi.ports():
            self.addItem(f"MIDI : {name}", name)
        current = self.panel.midi.port_name
        self.setCurrentIndex(max(0, self.findData(current)) if current else 0)
        self.blockSignals(False)

    def showPopup(self) -> None:  # noqa: N802
        self.refresh()
        super().showPopup()


class KeyFilter(QObject):
    """Intercepte les touches pour le clavier PC, sauf pendant la saisie de texte."""

    def __init__(self, panel: KeyboardPanel) -> None:
        super().__init__()
        self.panel = panel

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and not isinstance(obj, QLineEdit):
            from PySide6.QtWidgets import QApplication

            if isinstance(QApplication.focusWidget(), QLineEdit):
                return False
            return self.panel.handle_key(event, event.type() == QEvent.Type.KeyPress)
        return False


__all__ = ["KeyFilter", "KeyboardPanel", "PianoWidget", "np"]
