"""Détection de la hauteur d'un son (note d'origine), par autocorrélation (méthode YIN simplifiée).

Si le son n'a pas de hauteur claire (bruit, percussion), on le dit : None.
"""

from __future__ import annotations

import math

import numpy as np


def detect_midi(samples: np.ndarray, sr: int, fmin: float = 30.0, fmax: float = 2000.0) -> float | None:
    x = samples.mean(axis=1) if samples.ndim == 2 else samples
    x = x.astype(np.float64)
    if len(x) < sr // 10:
        return None
    # Analyse sur la partie la plus forte (après l'attaque), 200 ms maximum.
    n = min(len(x), int(0.2 * sr))
    hop = n // 2
    energies = [np.sum(x[i : i + n] ** 2) for i in range(0, max(1, len(x) - n), max(1, hop))]
    start = int(np.argmax(energies)) * hop
    frame = x[start : start + n]
    frame = frame - frame.mean()
    if not np.any(frame):
        return None
    tau_min, tau_max = int(sr / fmax), min(int(sr / fmin), len(frame) // 2)
    if tau_max <= tau_min + 2:
        return None
    # Fonction de différence cumulée normalisée (YIN)
    w = len(frame) - tau_max
    d = np.array([np.sum((frame[:w] - frame[t : t + w]) ** 2) for t in range(tau_max)])
    cmnd = np.ones_like(d)
    cumsum = np.cumsum(d[1:])
    cmnd[1:] = d[1:] * np.arange(1, tau_max) / np.where(cumsum == 0, 1, cumsum)
    below = np.where(cmnd[tau_min:] < 0.15)[0]
    if len(below) == 0:
        return None  # pas de hauteur fiable
    tau = tau_min + below[0]
    while tau + 1 < tau_max and cmnd[tau + 1] < cmnd[tau]:
        tau += 1
    # Interpolation parabolique
    if 0 < tau < tau_max - 1:
        a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
        denom = a - 2 * b + c
        tau = tau + (0.5 * (a - c) / denom if denom else 0)
    f0 = sr / tau
    return 69 + 12 * math.log2(f0 / 440.0)
