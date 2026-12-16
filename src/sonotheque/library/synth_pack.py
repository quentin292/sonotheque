"""Banque « Sonothèque FX & Techno » : sons créés par l'application elle-même.

Tous les sons sont synthétisés localement (NumPy) à partir de graines fixes :
le résultat est identique sur toutes les machines. Comme ils sont créés par
Sonothèque et ne proviennent d'aucun enregistrement tiers, ils sont placés
dans le domaine public (CC0) : utilisation libre, même commerciale.

Le pack couvre en priorité les FX de production électronique (risers,
downlifters, impacts, sub drops, whooshes, reverse cymbals, glitches, tape
stops, lasers, drones, textures, braams) et un kit techno / hard techno
(kicks, rumbles, claps, snares, hats, percussions, basses, stabs, pads).

Les noms de fichiers et de dossiers portent le type, le genre et le tempo :
l'importeur les reconnaît automatiquement.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 44100
PACK_ID = "sonotheque-fx"
PACK_VERSION = 3
MAX_SECONDS = 9.8
ROOT = 60  # Do 5 dans FL Studio (Do central) : toutes les notes mélodiques
BASS_ROOT = 36  # Do 3 dans FL Studio : même note, deux octaves plus bas pour les basses
PACK_NAME = "Sonothèque FX & Techno"

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NOTE_FR = ["Do", "Do#", "Ré", "Ré#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]


def midi_hz(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def note_label(n: int) -> str:
    return f"{NOTE_NAMES[n % 12]}{n // 12 - 1}"


# ───────────────────────── briques de synthèse ─────────────────────────


def t_axis(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def phase_from_freq(freq: np.ndarray | float, n: int) -> np.ndarray:
    f = np.broadcast_to(np.asarray(freq, dtype=np.float64), (n,))
    return np.cumsum(f / SR)  # en tours


def _poly_blep(t: np.ndarray, dt: np.ndarray) -> np.ndarray:
    out = np.zeros_like(t)
    a = t < dt
    x = t[a] / dt[a]
    out[a] = x + x - x * x - 1
    b = t > 1 - dt
    x = (t[b] - 1) / dt[b]
    out[b] = x * x + x + x + 1
    return out


def saw(freq: np.ndarray | float, n: int, phase0: float = 0.0) -> np.ndarray:
    f = np.broadcast_to(np.asarray(freq, dtype=np.float64), (n,))
    ph = (phase0 + np.cumsum(f / SR)) % 1.0
    dt = np.clip(f / SR, 1e-6, 0.5)
    return 2 * ph - 1 - _poly_blep(ph, dt)


def square(freq: np.ndarray | float, n: int, phase0: float = 0.0) -> np.ndarray:
    f = np.broadcast_to(np.asarray(freq, dtype=np.float64), (n,))
    ph = (phase0 + np.cumsum(f / SR)) % 1.0
    dt = np.clip(f / SR, 1e-6, 0.5)
    sq = np.where(ph < 0.5, 1.0, -1.0)
    sq += _poly_blep(ph, dt)
    sq -= _poly_blep((ph + 0.5) % 1.0, dt)
    return sq


def sine(freq: np.ndarray | float, n: int, phase0: float = 0.0) -> np.ndarray:
    return np.sin(2 * np.pi * (phase0 + phase_from_freq(freq, n)))


def supersaw(freq: float | np.ndarray, n: int, rng: np.random.Generator, voices: int = 7, detune: float = 0.18) -> np.ndarray:
    """Renvoie un signal stéréo (n, 2)."""
    out = np.zeros((n, 2))
    for v in range(voices):
        d = (v - (voices - 1) / 2) / ((voices - 1) / 2 or 1)
        cents = d * detune * 100
        s = saw(np.asarray(freq) * 2 ** (cents / 1200), n, rng.random())
        pan = 0.5 + 0.45 * d
        out[:, 0] += s * np.sqrt(1 - pan)
        out[:, 1] += s * np.sqrt(pan)
    return out / np.sqrt(voices)


def env_adsr(n: int, a: float, d: float, s: float, r: float, hold: float | None = None) -> np.ndarray:
    na, nd, nr = int(a * SR), int(d * SR), int(r * SR)
    nh = n - na - nd - nr if hold is None else int(hold * SR)
    nh = max(nh, 0)
    e = np.concatenate([
        np.linspace(0, 1, max(na, 1)),
        np.linspace(1, s, max(nd, 1)),
        np.full(nh, s),
        np.linspace(s, 0, max(nr, 1)),
    ])
    return np.pad(e, (0, max(0, n - len(e))))[:n]


def env_exp(n: int, decay: float, attack: float = 0.001) -> np.ndarray:
    t = np.arange(n) / SR
    e = np.exp(-t / max(decay, 1e-4))
    na = max(int(attack * SR), 1)
    e[:na] *= np.linspace(0, 1, na)
    return e


def _frames(x: np.ndarray, size: int, hop: int) -> tuple[np.ndarray, int]:
    pad = (-(len(x) - size) % hop) if len(x) > size else size - len(x)
    xp = np.pad(x, (size, pad + size))
    count = 1 + (len(xp) - size) // hop
    idx = np.arange(size)[None, :] + hop * np.arange(count)[:, None]
    return xp[idx], count


def spectral_filter(
    x: np.ndarray,
    cutoff: np.ndarray | float,
    kind: str = "lp",
    order: float = 4,
    resonance: float = 0.0,
    width: float = 0.5,
) -> np.ndarray:
    """Filtre à coupure variable dans le temps (STFT). Mono ou stéréo.

    kind : lp (passe-bas), hp (passe-haut), bp (passe-bande, `width` en octaves).
    `resonance` ajoute une bosse autour de la coupure (0 à ~4).
    """
    if x.ndim == 2:
        return np.stack([spectral_filter(x[:, c], cutoff, kind, order, resonance, width) for c in range(x.shape[1])], 1)
    size, hop = 2048, 512
    n = len(x)
    frames, count = _frames(x, size, hop)
    win = np.hanning(size)
    spec = np.fft.rfft(frames * win, axis=1)
    freqs = np.fft.rfftfreq(size, 1 / SR)[None, :] + 1e-3
    centers = (np.arange(count) * hop - size + size // 2).clip(0, n - 1)
    fc = np.broadcast_to(np.asarray(cutoff, dtype=np.float64), (n,))[centers][:, None]
    fc = np.clip(fc, 20, SR / 2 - 100)
    ratio = freqs / fc
    if kind == "lp":
        mask = 1 / np.sqrt(1 + ratio ** (2 * order))
    elif kind == "hp":
        mask = 1 / np.sqrt(1 + ratio ** (-2 * order))
    else:
        mask = np.exp(-0.5 * (np.log2(ratio) / width) ** 2)
    if resonance:
        mask = mask + resonance * np.exp(-0.5 * (np.log2(ratio) / 0.12) ** 2)
    out_frames = np.fft.irfft(spec * mask, n=size, axis=1) * win
    out = np.zeros(size + hop * (count - 1))
    norm = np.zeros_like(out)
    for i in range(count):
        out[i * hop : i * hop + size] += out_frames[i]
        norm[i * hop : i * hop + size] += win**2
    out /= np.maximum(norm, 1e-6)
    return out[size : size + n]


def convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    n = len(x) + len(ir) - 1
    size = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:n]


def reverb(x: np.ndarray, rng: np.random.Generator, decay: float = 2.0, mix: float = 0.3, damp: float = 6000, predelay: float = 0.01) -> np.ndarray:
    """Réverbération par convolution avec un bruit décroissant décorrélé en stéréo."""
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    length = int(decay * 1.5 * SR)
    t = np.arange(length) / SR
    out = np.zeros((len(x) + length + int(predelay * SR), 2))
    for c in range(2):
        ir = rng.standard_normal(length) * np.exp(-6.9 * t / decay)
        ir = spectral_filter(ir, damp * np.exp(-t / decay), "lp", order=1)
        ir = np.concatenate([np.zeros(int(predelay * SR)), ir])
        ir /= np.sqrt(np.sum(ir**2)) + 1e-9
        wet = convolve(x[:, c], ir)
        out[: len(wet), c] += wet * mix
        out[: len(x), c] += x[:, c] * (1 - mix * 0.5)
    return out


def drive(x: np.ndarray, amount: float) -> np.ndarray:
    return np.tanh(x * amount) / np.tanh(amount)


def bitcrush(x: np.ndarray, bits: int, down: int) -> np.ndarray:
    y = np.repeat(x[::down], down, axis=0)[: len(x)]
    q = 2 ** (bits - 1)
    return np.round(y * q) / q


def stereo(x: np.ndarray, width: float = 0.0, rng: np.random.Generator | None = None) -> np.ndarray:
    if x.ndim == 2:
        return x
    if not width or rng is None:
        return np.stack([x, x], 1)
    d = int(0.012 * SR * width)
    left = x
    right = np.concatenate([np.zeros(d), x[:-d]]) if d else x
    return np.stack([left, right], 1)


def pan_motion(x: np.ndarray, rate: float, depth: float = 0.8) -> np.ndarray:
    m = x.mean(1) if x.ndim == 2 else x
    p = 0.5 + 0.5 * depth * np.sin(2 * np.pi * rate * np.arange(len(m)) / SR)
    return np.stack([m * np.sqrt(1 - p), m * np.sqrt(p)], 1) * np.sqrt(2)


def finish(x: np.ndarray, peak_db: float = -1.0, fade_in: float = 0.002, fade_out: float = 0.01, trim: bool = True) -> np.ndarray:
    x = stereo(np.asarray(x, dtype=np.float64))
    x = x - x.mean(0)
    if trim:
        level = np.abs(x).max(1)
        above = np.nonzero(level > 10 ** (-70 / 20) * (level.max() + 1e-12))[0]
        if len(above):
            x = x[max(above[0] - int(0.001 * SR), 0) : above[-1] + 1]
    limit = int(MAX_SECONDS * SR)
    if len(x) > limit:  # un son isolé ne dépasse jamais 10 s : fondu sur la fin
        x = x[:limit]
        fade_out = max(fade_out, 0.8)
    ni, no = min(int(fade_in * SR), len(x)), min(int(fade_out * SR), len(x))
    if ni:
        x[:ni] *= np.linspace(0, 1, ni)[:, None]
    if no:
        x[-no:] *= np.linspace(1, 0, no)[:, None]
    peak = np.abs(x).max()
    if peak > 0:
        x = x / peak * 10 ** (peak_db / 20)
    return x.astype(np.float32)


# ───────────────────────── recettes ─────────────────────────


@dataclass
class Sound:
    folder: str
    name: str
    render: Callable[[np.random.Generator], np.ndarray]
    seed: int


def beats(n: float, bpm: float) -> float:
    return n * 60.0 / bpm


def riser(rng, length, kind):
    n = int(length * SR)
    t = np.arange(n) / SR
    prog = (t / length) ** 1.6
    noise = rng.standard_normal((n, 2))
    if kind == "noise":
        x = spectral_filter(noise, 200 * (60 ** prog), "lp", order=2, resonance=1.2)
    elif kind == "synth":
        f = midi_hz(rng.integers(36, 48)) * 2 ** (prog * rng.choice([2, 3]))
        x = supersaw(f, n, rng) + 0.25 * noise
        x = spectral_filter(x, 300 * (40 ** prog), "lp", order=2, resonance=0.6)
    else:  # « tension » : bruit + sinus montants + trémolo qui accélère
        f = midi_hz(rng.integers(48, 60)) * 2 ** (prog * 2)
        x = stereo(sine(f, n) + 0.5 * sine(f * 1.5, n)) + 0.6 * spectral_filter(noise, 500 * (20 ** prog), "bp", width=0.8)
        trem = 0.5 + 0.5 * np.sign(np.sin(2 * np.pi * np.cumsum(2 + 30 * prog**2) / SR))
        x = x * (0.4 + 0.6 * trem)[:, None]
    x = x * (0.05 + 0.95 * prog)[:, None]
    return reverb(x, rng, decay=2.5, mix=0.35)


def downlifter(rng, length):
    n = int(length * SR)
    t = np.arange(n) / SR
    prog = (t / length) ** 0.6
    noise = rng.standard_normal((n, 2))
    x = spectral_filter(noise, 14000 * (1 / 70) ** prog, "lp", order=2, resonance=rng.uniform(0.3, 1.5))
    if rng.random() < 0.5:
        f = midi_hz(rng.integers(60, 72)) * 2 ** (-3 * prog)
        x = x + 0.5 * supersaw(f, n, rng, voices=5)
    x = x * np.exp(-3 * t / length)[:, None]
    return reverb(x, rng, decay=2.0, mix=0.3)


def impact(rng, style):
    n = int(rng.uniform(2.5, 5) * SR)
    t = np.arange(n) / SR
    f0, f1 = rng.uniform(90, 160), rng.uniform(28, 45)
    sub = sine(f1 + (f0 - f1) * np.exp(-t / 0.08), n) * env_exp(n, rng.uniform(0.6, 1.5))
    hit = spectral_filter(rng.standard_normal(n), rng.uniform(2000, 8000), "lp", order=1) * env_exp(n, 0.06)
    x = stereo(sub * 1.0) + stereo(hit * 0.7, 1, rng)
    if style == "metal":
        ring = sum(sine(rng.uniform(300, 3000), n) for _ in range(6)) * env_exp(n, 0.8) * 0.15
        x = x + stereo(ring, 1, rng)
    if style == "dist":
        x = drive(x, 4)
    return reverb(x, rng, decay=rng.uniform(2, 4.5), mix=0.4, damp=5000)


def sub_drop(rng):
    n = int(rng.uniform(1.5, 3.5) * SR)
    t = np.arange(n) / SR
    f = rng.uniform(25, 35) + rng.uniform(60, 120) * np.exp(-t / rng.uniform(0.3, 0.9))
    x = sine(f, n) * env_adsr(n, 0.005, 0.2, 0.8, n / SR * 0.5)
    if rng.random() < 0.5:
        x = drive(x, 2.5)
    return x


def reverse_cymbal(rng, length):
    n = int(length * SR)
    noise = rng.standard_normal((n, 2))
    x = spectral_filter(noise, rng.uniform(3000, 6000), "hp", order=2)
    ring = sum(square(rng.uniform(400, 900), n) for _ in range(6)) * 0.08
    x = x + spectral_filter(stereo(ring), 5000, "hp")
    x = x * env_exp(n, length / 4)[:, None]
    x = reverb(x, rng, decay=1.5, mix=0.25)
    return x[::-1]


def whoosh(rng, length):
    n = int(length * SR)
    t = np.arange(n) / SR
    bell = np.sin(np.pi * t / length) ** rng.uniform(1.5, 3)
    fc = 300 + rng.uniform(2000, 7000) * bell
    x = spectral_filter(rng.standard_normal(n), fc, "bp", width=0.7, resonance=0.5)
    x = pan_motion(stereo(x * bell), 1 / (length * 2), 0.9)
    return reverb(x, rng, decay=1.2, mix=0.25)


def sweep(rng, length, up):
    n = int(length * SR)
    prog = np.linspace(0, 1, n) if up else np.linspace(1, 0, n)
    x = spectral_filter(rng.standard_normal((n, 2)), 150 * (80 ** prog), "bp", width=0.35, resonance=1)
    return x * (0.3 + 0.7 * np.sin(np.pi * np.linspace(0, 1, n)))[:, None]


def laser(rng):
    n = int(rng.uniform(0.25, 0.9) * SR)
    t = np.arange(n) / SR
    f = rng.uniform(1500, 5000) * np.exp(-t * rng.uniform(6, 20)) + rng.uniform(60, 200)
    osc = saw if rng.random() < 0.5 else square
    x = osc(f, n) * env_exp(n, n / SR / 2)
    return reverb(stereo(x, 1, rng), rng, decay=0.8, mix=0.3)


def glitch(rng, bpm):
    step = beats(rng.choice([1 / 8, 1 / 16, 1 / 32]), bpm)
    src_n = int(step * SR)
    total = int(beats(rng.choice([1, 2]), bpm) * SR)
    pieces = []
    while sum(len(p) for p in pieces) < total:
        f = midi_hz(rng.integers(40, 90))
        m = int(src_n * rng.choice([1, 1, 0.5, 2]))
        kind = rng.integers(0, 3)
        if kind == 0:
            p = square(f, m) * env_exp(m, m / SR / 3)
        elif kind == 1:
            p = rng.standard_normal(m) * env_exp(m, 0.02)
        else:
            p = sine(f * np.linspace(2, 0.5, m), m)
        reps = rng.choice([1, 1, 2, 4])
        pieces.extend([p] * reps)
    x = np.concatenate(pieces)[:total]
    x = bitcrush(x, int(rng.integers(4, 9)), int(rng.integers(1, 6)))
    return stereo(x, 0.5, rng)


def tape_stop(rng):
    n = int(rng.uniform(1, 2.5) * SR)
    root = rng.integers(45, 57)
    prog = np.linspace(0, 1, n)
    speed = (1 - prog) ** 1.5
    x = sum(saw(midi_hz(root + iv) * speed, n, rng.random()) for iv in (0, 3, 7, 12))
    x = spectral_filter(x, 300 + 5000 * speed, "lp", order=2)
    kick_period = int(0.47 * SR)
    pulse = np.zeros(n)
    pulse[::kick_period] = 1
    x = x * (0.5 + 0.5 * speed)
    return stereo(x * 0.5, 0.6, rng)


def drone(rng, style):
    length = rng.uniform(5, 7)
    n = int(length * SR)
    t = np.arange(n) / SR
    root = midi_hz(rng.integers(26, 40))
    lfo = 0.5 + 0.5 * np.sin(2 * np.pi * rng.uniform(0.03, 0.12) * t)
    if style == "dark":
        x = supersaw(root, n, rng, voices=5, detune=0.25) + 0.5 * supersaw(root * 1.5, n, rng, voices=3)
        x = spectral_filter(x, 120 + 900 * lfo, "lp", order=2, resonance=0.8)
    elif style == "industrial":
        x = stereo(rng.standard_normal(n)) * 0.5
        for _ in range(5):
            x += stereo(square(rng.uniform(40, 400), n) * 0.12, 1, rng)
        x = spectral_filter(x, 200 + 3000 * lfo, "bp", width=1.2, resonance=1.5)
        x = drive(x, 3)
    else:  # aérien
        x = sum(sine(root * h * rng.uniform(0.997, 1.003), n) * (0.6 / h) for h in (1, 2, 3, 4, 6, 8))
        x = stereo(x, 1, rng) + 0.1 * spectral_filter(rng.standard_normal((n, 2)), 3000 + 3000 * lfo, "bp")
    env = env_adsr(n, length * 0.25, 0.1, 1, length * 0.25)
    return reverb(x * env[:, None], rng, decay=4, mix=0.45)


def braam(rng):
    n = int(rng.uniform(3.5, 6) * SR)
    root = rng.integers(28, 36)
    t = np.arange(n) / SR
    x = sum(supersaw(midi_hz(root + iv), n, rng, voices=5, detune=0.12) for iv in (0, 12, 19))
    x = spectral_filter(x, 250 + 2500 * np.minimum(t / 0.6, 1) * np.exp(-t / 3), "lp", order=2, resonance=0.6)
    x = drive(x * env_adsr(n, 0.05, 0.4, 0.8, 1.5)[:, None], 2.5)
    return reverb(x, rng, decay=3.5, mix=0.4, damp=3000)


def kick(rng, style):
    n = int(rng.uniform(0.45, 0.9) * SR)
    t = np.arange(n) / SR
    f_end = rng.uniform(40, 55)
    f_start = rng.uniform(160, 320)
    f = f_end + (f_start - f_end) * np.exp(-t / rng.uniform(0.015, 0.045))
    body = sine(f, n) * env_exp(n, rng.uniform(0.18, 0.45))
    click = spectral_filter(rng.standard_normal(n), 4000, "hp", order=2) * env_exp(n, 0.003) * rng.uniform(0.1, 0.4)
    x = body + click
    if style == "hard":
        x = drive(x * rng.uniform(2, 5), 1.5)
        x = spectral_filter(x, rng.uniform(3000, 9000), "lp", order=2)
    elif style == "909":
        x = drive(x * 1.5, 1.2)
    nf = int(0.015 * SR)
    x[-nf:] *= np.linspace(1, 0, nf)
    return x


def rumble_kick(rng):
    k = kick(rng, "909")
    tail = reverb(k * 0.9, rng, decay=rng.uniform(0.6, 1.2), mix=1.0)
    tail = spectral_filter(tail, rng.uniform(110, 180), "lp", order=4)
    tail = drive(tail * 3, 2)
    n = len(tail)
    duck = np.ones(n)
    duck[: int(0.06 * SR)] = np.linspace(0, 1, int(0.06 * SR)) ** 2
    out = tail * duck[:, None] * 0.8
    out[: len(k)] += stereo(k)
    return drive(out, 1.5)


def clap(rng):
    n = int(rng.uniform(0.4, 0.8) * SR)
    x = np.zeros(n)
    for i in range(int(rng.integers(3, 5))):
        start = int(i * rng.uniform(0.008, 0.013) * SR)
        burst = rng.standard_normal(n - start) * env_exp(n - start, 0.008 if i < 3 else rng.uniform(0.1, 0.25))
        x[start:] += burst
    x = spectral_filter(x, rng.uniform(1000, 1800), "bp", width=0.8)
    return reverb(x, rng, decay=rng.uniform(0.5, 1.4), mix=0.25)


def snare(rng):
    n = int(rng.uniform(0.3, 0.6) * SR)
    t = np.arange(n) / SR
    tone = sine(rng.uniform(170, 230) * (1 + 0.5 * np.exp(-t / 0.01)), n) * env_exp(n, 0.07)
    noise = spectral_filter(rng.standard_normal(n), 1500, "hp", order=1) * env_exp(n, rng.uniform(0.08, 0.2))
    x = tone * rng.uniform(0.4, 0.8) + noise
    return reverb(x, rng, decay=0.7, mix=0.15)


def hat(rng, open_):
    n = int((rng.uniform(0.4, 1.0) if open_ else rng.uniform(0.06, 0.18)) * SR)
    base = rng.uniform(300, 420)
    metal = sum(square(base * r, n, rng.random()) for r in (1, 1.342, 1.2312, 1.6532, 1.9523, 2.1523))
    x = 0.5 * metal + rng.standard_normal(n) * rng.uniform(0.3, 1.0)
    x = spectral_filter(x, rng.uniform(6000, 9000), "hp", order=3)
    x = x * env_exp(n, (n / SR) / (2.5 if open_ else 4))
    return stereo(x, 0.3, rng)


def ride(rng):
    n = int(rng.uniform(1.5, 2.5) * SR)
    metal = sum(square(rng.uniform(300, 900), n, rng.random()) for _ in range(8))
    x = spectral_filter(0.4 * metal + 0.5 * rng.standard_normal(n), 5000, "hp", order=2) * env_exp(n, 0.6)
    return reverb(x, rng, decay=1.2, mix=0.2)


def perc(rng):
    kind = rng.integers(0, 4)
    n = int(rng.uniform(0.2, 0.6) * SR)
    t = np.arange(n) / SR
    if kind == 0:  # tom
        f = rng.uniform(80, 220) * (1 + 0.6 * np.exp(-t / 0.03))
        x = sine(f, n) * env_exp(n, rng.uniform(0.1, 0.25))
    elif kind == 1:  # rim / clave
        x = spectral_filter(sine(rng.uniform(800, 2500), n) + 0.5 * rng.standard_normal(n), 2000, "bp") * env_exp(n, 0.02)
    elif kind == 2:  # métallique FM
        fc = rng.uniform(200, 900)
        x = np.sin(2 * np.pi * fc * t + rng.uniform(2, 8) * env_exp(n, 0.05) * np.sin(2 * np.pi * fc * rng.uniform(1.3, 3.7) * t))
        x = x * env_exp(n, rng.uniform(0.05, 0.2))
    else:  # bruit filtré percussif
        x = spectral_filter(rng.standard_normal(n), rng.uniform(400, 4000), "bp", width=0.3, resonance=2) * env_exp(n, 0.05)
    return reverb(stereo(x, 0.4, rng), rng, decay=0.6, mix=0.15)


def bass(rng, style, note):
    length = {"acid": 0.6, "reese": 2.5, "sub": 1.5, "rolling": 0.35, "808": 2.0}[style]
    n = int(length * SR)
    t = np.arange(n) / SR
    f = midi_hz(note)
    if style == "acid":
        osc = saw(f, n) if rng.random() < 0.6 else square(f, n)
        fe = rng.uniform(300, 700) + rng.uniform(1500, 4000) * env_exp(n, rng.uniform(0.08, 0.2))
        x = spectral_filter(osc, fe, "lp", order=4, resonance=rng.uniform(1.5, 3))
        x = drive(x * env_adsr(n, 0.003, 0.2, 0.6, 0.1), rng.uniform(1.2, 2.5))
    elif style == "reese":
        x = supersaw(f, n, rng, voices=4, detune=0.35)
        lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 0.4 * t)
        x = spectral_filter(x, 300 + 1200 * lfo, "lp", order=3, resonance=0.5)
        x = x * env_adsr(n, 0.01, 0.1, 1, 0.3)[:, None]
        x = x + stereo(sine(f, n) * 0.5 * env_adsr(n, 0.01, 0.1, 1, 0.3))
    elif style == "sub":
        x = sine(f, n) + rng.uniform(0, 0.3) * sine(2 * f, n)
        x = drive(x * env_adsr(n, 0.005, 0.1, 0.9, rng.uniform(0.1, 0.6)), rng.uniform(1, 2.5))
    elif style == "808":
        ff = f * (1 + rng.uniform(0.3, 1.5) * np.exp(-t / rng.uniform(0.01, 0.06)))
        x = drive(sine(ff, n) * env_exp(n, rng.uniform(0.35, 1.6)), rng.uniform(1, 5))
        if rng.random() < 0.5:
            x = x + 0.3 * spectral_filter(rng.standard_normal(n), 3000, "hp") * env_exp(n, 0.004)
    else:  # rolling : basse courte techno
        osc = saw(f, n) if rng.random() < 0.5 else square(f, n)
        x = spectral_filter(osc + rng.uniform(0.2, 0.8) * sine(f, n), rng.uniform(120, 400) + rng.uniform(600, 3000) * env_exp(n, rng.uniform(0.02, 0.08)), "lp", order=3, resonance=rng.uniform(0, 1.5)) * env_exp(n, rng.uniform(0.06, 0.2))
    return x


def stab(rng, style, root):
    chords = {"minor": (0, 3, 7, 10), "dub": (0, 3, 7, 10, 14), "fifth": (0, 7, 12), "sus": (0, 5, 7, 12)}
    chord = chords[rng.choice(list(chords))]
    n = int((0.6 if style != "pluck" else 0.5) * SR)
    x = sum(supersaw(midi_hz(root + iv), n, rng, voices=3, detune=0.1) for iv in chord) / len(chord) * 2
    if style == "dub":
        x = spectral_filter(x, 300 + 2000 * env_exp(n, 0.06), "lp", order=2, resonance=0.6) * env_exp(n, 0.15)[:, None]
        x = reverb(x, rng, decay=2.5, mix=0.5)
        # écho rythmique (dotted 1/8 à 128 BPM)
        d = int(beats(0.75, 128) * SR)
        out = np.zeros((len(x) + 4 * d, 2))
        for k in range(5):
            out[k * d : k * d + len(x)] += x * (0.55**k)
            x = spectral_filter(x, 2500 - 400 * k, "lp")
        return out
    if style == "pluck":
        x = spectral_filter(x, 400 + 6000 * env_exp(n, 0.05), "lp", order=2) * env_exp(n, 0.12)[:, None]
        return reverb(x, rng, decay=1.2, mix=0.3)
    x = x * env_adsr(n, 0.003, 0.2, 0.5, 0.15)[:, None]
    return reverb(spectral_filter(x, 6000, "lp"), rng, decay=1.5, mix=0.3)


def fm(rng, note, ratio, index, decay, length, attack=0.002, feedback_env=True):
    n = int(length * SR)
    t = np.arange(n) / SR
    f = midi_hz(note)
    ienv = index * (env_exp(n, decay * 0.6) if feedback_env else np.ones(n))
    mod = np.sin(2 * np.pi * f * ratio * t)
    x = np.sin(2 * np.pi * f * t + ienv * mod)
    return x * env_exp(n, decay, attack)


def keys(rng, kind, note=ROOT):
    if kind == "epiano":
        x = fm(rng, note, 1.0, rng.uniform(1.2, 2.5), rng.uniform(0.8, 1.6), 3.0)
        x = x + 0.25 * fm(rng, note, 14.0, 0.8, 0.05, 3.0)  # attaque « tine »
        trem = 1 + 0.15 * np.sin(2 * np.pi * rng.uniform(3, 6) * np.arange(len(x)) / SR)
        return reverb(pan_motion(stereo(x * trem), rng.uniform(3, 6), 0.4), rng, decay=1.5, mix=0.25)
    if kind == "bell":
        x = fm(rng, note, rng.choice([3.5, 2.76, 4.2]), rng.uniform(2, 4), rng.uniform(1.5, 3), 4.5)
        return reverb(stereo(x, 0.5, rng), rng, decay=2.5, mix=0.35)
    if kind == "organ":
        n = int(2.5 * SR)
        draw = rng.uniform(0, 1, 6) * np.array([1, 0.8, 0.6, 0.5, 0.3, 0.2])
        x = sum(d * sine(midi_hz(note) * h, n) for d, h in zip(draw, (0.5, 1, 2, 3, 4, 6)))
        x = x * env_adsr(n, 0.01, 0.05, 1, 0.1)
        return reverb(pan_motion(stereo(x), 5.5, 0.3), rng, decay=1.8, mix=0.3)
    # clavinet / clav
    n = int(1.2 * SR)
    x = square(midi_hz(note), n, 0.0) * rng.uniform(0.2, 1) + saw(midi_hz(note), n)
    x = spectral_filter(x, rng.uniform(500, 1500) + rng.uniform(2000, 6000) * env_exp(n, rng.uniform(0.02, 0.1)), "bp", width=rng.uniform(0.8, 2), resonance=rng.uniform(0.5, 2))
    return stereo(x * env_exp(n, rng.uniform(0.12, 0.4)), 0.3, rng)


def synth_lead(rng, kind, note=ROOT):
    n = int(rng.uniform(1.5, 2.5) * SR)
    t = np.arange(n) / SR
    vib = 1 + 0.005 * np.sin(2 * np.pi * 5.5 * t) * np.minimum(t / 0.4, 1)
    f = midi_hz(note) * vib
    if kind == "square":
        x = square(f, n) + 0.5 * square(f * 1.005, n, 0.3)
        x = stereo(spectral_filter(x, rng.uniform(1500, 5000), "lp", order=2, resonance=rng.uniform(0, 1.5)), 0.6, rng)
    elif kind == "fm":
        x = stereo(fm(rng, note, rng.choice([1.0, 2.0, 3.0]), rng.uniform(1, 4), 3.0, n / SR, attack=0.01, feedback_env=False), 0.6, rng)
    elif kind == "acidlead":
        x = spectral_filter(saw(f, n), 600 + 3500 * env_exp(n, 0.3), "lp", order=4, resonance=2.5)
        x = stereo(drive(x, 2), 0.6, rng)
    else:  # supersaw
        x = supersaw(f, n, rng, voices=7, detune=rng.uniform(0.12, 0.3))
        x = spectral_filter(x, 3000 + 4000 * env_exp(n, 0.3), "lp", order=2)
    x = x * env_adsr(n, 0.01, 0.3, 0.75, 0.4)[:, None]
    return reverb(x, rng, decay=rng.uniform(1.2, 2.5), mix=0.3)


def pluck(rng, kind, note=ROOT):
    n = int(1.6 * SR)
    f = midi_hz(note)
    if kind == "ks":  # corde pincée (Karplus-Strong vectorisé par blocs)
        period = int(SR / f)
        buf = rng.uniform(-1, 1, period)
        out = np.empty(n)
        damp = rng.uniform(0.990, 0.998)
        for i in range(0, n, period):
            m = min(period, n - i)
            out[i : i + m] = buf[:m]
            buf = damp * 0.5 * (buf + np.roll(buf, -1))
        return reverb(stereo(out, 0.4, rng), rng, decay=1.0, mix=0.2)
    osc = {"saw": saw, "square": square}[kind] if kind in ("saw", "square") else saw
    x = osc(f, n) + 0.5 * osc(f * 2.003, n, 0.2)
    x = spectral_filter(x, 300 + rng.uniform(3000, 9000) * env_exp(n, rng.uniform(0.03, 0.12)), "lp", order=2, resonance=rng.uniform(0, 1.5))
    return reverb(stereo(x * env_exp(n, rng.uniform(0.15, 0.4)), 0.5, rng), rng, decay=1.3, mix=0.3)


def wobble(rng, note=BASS_ROOT):
    n = int(2.0 * SR)
    t = np.arange(n) / SR
    rate = rng.choice([1, 2, 3, 4, 6]) * 128 / 60 / 4
    lfo = (0.5 - 0.5 * np.cos(2 * np.pi * rate * t)) ** rng.uniform(0.5, 2)
    x = saw(midi_hz(note), n) * rng.uniform(0.3, 1) + square(midi_hz(note) * rng.choice([0.5, 1.0]), n)
    x = drive(spectral_filter(x, rng.uniform(80, 250) + rng.uniform(1200, 4000) * lfo, "lp", order=4, resonance=rng.uniform(1, 3)), rng.uniform(1.5, 4))
    return x * env_adsr(n, 0.005, 0.1, 1, 0.1)


def fm_bass(rng, note=BASS_ROOT):
    x = fm(rng, note, rng.choice([0.5, 1.0, 2.0]), rng.uniform(2, 5), rng.uniform(0.2, 0.6), 1.2)
    return drive(x + 0.6 * sine(midi_hz(note), len(x)) * env_exp(len(x), 0.5), 1.5)


def lead(rng, root):
    n = int(2.0 * SR)
    t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.minimum(t / 0.5, 1)
    x = supersaw(midi_hz(root) * vib, n, rng, voices=7, detune=0.2)
    x = spectral_filter(x, 3000 + 4000 * env_exp(n, 0.3), "lp", order=2) * env_adsr(n, 0.01, 0.3, 0.7, 0.4)[:, None]
    return reverb(x, rng, decay=2, mix=0.3)


def pad(rng, root):
    n = int(rng.uniform(4, 5.5) * SR)
    t = np.arange(n) / SR
    chord = (0,)  # une seule note (Do) : les pads restent tous sur la même note
    x = sum(supersaw(midi_hz(root + iv), n, rng, voices=5, detune=0.15) for iv in chord) / len(chord)
    lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 0.15 * t)
    x = spectral_filter(x, 600 + 2500 * lfo, "lp", order=2)
    x = x * env_adsr(n, 1.2, 0.5, 0.9, 1.8)[:, None]
    return reverb(x, rng, decay=3, mix=0.5)


def atmosphere(rng):
    length = rng.uniform(5, 6.5)
    n = int(length * SR)
    t = np.arange(n) / SR
    x = spectral_filter(rng.standard_normal((n, 2)), 400 + 1500 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.07 * t)), "bp", width=1.0) * 0.4
    for _ in range(int(rng.integers(3, 7))):
        start = rng.uniform(0, length - 3)
        m = int(rng.uniform(1.5, 3) * SR)
        s = int(start * SR)
        tone = sine(midi_hz(rng.integers(60, 90)), m) * np.sin(np.linspace(0, np.pi, m)) ** 2 * 0.3
        x[s : s + m] += stereo(tone, 1, rng)[: max(0, min(m, n - s))]
    x = x * env_adsr(n, 2, 0.1, 1, 3)[:, None]
    return reverb(x, rng, decay=5, mix=0.6)


def noise_fx(rng):
    n = int(rng.uniform(1, 3) * SR)
    kind = rng.integers(0, 3)
    if kind == 0:  # crash de bruit blanc
        x = rng.standard_normal((n, 2)) * env_exp(n, rng.uniform(0.3, 1))[:, None]
        x = spectral_filter(x, 800, "hp")
    elif kind == 1:  # vinyle / crackle
        x = rng.standard_normal((n, 2)) * 0.05
        clicks = (rng.random((n, 2)) < 0.0008) * rng.standard_normal((n, 2)) * 2
        x = spectral_filter(x + clicks, 4000, "lp")
    else:  # radio / bruit modulé
        t = np.arange(n) / SR
        x = spectral_filter(rng.standard_normal((n, 2)), 1500 + 1000 * np.sin(2 * np.pi * 3 * t), "bp", width=0.3, resonance=2)
        x = bitcrush(x, 6, 3)
    return x


# ───────────────────────── catalogue du pack ─────────────────────────

BPMS = (125, 128, 132, 138, 145, 150)
KEYS = (33, 34, 36, 38, 39, 41, 43, 45)  # La1… La2 : notes de basse courantes en techno


def sounds() -> Iterator[Sound]:
    """Chaque son a son propre caractère : pas de série de variantes quasi identiques."""
    seed = 2000

    def mk(folder: str, name: str, fn: Callable[[np.random.Generator], np.ndarray]) -> Sound:
        nonlocal seed
        seed += 1
        return Sound(folder, name, fn, seed)

    # FX — transitions
    riser_plan = [("noise", "Noise", 128, 4), ("noise", "Noise", 140, 2), ("noise", "Noise", 150, 4),
                  ("synth", "Synth", 125, 4), ("synth", "Synth", 138, 4), ("synth", "Synth", 145, 2),
                  ("tension", "Tension", 128, 4), ("tension", "Tension", 132, 2), ("tension", "Tension", 150, 4)]
    for i, (kind, label, bpm, bars) in enumerate(riser_plan, start=1):
        yield mk("FX/Risers", f"Riser {label} {i:02d} - {bars} mesures {bpm} BPM", lambda r, L=beats(bars * 4, bpm), k=kind: riser(r, L, k))
    for k, (bars, bpm) in enumerate(((1, 128), (2, 138), (4, 128), (2, 150), (4, 132), (4, 145)), start=1):
        yield mk("FX/Downlifters", f"Downlifter {k:02d} - {bars} mesures {bpm} BPM", lambda r, L=beats(bars * 4, bpm): downlifter(r, L))
    for style, label, count in (("clean", "Cinematic", 4), ("metal", "Metal", 4), ("dist", "Distorted", 4)):
        for k in range(1, count + 1):
            yield mk("FX/Impacts", f"Impact {label} {k:02d}", lambda r, s=style: impact(r, s))
    for k in range(1, 6):
        yield mk("FX/Impacts", f"Impact Sub Drop {k:02d}", sub_drop)
    for k, (beats_n, bpm) in enumerate(((2, 128), (4, 138), (8, 125), (4, 150)), start=1):
        yield mk("FX/Transitions", f"Reverse Cymbal {k:02d} - {bpm} BPM", lambda r, L=beats(beats_n, bpm): reverse_cymbal(r, L))
    for k, length in enumerate((0.5, 0.9, 1.4, 2.2, 3.0, 4.0), start=1):
        yield mk("FX/Transitions", f"Whoosh {k:02d}", lambda r, L=length: whoosh(r, L))
    for k, (length, up) in enumerate(((1.5, True), (3.0, True), (5.0, True), (1.5, False), (3.0, False)), start=1):
        yield mk("FX/Sweeps", f"Sweep {'Up' if up else 'Down'} {k:02d}", lambda r, L=length, u=up: sweep(r, L, u))
    # FX — créatifs
    for k in range(1, 7):
        yield mk("FX/Lasers", f"Laser Zap FX {k:02d}", laser)
    for k, bpm in enumerate((128, 132, 138, 145, 150, 125, 140, 135), start=1):
        yield mk("FX/Glitches", f"Glitch Stutter {k:02d}", lambda r, b=bpm: glitch(r, b))
    for k in range(1, 5):
        yield mk("FX/Glitches", f"Tape Stop {k:02d}", tape_stop)
    for style, label in (("dark", "Dark"), ("industrial", "Industrial"), ("air", "Aerien")):
        for k in range(1, 4):
            yield mk("FX/Drones et textures", f"Drone {label} {k:02d}", lambda r, s=style: drone(r, s))
    for k in range(1, 5):
        yield mk("FX/Cinematique", f"Braam {k:02d} - Cinematic", braam)
    for k in range(1, 6):
        yield mk("FX/Ambiances", f"Atmosphere {k:02d} - Ambient", atmosphere)
    for k in range(1, 7):
        yield mk("FX/Noise", f"Noise FX {k:02d}", noise_fx)

    # Batterie techno / hard techno
    for style, label, folder, count in (("clean", "Techno", "Techno", 6), ("909", "909", "Techno", 5), ("hard", "Hard", "Hard Techno", 6)):
        for k in range(1, count + 1):
            yield mk(f"Drums/{folder}/Kicks", f"Kick {label} {k:02d}", lambda r, s=style: kick(r, s))
    for k in range(1, 6):
        yield mk("Drums/Hard Techno/Kicks", f"Kick Rumble {k:02d} - Hard Techno", rumble_kick)
    for k in range(1, 6):
        yield mk("Drums/Techno/Claps", f"Clap {k:02d}", clap)
    for k in range(1, 6):
        yield mk("Drums/Techno/Snares", f"Snare {k:02d}", snare)
    for k in range(1, 6):
        yield mk("Drums/Techno/Hats", f"Closed Hat {k:02d}", lambda r: hat(r, False))
    for k in range(1, 5):
        yield mk("Drums/Techno/Hats", f"Open Hat {k:02d}", lambda r: hat(r, True))
    for k in range(1, 3):
        yield mk("Drums/Techno/Cymbals", f"Ride {k:02d}", ride)
    for k in range(1, 11):
        yield mk("Drums/Techno/Percussions", f"Perc {k:02d}", perc)

    # Basses : toutes sur Do (Do 3 dans FL Studio), chacune avec son caractère
    C = BASS_ROOT
    for style, label, count in (("acid", "Acid Bass", 6), ("reese", "Reese Bass", 5), ("sub", "Sub Bass", 2),
                                ("808", "808 Bass", 5), ("rolling", "Rolling Bass", 5)):
        for k in range(1, count + 1):
            yield mk(f"Synths/Basses/{label}", f"{label} {k:02d} - C", lambda r, s=style: bass(r, s, C))
    for k in range(1, 6):
        yield mk("Synths/Basses/Wobble Bass", f"Wobble Bass {k:02d} - C", wobble)
    for k in range(1, 6):
        yield mk("Synths/Basses/FM Bass", f"FM Bass {k:02d} - C", fm_bass)

    # Synthés mélodiques : tous sur Do 5 (Do central)
    for kind, label, count in (("supersaw", "Supersaw Lead", 5), ("square", "Square Lead", 4), ("fm", "FM Lead", 4), ("acidlead", "Acid Lead", 3)):
        for k in range(1, count + 1):
            yield mk("Synths/Leads", f"{label} {k:02d} - C", lambda r, kk=kind: synth_lead(r, kk))
    for kind, label, count in (("saw", "Saw Pluck", 5), ("square", "Square Pluck", 4), ("ks", "String Pluck", 4)):
        for k in range(1, count + 1):
            yield mk("Synths/Plucks", f"{label} {k:02d} - C", lambda r, kk=kind: pluck(r, kk))
    for style, label, count in (("dub", "Dub Chord Stab Lead", 4), ("stab", "Chord Stab Lead", 4)):
        for k in range(1, count + 1):
            yield mk("Synths/Stabs", f"{label} {k:02d} - C", lambda r, s=style: stab(r, s, ROOT))
    for k in range(1, 9):
        yield mk("Synths/Pads", f"Pad {k:02d} - C - Melodic Techno", lambda r: pad(r, ROOT))
    for kind, label, count in (("epiano", "Electric Piano", 4), ("bell", "FM Bell Keys", 4), ("organ", "Organ", 4), ("clav", "Clav Keys", 3)):
        for k in range(1, count + 1):
            yield mk("Synths/Keys", f"{label} {k:02d} - C", lambda r, kk=kind: keys(r, kk))


def pack_info() -> dict:
    return {
        "id": PACK_ID,
        "name": PACK_NAME,
        "version": PACK_VERSION,
        "source": "Sonothèque (sons synthétisés par l'application)",
        "source_url": "https://github.com/quentin292/sonotheque",
        "license": "CC0 1.0 (domaine public)",
        "license_status": "libre",
        "credit": "",
    }


def build(target: Path, progress: Callable[[int, int, str], None] | None = None, should_stop: Callable[[], bool] | None = None, limit: int | None = None) -> int:
    """Crée (ou complète) le pack dans `target`. Renvoie le nombre de sons écrits."""
    import soundfile as sf

    target.mkdir(parents=True, exist_ok=True)
    items = list(sounds())
    if limit is not None:
        items = items[:limit]
    written = 0
    for i, s in enumerate(items, start=1):
        if should_stop and should_stop():
            break
        out = target / s.folder / f"{s.name}.wav"
        if progress:
            progress(i, len(items), s.name)
        if out.exists():
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        audio = finish(s.render(np.random.default_rng(s.seed)))
        tmp = out.with_suffix(".tmp")
        sf.write(str(tmp), audio, SR, subtype="PCM_24", format="WAV")
        tmp.replace(out)
        written += 1
    (target / "pack.json").write_text(json.dumps(pack_info(), ensure_ascii=False, indent=2), encoding="utf-8")
    return written
