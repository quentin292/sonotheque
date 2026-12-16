"""Clavier MIDI USB : notes, vélocité et pédale de sustain.

Utilise python-rtmidi (pilote Windows MultiMedia). Les messages arrivent sur
un fil de rtmidi et sont renvoyés à l'interface par signaux Qt.
Si rtmidi n'est pas disponible, le MIDI est simplement désactivé.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)


def parse(message: list[int]) -> tuple[str, int, int] | None:
    """Message MIDI brut -> (« on » | « off » | « sustain », note ou 64, valeur)."""
    if not message:
        return None
    status = message[0] & 0xF0
    if status == 0x90 and len(message) >= 3:
        return ("on", message[1], message[2]) if message[2] > 0 else ("off", message[1], 0)
    if status == 0x80 and len(message) >= 2:
        return ("off", message[1], 0)
    if status == 0xB0 and len(message) >= 3 and message[1] == 64:
        return ("sustain", 64, message[2])
    return None


class MidiInput(QObject):
    note_on = Signal(int, int)
    note_off = Signal(int)
    sustain = Signal(bool)
    connected = Signal(str)  # nom du clavier, ou "" si déconnecté

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._in = None
        self.port_name = ""
        try:
            import rtmidi  # noqa: F401

            self.available = True
        except ImportError:
            self.available = False

    def ports(self) -> list[str]:
        if not self.available:
            return []
        import rtmidi

        try:
            probe = rtmidi.MidiIn()
            names = probe.get_ports()
            probe.delete()
            return names
        except Exception as exc:  # noqa: BLE001
            log.warning("MIDI indisponible : %s", exc)
            return []

    def open(self, name: str) -> bool:
        self.close()
        if not self.available or not name:
            return False
        import rtmidi

        try:
            names = self.ports()
            if name not in names:
                return False
            midi = rtmidi.MidiIn()
            midi.open_port(names.index(name))
            midi.ignore_types(sysex=True, timing=True, active_sense=True)
            midi.set_callback(self._on_message)
        except Exception as exc:  # noqa: BLE001 — clavier déjà utilisé par un autre logiciel…
            log.warning("Impossible d'ouvrir %s : %s", name, exc)
            return False
        self._in, self.port_name = midi, name
        self.connected.emit(name)
        return True

    def close(self) -> None:
        if self._in is not None:
            try:
                self._in.close_port()
                self._in.delete()
            except Exception:  # noqa: BLE001
                pass
            self._in = None
            self.port_name = ""
            self.connected.emit("")

    @property
    def is_open(self) -> bool:
        return self._in is not None

    def _on_message(self, event, _data=None) -> None:
        self.handle(event[0])

    def handle(self, message: list[int]) -> None:
        parsed = parse(message)
        if parsed is None:
            return
        kind, note, value = parsed
        if kind == "on":
            self.note_on.emit(note, value)
        elif kind == "off":
            self.note_off.emit(note)
        else:
            self.sustain.emit(value >= 64)
