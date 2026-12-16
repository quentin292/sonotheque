"""Contrôle qualité d'un son : on écarte ce qui sonne mal et on classe le reste.

Mesures faites sur le fichier (10 premières secondes) :

- **format** : fréquence d'échantillonnage, résolution (8, 16, 24 bits,
  flottant), compression avec perte (MP3, Vorbis) ;
- **niveau** : crête trop basse (son quasi muet) ;
- **saturation** : échantillons collés au maximum ;
- **silence au début** : le son doit partir tout de suite quand on le
  déclenche dans FL Studio ;
- **souffle** : écart entre le corps du son et le bruit de fond ;
- **bande passante** : un son étouffé (vieil échantillon, MP3, rééchantillonné
  bas) n'a plus d'aigus du tout ;
- **décalage continu** (DC offset).

Chaque son reçoit une note de 0 à 1. Les défauts rédhibitoires le font
écarter (`ok = False`).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

QUALITY_VERSION = 1
LOSSY = {"MPEG_LAYER_III", "MPEG_LAYER_II", "MPEG_LAYER_I", "VORBIS", "OPUS"}
BITS = {"PCM_S8": 8, "PCM_U8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "FLOAT": 32, "DOUBLE": 32,
        "ALAC_16": 16, "ALAC_24": 24}


@dataclass
class Quality:
    score: float
    ok: bool
    reasons: list[str]

    def as_tuple(self) -> tuple[float, bool]:
        return self.score, self.ok


def _frames_rms(x: np.ndarray, sr: int, win: float = 0.02) -> np.ndarray:
    n = max(int(sr * win), 32)
    count = len(x) // n
    if count == 0:
        return np.array([float(np.sqrt(np.mean(x**2)))])
    return np.sqrt(np.mean(x[: count * n].reshape(count, n) ** 2, axis=1))


def _flatness(win: np.ndarray) -> float:
    """Platitude spectrale (0 = son tonal, 1 = bruit blanc), mesurée de 200 Hz à 16 kHz."""
    spec = np.abs(np.fft.rfft(win * np.hanning(len(win)))) ** 2 + 1e-20
    n = len(spec)
    band = spec[n // 120 : n * 2 // 3]
    return float(np.exp(np.mean(np.log(band))) / np.mean(band))


def measure(path: str, bass: bool = False, check_start: bool = True, check_noise: bool = True) -> Quality:
    """Évalue un fichier audio.

    `bass` : son grave, dont l'absence d'aigus est normale. `check_start` et
    `check_noise` sont désactivés pour les FX et ambiances (montées
    progressives, textures de bruit voulues).
    """
    import soundfile as sf

    try:
        info = sf.info(path)
        x, sr = sf.read(path, frames=int(10 * info.samplerate), dtype="float32", always_2d=True)
    except Exception:  # noqa: BLE001 — illisible
        return Quality(0.0, False, ["illisible"])
    reasons: list[str] = []
    ok = True
    score = 1.0
    bits = BITS.get(info.subtype, 16)
    if info.subtype in LOSSY:
        score -= 0.25
        reasons.append("compressé avec perte")
    if bits <= 8:
        ok = False
        reasons.append("8 bits")
    elif bits >= 24:
        score += 0.05
    if sr < 22050:
        ok = False
        reasons.append(f"{sr} Hz")
    elif sr < 44100:
        score -= 0.2
        reasons.append(f"{sr} Hz")

    mono = x.mean(1)
    if len(mono) < int(0.03 * sr):
        return Quality(0.0, False, reasons + ["trop court"])
    peak = float(np.max(np.abs(x)))
    if peak < 10 ** (-50 / 20):
        return Quality(0.0, False, reasons + ["quasi muet"])
    peak_db = 20 * np.log10(peak)
    if peak_db < -24:
        score -= 0.1
        reasons.append("niveau faible")

    # Saturation : échantillons à la crête absolue sur plusieurs points de suite.
    hot = np.abs(x).max(1) >= 0.999
    if hot.any():
        runs = np.diff(np.flatnonzero(np.diff(np.concatenate([[0], hot.astype(np.int8), [0]]))))[::2]
        clipped = int(np.sum(runs[runs >= 3]))
        frac = clipped / len(hot)
        if frac > 0.002:
            ok = False
            reasons.append("saturé")
        elif clipped:
            score -= 0.15
            reasons.append("légère saturation")

    # Silence au début.
    env = _frames_rms(mono, sr, 0.005)
    start = int(np.argmax(env > peak * 10 ** (-40 / 20)))
    lead = start * 0.005
    if not check_start:
        pass
    elif lead > 0.25:
        ok = False
        reasons.append("silence au début")
    elif lead > 0.06:
        score -= 0.1
        reasons.append("démarre en retard")

    # Souffle : la fenêtre la plus calme (après l'attaque) est-elle un bruit large bande audible ?
    # Ignoré pour les sons faits de bruit (hi-hats, risers, shakers…) et les FX.
    if check_noise and len(mono) > int(0.4 * sr):
        w = int(0.1 * sr)
        hop = w // 2
        count = 1 + (len(mono) - w) // hop
        idx = np.arange(w)[None, :] + hop * np.arange(count)[:, None]
        wins = mono[idx]
        levels = np.sqrt(np.mean(wins**2, axis=1)) + 1e-12
        loud = int(np.argmax(levels))
        after = levels[loud + 1 : max(loud + 2, count - 1)]
        if len(after):
            quiet = loud + 1 + int(np.argmin(after))
            if _flatness(wins[loud]) < 0.25:
                rel = 20 * np.log10(levels[quiet] / peak)
                flat = _flatness(wins[quiet])
                if flat > 0.35 and rel > -50:
                    ok = False
                    reasons.append("souffle")
                elif flat > 0.35 and rel > -66:
                    score -= 0.15
                    reasons.append("bruit de fond")

    # Bande passante : fréquence sous laquelle se trouvent 99,5 % de l'énergie, et présence d'aigus.
    n_fft = 4096
    seg = mono[: min(len(mono), sr * 3)]
    if len(seg) >= n_fft:
        hop = n_fft // 2
        count = 1 + (len(seg) - n_fft) // hop
        idx = np.arange(n_fft)[None, :] + hop * np.arange(count)[:, None]
        spec = (np.abs(np.fft.rfft(seg[idx] * np.hanning(n_fft), axis=1)) ** 2).mean(0)
        freqs = np.fft.rfftfreq(n_fft, 1 / sr)
        spec_db = 10 * np.log10(spec / (spec.max() + 1e-20) + 1e-20)
        audible = freqs[spec_db > -70]
        top = float(audible.max()) if len(audible) else 0.0
        if not bass:
            if top < 6000:
                score -= 0.3
                reasons.append("étouffé")
            elif top < 11000:
                score -= 0.1
                reasons.append("peu d'aigus")

    dc = abs(float(mono.mean()))
    if dc > 0.02:
        score -= 0.1
        reasons.append("décalage continu")
    if info.channels >= 2:
        score += 0.03
    return Quality(round(max(0.0, min(1.0, score)), 3), ok, reasons)
