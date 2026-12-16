"""Première analyse audio, rapide et locale (NumPy uniquement).

Elle mesure des descripteurs objectifs (brillance, niveau, graves,
enveloppe) et en déduit quelques caractéristiques subjectives avec une
confiance volontairement modeste. Ce sont des estimations : le modèle IA
(CLAP, étape ultérieure) les complétera et les affinera.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

MAX_SECONDS = 30.0
FRAME = 2048
HOP = 1024


@dataclass
class Analysis:
    traits: dict[str, tuple[float, float]] = field(default_factory=dict)  # trait -> (1..10, confiance)
    evolution: str | None = None
    articulation: str | None = None
    freq_band: str | None = None


def _scale(x: float, lo: float, hi: float) -> float:
    """Ramène x de [lo, hi] vers [1, 10]."""
    return float(np.clip(1 + 9 * (x - lo) / (hi - lo), 1, 10))


def analyse(samples: np.ndarray, sr: int) -> Analysis:
    """`samples` : tableau (n,) ou (n, canaux), valeurs entre -1 et 1."""
    x = samples.astype(np.float32)
    stereo_width = None
    if x.ndim == 2:
        if x.shape[1] >= 2:
            mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
            stereo_width = float(np.sqrt(np.mean(side**2)) / (np.sqrt(np.mean(mid**2)) + 1e-9))
        x = x.mean(axis=1)
    x = x[: int(MAX_SECONDS * sr)]
    if len(x) < FRAME or not np.any(x):
        return Analysis()

    n = 1 + (len(x) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(FRAME)
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freqs = np.fft.rfftfreq(FRAME, 1 / sr)
    energy = spec.sum(axis=1) + 1e-12
    rms = np.sqrt(np.mean(x[idx] ** 2, axis=1))

    weights = energy / energy.sum()
    centroid = float(((spec * freqs).sum(axis=1) / energy) @ weights)
    low_ratio = float(spec[:, freqs < 150].sum() / energy.sum())
    bands = {
        "sub": spec[:, freqs < 60].sum(),
        "grave": spec[:, (freqs >= 60) & (freqs < 250)].sum(),
        "médium": spec[:, (freqs >= 250) & (freqs < 4000)].sum(),
        "aigu": spec[:, freqs >= 4000].sum(),
    }
    flatness = float(np.mean(np.exp(np.mean(np.log(spec + 1e-12), axis=1)) / (np.mean(spec, axis=1) + 1e-12)))
    level_db = float(20 * np.log10(np.sqrt(np.mean(x**2)) + 1e-9))
    peak = float(np.max(np.abs(x)) + 1e-9)
    crest_db = float(20 * np.log10(peak / (np.sqrt(np.mean(x**2)) + 1e-9)))

    a = Analysis()
    a.freq_band = max(bands, key=bands.get)
    brightness = _scale(np.log10(max(centroid, 50)), np.log10(200), np.log10(6000))
    a.traits["Luminosité"] = (brightness, 0.6)
    a.traits["Énergie"] = (_scale(level_db, -40, -8), 0.5)
    a.traits["Puissance"] = (_scale(0.5 * _scale(level_db, -36, -6) + 0.5 * _scale(low_ratio, 0.05, 0.6), 1, 10), 0.4)
    # Son dense, bruité et peu dynamique (saturé) = plus agressif.
    aggr = 0.4 * _scale(flatness, 0.01, 0.4) + 0.3 * _scale(-crest_db, -24, -6) + 0.3 * brightness
    a.traits["Agressivité"] = (float(np.clip(aggr, 1, 10)), 0.35)
    if stereo_width is not None:
        a.traits["Spatialisation"] = (_scale(stereo_width, 0.0, 0.8), 0.4)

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
    a.traits["Tension"] = ((7.5, 0.35) if a.evolution == "montée" else (4.0, 0.2))
    return a


def analyse_file(path: str) -> tuple[Analysis, float, int, int]:
    """Analyse un fichier. Renvoie (analyse, durée, fréquence, canaux)."""
    import soundfile as sf

    info = sf.info(path)
    frames = int(min(info.frames, MAX_SECONDS * info.samplerate))
    data, sr = sf.read(path, frames=frames, dtype="float32", always_2d=True)
    return analyse(data, sr), info.duration, info.samplerate, info.channels
