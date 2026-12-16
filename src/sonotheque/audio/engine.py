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

from sonotheque.audio.instrument import Instrument, Zone, from_sample

SR = 44100
BLOCK = 256
MAX_VOICES = 24


@dataclass
class Voice:
    note: int
    zone: Zone
    pos: float
    step: float
    gain_l: float
    gain_r: float
    releasing: bool = False
    release_gain: float = 1.0


class SamplerEngine:
    def __init__(self, sr: int = SR) -> None:
        self.sr = sr
        self.instrument: Instrument | None = None
        self.voices: list[Voice] = []
        self.volume = 0.8
        self.sustain = False
        self._held: set[int] = set()
        self._lock = threading.Lock()
        self._stream = None

    # --- Instrument ---------------------------------------------------------
    @property
    def sample(self) -> np.ndarray | None:
        """Premier échantillon de l'instrument (None si rien n'est chargé)."""
        return self.instrument.zones[0].data if self.instrument and self.instrument.zones else None

    @property
    def root(self) -> float:
        return self.instrument.zones[0].root if self.instrument and self.instrument.zones else 60.0

    def load(self, data: np.ndarray, sr: int, root: float) -> None:
        """Charge un simple son (n,) ou (n, canaux) avec sa note d'origine."""
        self.set_instrument(from_sample(data, sr, root))

    def set_instrument(self, instrument: Instrument) -> None:
        with self._lock:
            self.instrument = instrument
            self.voices.clear()

    # --- Notes --------------------------------------------------------------
    def note_on(self, note: int, velocity: int = 100) -> None:
        inst = self.instrument
        if inst is None:
            return
        zones = inst.zones_for(note, max(1, min(127, velocity)))
        if not zones and inst.kind == "sample":
            zones = inst.zones
        vel = (velocity / 127) ** 1.5
        for z in zones:
            z.data  # noqa: B018 — lecture éventuelle du fichier hors du verrou audio
        with self._lock:
            self._held.add(note)
            for z in zones:
                if len(self.voices) >= MAX_VOICES:
                    self.voices.pop(0)
                step = 2 ** ((note - z.root) / 12) * z.sr / self.sr
                gain = vel * z.gain
                if z.data.shape[1] == 1:  # mono : panoramique à puissance constante
                    angle = (z.pan + 1) * np.pi / 4
                    gl, gr = gain * np.cos(angle) * 1.4142, gain * np.sin(angle) * 1.4142
                else:
                    gl = gain * min(1.0, 1 - z.pan)
                    gr = gain * min(1.0, 1 + z.pan)
                self.voices.append(Voice(note, z, 0.0, step, float(gl), float(gr)))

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
            if not self.voices:
                return out
            alive = []
            idx = np.arange(frames)
            for v in self.voices:
                x = v.zone.data
                n = len(x)
                pos = v.pos + v.step * idx
                if v.zone.loop is not None:
                    ls, le = v.zone.loop
                    over = pos >= le
                    if over.any():
                        pos[over] = ls + np.mod(pos[over] - ls, le - ls)
                valid = pos < n - 1
                if not valid.any():
                    continue
                p = pos[valid]
                i = p.astype(np.int64)
                frac = (p - i)[:, None]
                chunk = x[i] * (1 - frac) + x[i + 1] * frac
                env = np.ones(len(p), dtype=np.float32)
                if v.releasing:
                    decay = 1.0 / max(1, int(v.zone.release * self.sr))
                    ramp = v.release_gain - decay * np.arange(len(p))
                    env = np.clip(ramp, 0, 1).astype(np.float32)
                    v.release_gain = float(ramp[-1]) if len(ramp) else 0.0
                k = len(p)
                if chunk.shape[1] == 1:
                    mono = chunk[:, 0] * env
                    out[:k, 0] += mono * v.gain_l
                    out[:k, 1] += mono * v.gain_r
                else:
                    out[:k, 0] += chunk[:, 0] * env * v.gain_l
                    out[:k, 1] += chunk[:, 1] * env * v.gain_r
                last = float(v.pos + v.step * frames)
                if v.zone.loop is not None and last >= v.zone.loop[1]:
                    ls, le = v.zone.loop
                    last = ls + (last - ls) % (le - ls)
                v.pos = last
                if valid.all() and v.pos < n - 1 and not (v.releasing and v.release_gain <= 0):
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
