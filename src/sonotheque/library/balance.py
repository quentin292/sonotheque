"""Bibliothèque cohérente : sons trop similaires retirés, quantités équilibrées par thème.

Après chaque installation de banques, l'ensemble des sons venant des banques
intégrées est repassé :

1. **Similarité** : chaque son reçoit une empreinte audio (spectre moyen et
   sa variation sur 32 bandes, forme de l'enveloppe, durée). Dans un même
   thème, un son dont l'empreinte est quasi identique à un son déjà gardé
   est retiré.
2. **Équilibre** : chaque thème (FX, percussions, basses, synthés,
   claviers, orchestre…) est plafonné, pour qu'aucun ne noie les autres.
   Les sons gardés sont choisis en alternant les banques et les
   sous-catégories, pour garder la variété.

Les sons retirés le sont de la bibliothèque seulement : les fichiers restent
sur le disque. Les dossiers personnels importés par l'utilisateur ne sont
jamais touchés.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

BALANCE_VERSION = 2
THEME_CAP = 150  # sons au plus par thème
SMALL_THEME_CAP = {"Autres": 60}
SIMILARITY = 0.95  # similarité (empreintes centrées-réduites) au-dessus de laquelle deux sons sont « trop similaires »
BANDS = 32

THEMES: dict[str, str] = {
    "FX": "FX", "Transitions": "FX", "Risers": "FX", "Downlifters": "FX", "Impacts": "FX", "Sweeps": "FX",
    "Glitches": "FX", "Whooshes": "FX", "Reverses": "FX", "Tape stops": "FX",
    "Percussions": "Percussions", "Kicks": "Percussions", "Snares": "Percussions", "Claps": "Percussions",
    "Hi-hats": "Percussions", "Cymbales": "Percussions", "Toms": "Percussions", "Rimshots": "Percussions",
    "Shakers": "Percussions", "Percussions diverses": "Percussions",
    "Basses": "Basses", "808": "Basses", "Sub-basses": "Basses", "Reese": "Basses", "Acid": "Basses", "Wobbles": "Basses",
    "Leads": "Synthés", "Supersaws": "Synthés", "Pads": "Synthés", "Plucks": "Synthés", "Arpeggios": "Synthés",
    "Synthés": "Synthés", "Stabs": "Synthés", "Chords": "Synthés",
    "Keys": "Claviers", "Pianos": "Claviers", "Pianos électriques": "Claviers", "Orgues": "Claviers",
    "Instruments orchestraux": "Orchestre", "Cordes": "Orchestre", "Cuivres": "Orchestre", "Bois": "Orchestre",
    "Guitares": "Guitares",
    "Voix": "Voix", "Chants": "Voix", "Vocal chops": "Voix",
    "Textures": "Textures et ambiances", "Drones": "Textures et ambiances", "Bruits": "Textures et ambiances",
    "Ambiances": "Textures et ambiances",
}
OTHER = "Autres"


def theme_of(categories: list[str]) -> str:
    for c in categories:
        if c in THEMES:
            return THEMES[c]
    return OTHER


# ───────────────────────── empreinte audio ─────────────────────────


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


class FingerprintCache:
    """Empreintes gardées sur le disque (clé : chemin + taille + date) pour ne pas tout relire."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, np.ndarray] = {}
        try:
            with np.load(path, allow_pickle=False) as z:
                self.data = dict(zip(z["keys"].tolist(), z["vectors"]))
        except Exception:  # noqa: BLE001
            self.data = {}
        self.quality: dict[str, tuple[float, bool]] = {}
        try:
            with np.load(path, allow_pickle=False) as z:
                self.quality = {k: (float(v[0]), bool(v[1])) for k, v in zip(z["qkeys"].tolist(), z["qvalues"])}
        except Exception:  # noqa: BLE001
            self.quality = {}
        self.dirty = False

    def get_quality(self, path: str, theme: str, sub: str) -> tuple[float, bool]:
        """Note de qualité (0..1) et validité, selon le thème (un FX peut démarrer en douceur, une basse être sourde)."""
        from sonotheque.library.quality import QUALITY_VERSION, measure

        flags = quality_flags(theme, sub)
        k = self.key(path)
        if k is None:
            return 0.0, False
        qk = hashlib.sha1(f"{k}|{flags}|{QUALITY_VERSION}".encode()).hexdigest()
        if qk not in self.quality:
            self.quality[qk] = measure(path, *flags).as_tuple()
            self.dirty = True
        return self.quality[qk]

    @staticmethod
    def key(path: str) -> str | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return hashlib.sha1(f"{path}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()

    def get(self, path: str) -> np.ndarray | None:
        k = self.key(path)
        if k is None:
            return None
        if k not in self.data:
            v = fingerprint(path)
            self.data[k] = v if v is not None else np.zeros(BANDS * 2 + 17, np.float32)
            self.dirty = True
        v = self.data[k]
        return v if np.any(v) else None

    def save(self) -> None:
        if not self.dirty:
            return
        keys = np.array(list(self.data), dtype="U40")
        vectors = np.stack(list(self.data.values())) if self.data else np.zeros((0, BANDS * 2 + 17), np.float32)
        tmp = self.path.with_suffix(".tmp.npz")
        qkeys = np.array(list(self.quality), dtype="U40")
        qvalues = np.array([[v[0], float(v[1])] for v in self.quality.values()], np.float32).reshape(-1, 2)
        np.savez_compressed(tmp, keys=keys, vectors=vectors, qkeys=qkeys, qvalues=qvalues)
        tmp.replace(self.path)
        self.dirty = False


# ───────────────────────── passage d'équilibrage ─────────────────────────

INSTRUMENT_EXT = {".sf2", ".sfz", ".sf3"}
DARK_SUBS = {"Kicks", "808", "Sub-basses", "Toms"}


def quality_flags(theme: str, sub: str) -> tuple[bool, bool, bool]:
    """(son grave, vérifier le démarrage, vérifier le souffle) selon le thème."""
    soft = theme in ("FX", "Textures et ambiances")
    bass = soft or theme == "Basses" or sub in DARK_SUBS
    return bass, not soft, not soft


def _stable(path: str) -> str:
    return hashlib.md5(path.encode()).hexdigest()


def rebalance(
    conn: sqlite3.Connection,
    root: Path,
    cap: int = THEME_CAP,
    threshold: float = SIMILARITY,
    progress: Callable[[str, float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, int]:
    """Retire de la bibliothèque les doublons et l'excédent par thème. Renvoie le nombre de sons gardés par thème."""
    prefix = str(root.resolve()) + os.sep
    rows = conn.execute(
        "SELECT id, path, source, sound_type FROM sounds WHERE substr(path, 1, ?) = ? AND removed_at IS NULL",
        (len(prefix), prefix),
    ).fetchall()
    cats: dict[int, list[str]] = defaultdict(list)
    for sid, cat in conn.execute("SELECT sound_id, category FROM sound_categories ORDER BY confidence DESC"):
        cats[sid].append(cat)
    cache = FingerprintCache(root / "empreintes.npz")
    by_theme: dict[str, list[tuple]] = defaultdict(list)
    drop: list[int] = []
    for i, (sid, path, source, sound_type) in enumerate(rows):
        if should_stop and should_stop():
            cache.save()
            return {}
        if progress and i % 50 == 0:
            progress(f"Tri de la bibliothèque : {i}/{len(rows)}", i / max(len(rows), 1))
        if Path(path).suffix.lower() in INSTRUMENT_EXT:
            continue  # instruments jouables (SF2/SFZ) : toujours gardés, hors quotas
        categories = cats.get(sid) or ([sound_type] if sound_type else [])
        theme = theme_of(categories)
        sub = next((c for c in categories if c in THEMES and c != theme), categories[0] if categories else "")
        score, ok = cache.get_quality(path, theme, sub)
        if not ok:
            drop.append(sid)
            continue
        by_theme[theme].append((sid, path, source or "", sub, cache.get(path), score))
    cache.save()

    # Empreintes centrées-réduites sur l'ensemble : ce qui distingue vraiment les sons pèse le plus.
    vecs = [it[4] for items in by_theme.values() for it in items if it[4] is not None]
    if vecs:
        allv = np.stack(vecs)
        mu, sd = allv.mean(0), allv.std(0) + 1e-6

        def norm(v):
            if v is None:
                return None
            z = (v - mu) / sd
            return z / (np.linalg.norm(z) + 1e-9)

        by_theme = {th: [(*it[:4], norm(it[4]), it[5]) for it in items] for th, items in by_theme.items()}
    bad = len(drop)
    kept_count: dict[str, int] = {}
    for theme, items in by_theme.items():
        limit = min(cap, SMALL_THEME_CAP.get(theme, cap))
        kept = _pick(items, limit, threshold, drop)
        kept_count[theme] = kept
    with conn:
        conn.executemany("DELETE FROM sounds WHERE id = ?", [(i,) for i in drop])
    log.info("Équilibrage : %d sons retirés (dont %d de qualité insuffisante), gardés par thème : %s",
             len(drop), bad, kept_count)
    return kept_count


def _pick(items: list[tuple], limit: int, threshold: float, drop: list[int]) -> int:
    """Choisit au plus `limit` sons : les meilleurs d'abord, sans doublon, en variant banques et sous-catégories.

    Chaque son déjà gardé d'une même banque (ou d'une même sous-catégorie)
    fait baisser l'attrait des suivants : une banque excellente ne prend pas
    toute la place, mais un son médiocre ne passe pas devant un bon juste
    pour faire nombre.
    """
    by_src: dict[str, list[tuple]] = defaultdict(list)
    for it in sorted(items, key=lambda t: (-t[5], _stable(t[1]))):
        by_src[it[2]].append(it)
    heads = {src: 0 for src in by_src}
    n_src: dict[str, int] = defaultdict(int)
    n_sub: dict[str, int] = defaultdict(int)
    src_step = 0.6 / max(limit * 0.25, 1)  # une banque à 25 % du thème perd 0,6 point
    sub_step = 0.3 / max(limit * 0.2, 1)
    kept_vecs: list[np.ndarray] = []
    kept = 0
    while True:
        best, best_src = None, None
        for src, queue in by_src.items():
            i = heads[src]
            if i >= len(queue):
                continue
            it = queue[i]
            eff = it[5] - src_step * n_src[src] - sub_step * n_sub[it[3]]
            if best is None or eff > best[0]:
                best, best_src = (eff, it), src
        if best is None:
            break
        heads[best_src] += 1
        sid, _path, src, sub, vec, _score = best[1]
        if kept >= limit:
            drop.append(sid)
            continue
        if vec is not None and kept_vecs and float((np.stack(kept_vecs) @ vec).max()) >= threshold:
            drop.append(sid)
            continue
        if vec is not None:
            kept_vecs.append(vec)
        kept += 1
        n_src[src] += 1
        n_sub[sub] += 1
    return kept
