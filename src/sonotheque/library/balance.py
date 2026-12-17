"""Empreinte audio d'un son (timbre et enveloppe), pour repérer les sons quasi identiques.

Le tri et l'équilibrage de la bibliothèque sont faits par `library/refonte.py`.
"""

from __future__ import annotations

import numpy as np

BANDS = 32


def fingerprint(path: str) -> np.ndarray | None:
    """Vecteur normalisé décrivant le timbre et l'enveloppe du son (10 premières secondes)."""
    import soundfile as sf

    try:
        x, sr = sf.read(path, frames=int(10 * 96000), dtype="float32", always_2d=True)
    except Exception:  # noqa: BLE001 — SF2/SFZ ou fichier illisible : pas d'empreinte
        return None
    x = x.mean(1)
    if len(x) < 256 or not np.any(x):
        return None
    n_fft = 2048
    hop = 512
    if len(x) < n_fft:
        x = np.pad(x, (0, n_fft - len(x)))
    count = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(count)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * np.hanning(n_fft), axis=1)) ** 2
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    edges = np.geomspace(30, min(16000, sr / 2), BANDS + 1)
    band = np.stack([spec[:, (freqs >= lo) & (freqs < hi)].sum(1) for lo, hi in zip(edges[:-1], edges[1:])], 1)
    logb = np.log10(band + 1e-10)
    energy = band.sum(1)
    weights = energy / (energy.sum() + 1e-12)
    mean = (logb * weights[:, None]).sum(0)
    std = np.sqrt(((logb - mean) ** 2 * weights[:, None]).sum(0))
    env = np.interp(np.linspace(0, len(energy) - 1, 16), np.arange(len(energy)), np.log10(energy + 1e-10))
    duration = np.log10(len(x) / sr + 0.01)
    vec = np.concatenate([mean - mean.mean(), 0.5 * std, 0.3 * (env - env.max()), [duration]])
    return (vec / (np.linalg.norm(vec) + 1e-9)).astype(np.float32)
