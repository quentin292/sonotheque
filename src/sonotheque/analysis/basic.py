"""Première analyse audio, rapide et locale (NumPy uniquement).

Elle mesure des descripteurs objectifs (brillance, niveau, graves,
enveloppe) et en déduit quelques caractéristiques subjectives avec une
confiance volontairement modeste. Ce sont des estimations : le modèle IA
(CLAP, étape ultérieure) les complétera et les affinera.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MAX_SECONDS = 30.0
FRAME = 2048
HOP = 1024


@dataclass
class Analysis:
    evolution: str | None = None
    articulation: str | None = None
    freq_band: str | None = None


def _scale(x: float, lo: float, hi: float) -> float:
    """Ramène x de [lo, hi] vers [1, 10]."""
    return float(np.clip(1 + 9 * (x - lo) / (hi - lo), 1, 10))


def analyse(samples: np.ndarray, sr: int) -> Analysis:
    """`samples` : tableau (n,) ou (n, canaux), valeurs entre -1 et 1."""
    x = samples.astype(np.float32)
    if x.ndim == 2:
        x = x.mean(axis=1)
    x = x[: int(MAX_SECONDS * sr)]
    if len(x) < FRAME or not np.any(x):
        return Analysis()

    n = 1 + (len(x) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(FRAME)
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(FRAME, 1 / sr)
    rms = np.sqrt(np.mean(x[idx] ** 2, axis=1))

    bands = {
        "sub": spec[:, freqs < 60].sum(),
        "grave": spec[:, (freqs >= 60) & (freqs < 250)].sum(),
        "médium": spec[:, (freqs >= 250) & (freqs < 4000)].sum(),
        "aigu": spec[:, freqs >= 4000].sum(),
    }

    a = Analysis()
    a.freq_band = max(bands, key=bands.get)

    # Enveloppe : montée, descente, impact, texture, stable.
    duration = len(x) / sr
    env = rms / (rms.max() + 1e-12)
    third = max(1, len(env) // 3)
    start, end = float(env[:third].mean()), float(env[-third:].mean())
    peak_pos = int(np.argmax(env)) / max(1, len(env) - 1)
    if peak_pos < 0.15 and end < 0.35 * env.max():
        a.evolution = "impact"
    elif end > start * 1.8 and peak_pos > 0.6:
        a.evolution = "montée"
    elif start > end * 1.8 and peak_pos < 0.4:
        a.evolution = "descente"
    elif duration > 4:
        a.evolution = "texture"
    else:
        a.evolution = "stable"
    a.articulation = "percussif" if (a.evolution == "impact" and duration < 2.5) or duration < 0.6 else "mélodique"
    return a


def analyse_file(path: str) -> tuple[Analysis, float, int, int]:
    """Analyse un fichier (pour un instrument SF2/SFZ : une note jouée). Renvoie (analyse, durée, fréquence, canaux)."""
    from sonotheque.audio.instrument import read_audio

    data, sr, duration = read_audio(path, MAX_SECONDS)
    return analyse(data, sr), duration, sr, data.shape[1]
