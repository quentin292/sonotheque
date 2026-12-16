"""Modèle CLAP (LAION, licence BSD-3) exécuté localement avec ONNX Runtime.

CLAP place un son et une phrase dans le même espace : plus un son est
« proche » d'une description (« an aggressive distorted bass »), plus il
lui correspond. On s'en sert pour classer les sons dans plusieurs
catégories et estimer leurs caractéristiques, à partir de descriptions
fixes et publiques (voir `labels.py`), sans rien inventer d'autre.

Prétraitement identique à celui de LAION / Hugging Face (ClapFeatureExtractor,
modèle « unfused ») : 48 kHz, 10 s, 64 bandes mel (échelle Slaney),
fenêtre de 1024, pas de 480, puissance en dB.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SR = 48000
MAX_SAMPLES = SR * 10
N_FFT = 1024
HOP = 480
N_MELS = 64
FMIN, FMAX = 50.0, 14000.0

MODEL_TAG = "modeles-clap-v1"
MODEL_FILE = "clap_audio.onnx"
MODEL_SHA256 = "3f42f71e555b62709910b6efa66fa5879f00d9571874b12b0fa674f82dbfe332"
MODEL_URL = f"https://github.com/quentin292/sonotheque/releases/download/{MODEL_TAG}/{MODEL_FILE}"
MODEL_ID = "laion-clap-htsat-unfused"


def _hz_to_mel(f: np.ndarray) -> np.ndarray:
    f = np.asarray(f, dtype=np.float64)
    f_sp = 200.0 / 3
    mels = f / f_sp
    min_log_hz, min_log_mel, logstep = 1000.0, 1000.0 / f_sp, np.log(6.4) / 27.0
    return np.where(f >= min_log_hz, min_log_mel + np.log(np.maximum(f, 1e-10) / min_log_hz) / logstep, mels)


def _mel_to_hz(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float64)
    f_sp = 200.0 / 3
    min_log_hz, min_log_mel, logstep = 1000.0, 1000.0 / f_sp, np.log(6.4) / 27.0
    return np.where(m >= min_log_mel, min_log_hz * np.exp(logstep * (m - min_log_mel)), f_sp * m)


@lru_cache(maxsize=1)
def mel_filters() -> np.ndarray:
    """Banc de filtres mel Slaney normalisé, (n_fft/2+1, 64)."""
    fft_freqs = np.linspace(0, SR / 2, N_FFT // 2 + 1)
    mel_pts = np.linspace(_hz_to_mel(FMIN), _hz_to_mel(FMAX), N_MELS + 2)
    hz_pts = _mel_to_hz(mel_pts)
    fdiff = np.diff(hz_pts)
    ramps = hz_pts[:, None] - fft_freqs[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0, np.minimum(lower, upper))
    enorm = 2.0 / (hz_pts[2 : N_MELS + 2] - hz_pts[:N_MELS])
    weights *= enorm[:, None]
    return weights.T  # (513, 64)


def prepare_waveform(x: np.ndarray) -> np.ndarray:
    """Mono 48 kHz -> exactement 10 s (répétition si plus court, début si plus long)."""
    x = x.astype(np.float64)
    if len(x) == 0:
        x = np.zeros(1)
    if len(x) < MAX_SAMPLES:
        x = np.tile(x, int(MAX_SAMPLES / len(x)))
        x = np.pad(x, (0, MAX_SAMPLES - len(x)))
    return x[:MAX_SAMPLES]


def features(x48k_mono: np.ndarray) -> np.ndarray:
    """Spectrogramme mel en dB, forme (1, 1, 1001, 64) attendue par le modèle."""
    x = prepare_waveform(x48k_mono)
    x = np.pad(x, (N_FFT // 2, N_FFT // 2), mode="reflect")
    window = np.hanning(N_FFT + 1)[:-1]  # Hann périodique
    n = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * window, axis=1)) ** 2
    mel = spec @ mel_filters()
    db = 10.0 * np.log10(np.maximum(mel, 1e-10))
    return db.astype(np.float32)[None, None, :, :]


def load_mono_48k(path: str) -> np.ndarray:
    import soundfile as sf
    import soxr

    info = sf.info(path)
    frames = int(min(info.frames, info.samplerate * 10.5))
    data, sr = sf.read(path, frames=frames, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    return soxr.resample(mono, sr, SR) if sr != SR else mono


def model_path() -> Path:
    from sonotheque.paths import data_dir

    d = data_dir() / "modeles"
    d.mkdir(parents=True, exist_ok=True)
    return d / MODEL_FILE


def model_ready() -> bool:
    return model_path().is_file()


def download_model(progress=None, should_stop=None) -> Path:
    """Télécharge le modèle (112 Mo) depuis la release GitHub du projet et vérifie son empreinte."""
    import hashlib
    import urllib.request

    target = model_path()
    tmp = target.with_suffix(".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(MODEL_URL, timeout=60) as resp, open(tmp, "wb") as out:  # noqa: S310 (URL fixe)
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1 << 20):
            if should_stop and should_stop():
                raise InterruptedError("Téléchargement annulé.")
            out.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if h.hexdigest() != MODEL_SHA256:
        tmp.unlink(missing_ok=True)
        raise ValueError("Le modèle téléchargé est corrompu (empreinte incorrecte).")
    tmp.replace(target)
    return target


class ClapAudio:
    """Encodeur audio CLAP : fichier -> vecteur de 512 nombres (normalisé)."""

    def __init__(self, path: Path | str | None = None, threads: int = 2) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads  # laisse le PC utilisable pendant l'analyse
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path or model_path()), opts, providers=["CPUExecutionProvider"])

    def embed_waveform(self, x48k_mono: np.ndarray) -> np.ndarray:
        out = self.session.run(None, {"input_features": features(x48k_mono)})[0][0]
        return (out / (np.linalg.norm(out) + 1e-12)).astype(np.float32)

    def embed_file(self, path: str) -> np.ndarray:
        return self.embed_waveform(load_mono_48k(path))
