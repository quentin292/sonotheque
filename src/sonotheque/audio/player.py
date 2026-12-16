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

    def play(self, path: str, tune_to: int | None = None) -> float:
        """Joue le fichier depuis le début. Renvoie sa durée en secondes.

        `tune_to` (note MIDI, 60 = Do 5) : un son mélodique est transposé sur cette note,
        comme le fait le Sampler de FL Studio. Sans hauteur détectable, il est joué tel quel.
        """
        from sonotheque.audio.instrument import is_instrument, read_audio

        sd = self._backend()
        data, sr, _ = read_audio(path)  # instrument SF2/SFZ : on écoute une note de l'instrument (Do 5)
        if tune_to is not None and not is_instrument(path):
            data = transpose_to(data, sr, tune_to)
        sd.stop()
        sd.play(data, sr)
        self.current = path
        self.duration = len(data) / sr
        return self.duration

    def stop(self) -> None:
        if self._sd is not None:
            self._sd.stop()
        self.current = None


MAX_SHIFT = 36  # demi-tons


def transpose_to(data, sr: int, note: int):
    """Transpose (en changeant la vitesse, comme un sampler) pour que le son joue `note`."""
    import numpy as np

    from sonotheque.audio.pitch import detect_midi

    midi = detect_midi(data[: int(sr * 3)], sr)
    if midi is None:
        return data
    shift = note - midi
    if abs(shift) < 0.05 or abs(shift) > MAX_SHIFT:
        return data
    step = 2 ** (shift / 12)
    n = int(len(data) / step)
    if n < 2:
        return data
    pos = np.arange(n) * step
    src = np.arange(len(data))
    return np.stack([np.interp(pos, src, data[:, c]) for c in range(data.shape[1])], axis=1).astype("float32")
