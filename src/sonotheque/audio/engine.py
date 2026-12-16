"""Moteur de jeu polyphonique : joue un son sur toutes les notes.

Comme le sampler de FL Studio : le son est transposé selon la note jouée
(rééchantillonnage), plusieurs notes peuvent être tenues en même temps,
et le relâchement d'une touche déclenche un court fondu.
Le calcul (`render`) est indépendant de la carte son, ce qui permet de le tester.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

SR = 44100
BLOCK = 256
RELEASE_S = 0.12
MAX_VOICES = 24


@dataclass
class Voice:
    note: int
    pos: float
    step: float
    gain: float
    releasing: bool = False
    release_gain: float = 1.0


class SamplerEngine:
    def __init__(self, sr: int = SR) -> None:
        self.sr = sr
        self.sample: np.ndarray | None = None  # (n, 2) float32
        self.root = 60.0
        self.voices: list[Voice] = []
        self.volume = 0.8
        self.sustain = False
        self._held: set[int] = set()
        self._lock = threading.Lock()
        self._stream = None

    # --- Instrument ---------------------------------------------------------
    def load(self, data: np.ndarray, sr: int, root: float) -> None:
        """Charge un son (n,) ou (n, canaux) avec sa note d'origine."""
        x = data.astype(np.float32)
        if x.ndim == 1:
            x = x[:, None]
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        x = x[:, :2]
        if sr != self.sr:  # remise à la fréquence du moteur
            n = int(len(x) * self.sr / sr)
            src = np.linspace(0, len(x) - 1, n)
            x = np.stack([np.interp(src, np.arange(len(x)), x[:, c]) for c in range(2)], axis=1).astype(np.float32)
        with self._lock:
            self.sample = x
            self.root = root
            self.voices.clear()

    # --- Notes --------------------------------------------------------------
    def note_on(self, note: int, velocity: int = 100) -> None:
        if self.sample is None:
            return
        step = 2 ** ((note - self.root) / 12)
        with self._lock:
            self._held.add(note)
            if len(self.voices) >= MAX_VOICES:
                self.voices.pop(0)
            self.voices.append(Voice(note, 0.0, step, (velocity / 127) ** 1.5))

    def note_off(self, note: int) -> None:
        with self._lock:
            self._held.discard(note)
            if self.sustain:
                return
            for v in self.voices:
                if v.note == note:
                    v.releasing = True

    def set_sustain(self, on: bool) -> None:
        with self._lock:
            self.sustain = on
            if not on:
                for v in self.voices:
                    if v.note not in self._held:
                        v.releasing = True

    def all_notes_off(self) -> None:
        with self._lock:
            self._held.clear()
            self.voices.clear()

    @property
    def active_notes(self) -> set[int]:
        with self._lock:
            return {v.note for v in self.voices if not v.releasing}

    # --- Calcul audio -------------------------------------------------------
    def render(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 2), dtype=np.float32)
        with self._lock:
            x = self.sample
            if x is None or not self.voices:
                return out
            n = len(x)
            decay = 1.0 / max(1, int(RELEASE_S * self.sr))
            alive = []
            for v in self.voices:
                pos = v.pos + v.step * np.arange(frames)
                valid = pos < n - 1
                if not valid.any():
                    continue
                p = pos[valid]
                i = p.astype(np.int64)
                frac = (p - i)[:, None]
                chunk = x[i] * (1 - frac) + x[i + 1] * frac
                env = np.full(len(p), v.gain, dtype=np.float32)
                if v.releasing:
                    ramp = v.release_gain - decay * np.arange(len(p))
                    env *= np.clip(ramp, 0, 1)
                    v.release_gain = float(ramp[-1]) if len(ramp) else 0.0
                out[: len(p)] += chunk * env[:, None]
                v.pos = float(pos[-1] + v.step)
                if v.pos < n - 1 and not (v.releasing and v.release_gain <= 0):
                    alive.append(v)
            self.voices = alive
        out *= self.volume
        np.clip(out, -1, 1, out=out)
        return out

    # --- Carte son ----------------------------------------------------------
    def start(self) -> None:
        """Ouvre la sortie audio (faible latence)."""
        if self._stream is not None:
            return
        import sounddevice as sd

        def callback(outdata, frames, _time, _status):
            outdata[:] = self.render(frames)

        self._stream = sd.OutputStream(samplerate=self.sr, channels=2, dtype="float32", blocksize=BLOCK,
                                       latency="low", callback=callback)
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
