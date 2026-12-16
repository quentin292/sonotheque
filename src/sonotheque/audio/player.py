"""Pré-écoute des samples et FX.

Lecture via sounddevice (PortAudio, WASAPI sous Windows). Le fichier est
lu à la demande : rien n'est gardé en mémoire après l'écoute.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class PlayerUnavailable(RuntimeError):
    pass


class Player:
    def __init__(self) -> None:
        self._sd = None
        self.current: str | None = None
        self.duration: float = 0.0

    def _backend(self):
        if self._sd is None:
            try:
                import sounddevice as sd
            except (ImportError, OSError) as exc:
                raise PlayerUnavailable("Aucune sortie audio disponible.") from exc
            self._sd = sd
        return self._sd

    def play(self, path: str) -> float:
        """Joue le fichier depuis le début. Renvoie sa durée en secondes."""
        from sonotheque.audio.instrument import read_audio

        sd = self._backend()
        data, sr, _ = read_audio(path)  # instrument SF2/SFZ : on écoute une note de l'instrument
        sd.stop()
        sd.play(data, sr)
        self.current = path
        self.duration = len(data) / sr
        return self.duration

    def stop(self) -> None:
        if self._sd is not None:
            self._sd.stop()
        self.current = None
