"""Refonte de la bibliothèque : audit complet, sélection ≤ 5 Go, classement par type réel.

Étapes (chacune reprend là où elle s'était arrêtée, grâce au cache) :

1. **Inventaire** de tous les fichiers audio des banques téléchargées et du
   dossier « À intégrer » (packs déposés par l'utilisateur). Le fichier
   `inventaire.csv` liste chaque original (chemin, taille, empreinte SHA-1,
   banque et adresse de téléchargement) : il permet de tout restaurer.
2. **Analyse** de chaque fichier : lisible ou corrompu, vide, durée, format,
   contrôle qualité (souffle, saturation, son étouffé…), mesures du signal,
   écoute CLAP, empreinte de similarité.
3. **Tri** : fichiers corrompus ou vides, trop longs, boucles et
   séquences, qualité insuffisante, doublons exacts (même contenu) et
   quasi-doublons (même son à peu de chose près) sont écartés, chacun avec
   sa raison.
4. **Classement** par type réel (voir `analysis/identify.py`). En cas de
   doute, le son va dans la liste « À vérifier ».
5. **Sélection** : dans chaque sous-catégorie, les meilleurs sons d'abord,
   variés, sans dépasser le quota de la sous-catégorie ni 5 Go au total.
   On ne remplit pas pour remplir : un son médiocre n'entre pas.
6. **Nouvelle bibliothèque** : `Bibliothèque/<Famille>/<Sous-catégorie>/<Nom>`
   (liens physiques quand c'est possible : aucune place en plus tant que
   les originaux existent), et nouvelle base de données.
7. **Rapport** (`rapport.md`) et listes (`rejetes.csv`, `doublons.csv`,
   `boucles.csv`, `a_verifier.csv`).

Rien n'est supprimé avant `validate()` : c'est seulement après validation
par l'utilisateur que les banques d'origine sont effacées du disque.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from sonotheque.library.taxonomy import FAMILY_OF, TAXONOMY, UNCERTAIN

log = logging.getLogger(__name__)

REFONTE_VERSION = 1
BUDGET_BYTES = 5 * 1000**3  # 5 Go de sons uniques au maximum
UNCERTAIN_BUDGET = 300 * 1000**2  # sons « À vérifier » gardés pour que tu tranches
INSTRUMENT_BUDGET = 1200 * 1000**2  # instruments jouables (SFZ/SF2) conservés
MAX_SECONDS = 10.0
MIN_SECONDS = 0.03
MIN_QUALITY = 0.7  # note minimale pour entrer dans la bibliothèque
DUPLICATE_CLAP = 0.985  # même son à peu de chose près (écoute CLAP)
DUPLICATE_PRINT = 0.97  # empreinte de timbre et d'enveloppe
AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
INSTRUMENT_EXT = {".sf2", ".sfz"}
LIBRARY_DIR = "Bibliothèque"
INBOX_DIR = "À intégrer"
WORK_DIR = "_refonte"

# Quotas par sous-catégorie : un plafond, pas un objectif.
QUOTAS: dict[str, int] = {
    "Kick": 120, "Snare": 90, "Clap": 60, "Closed Hi-Hat": 70, "Open Hi-Hat": 50, "Ride": 30, "Crash": 30,
    "Cymbal": 30, "Percussion": 90, "Tom": 50, "Rimshot": 30, "Shaker": 30, "Tambourine": 20, "Drum Fill": 30,
    "808": 70, "Sub Bass": 40, "Synth Bass": 60, "Analog Bass": 40, "Reese Bass": 40, "Acid Bass": 40,
    "FM Bass": 30, "Bass One-Shot": 40, "Lead": 70, "Pluck": 60, "Pad": 60, "Arpeggio": 30, "Synth Keys": 40,
    "Synth Chord": 50, "Synth One-Shot": 50, "Synth Texture": 40, "Piano": 40, "Electric Piano": 30,
    "Organ": 30, "Strings": 40, "Violin": 25, "Cello": 25, "Brass": 40, "Woodwinds": 40, "Guitar": 50,
    "Bass Guitar": 30, "Mallet Instruments": 40, "Orchestral Instruments": 30,
    "Riser": 60, "Downlifter": 40, "Impact": 80, "Sweep": 40, "Whoosh": 50, "Reverse": 40, "Glitch": 50,
    "Stutter": 30, "Transition": 40, "Noise FX": 30, "Texture FX": 40, "Industrial FX": 40, "Cinematic FX": 50,
    "Bass Drop": 40, "Crash FX": 30, "Sound Design FX": 60,
    "Vocal One-Shot": 40, "Vocal Chop": 40, "Spoken Word": 20,
}

Progress = Callable[[str, float], None]


def work_dir(root: Path) -> Path:
    d = root / WORK_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def library_dir(root: Path) -> Path:
    return root.parent / LIBRARY_DIR


def inbox_dir(root: Path) -> Path:
    d = root.parent / INBOX_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


# ───────────────────────── 1. inventaire ─────────────────────────


@dataclass
class Item:
    path: Path
    size: int
    source: str  # banque d'origine (id) ou « À intégrer/<dossier> »
    kind: str  # audio | instrument
    # Résultats d'analyse
    sha1: str = ""
    status: str = ""  # gardé | rejeté | doublon | boucle | à vérifier | hors quota
    reason: str = ""
    duration: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    bits: int = 0
    fmt: str = ""
    quality: float = 0.0
    sub: str | None = None
    confidence: float = 0.0
    candidates: list = field(default_factory=list)
    embedding: np.ndarray | None = None
    print_: np.ndarray | None = None
    features: dict = field(default_factory=dict)
    duplicate_of: str = ""
    target: Path | None = None

    @property
    def family(self) -> str | None:
        return FAMILY_OF.get(self.sub or "")


def inventory(root: Path, inbox: Path | None = None) -> list[Item]:
    items: list[Item] = []
    skip = {WORK_DIR, LIBRARY_DIR}
    for base, prefix in ((root, ""), (inbox, f"{INBOX_DIR}/")):
        if base is None or not base.exists():
            continue
        for d in sorted(p for p in base.iterdir() if p.is_dir() and p.name not in skip):
            for p in sorted(d.rglob("*")):
                ext = p.suffix.lower()
                if not p.is_file() or (ext not in AUDIO_EXT and ext not in INSTRUMENT_EXT):
                    continue
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                items.append(Item(p, size, prefix + d.name, "instrument" if ext in INSTRUMENT_EXT else "audio"))
    return items


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# ───────────────────────── 2. analyse (avec cache) ─────────────────────────


class Cache:
    """Résultats d'analyse par fichier (clé : chemin + taille + date) dans `_refonte/analyses.db`."""

    def __init__(self, path: Path) -> None:
        self.conn = sqlite3.connect(str(path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS a (key TEXT PRIMARY KEY, data TEXT, emb BLOB, print BLOB)"
        )

    @staticmethod
    def key(item: Item) -> str:
        try:
            mtime = int(item.path.stat().st_mtime)
        except OSError:
            mtime = 0
        return hashlib.sha1(f"{REFONTE_VERSION}|{item.path}|{item.size}|{mtime}".encode()).hexdigest()

    def get(self, item: Item) -> tuple[dict, np.ndarray | None, np.ndarray | None] | None:
        row = self.conn.execute("SELECT data, emb, print FROM a WHERE key = ?", (self.key(item),)).fetchone()
        if not row:
            return None
        emb = np.frombuffer(row[1], dtype=np.float32) if row[1] else None
        pr = np.frombuffer(row[2], dtype=np.float32) if row[2] else None
        return json.loads(row[0]), emb, pr

    def put(self, item: Item, data: dict, emb: np.ndarray | None, pr: np.ndarray | None) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO a VALUES (?, ?, ?, ?)",
            (self.key(item), json.dumps(data), None if emb is None else emb.astype(np.float32).tobytes(),
             None if pr is None else pr.astype(np.float32).tobytes()),
        )

    def commit(self) -> None:
        self.conn.commit()


BPM_RE = re.compile(r"(?<!\d)\d{2,3}\s*-?\s*bpm|\bloops?\b|\bgroove\b|\bbeat\b|construction ?kit|\bfull ?mix\b", re.I)


def analyse_item(item: Item, encoder) -> tuple[dict, np.ndarray | None, np.ndarray | None]:
    """Analyse d'un fichier audio. Les rejets évidents sont décidés avant l'écoute CLAP (plus lente)."""
    import soundfile as sf

    from sonotheque.analysis.identify import measure
    from sonotheque.library.balance import fingerprint
    from sonotheque.library.quality import BITS, measure as quality

    d: dict = {}
    try:
        d["sha1"] = sha1_of(item.path)
        info = sf.info(str(item.path))
        d.update(duration=info.frames / info.samplerate if info.samplerate else 0.0, sample_rate=info.samplerate,
                 channels=info.channels, bits=BITS.get(info.subtype, 0), fmt=info.format.lower())
    except Exception as exc:  # noqa: BLE001
        d.update(status="rejeté", reason=f"fichier illisible ou corrompu ({type(exc).__name__})")
        return d, None, None
    if item.size < 1024 or d["duration"] < MIN_SECONDS:
        d.update(status="rejeté", reason="fichier vide ou trop court")
        return d, None, None
    rel = str(item.path)
    if BPM_RE.search(item.path.stem) or BPM_RE.search(item.path.parent.name):
        d.update(status="boucle", reason="nom de boucle (BPM, loop, groove…)")
        return d, None, None
    if d["duration"] > MAX_SECONDS:
        d.update(status="rejeté", reason=f"trop long ({d['duration']:.0f} s) : pas un son isolé")
        return d, None, None
    try:
        x, sr = sf.read(rel, dtype="float32", always_2d=True)
    except Exception as exc:  # noqa: BLE001
        d.update(status="rejeté", reason=f"lecture impossible ({type(exc).__name__})")
        return d, None, None
    if not np.isfinite(x).all() or float(np.abs(x).max()) == 0.0:
        d.update(status="rejeté", reason="silence complet ou données invalides")
        return d, None, None
    feats = measure(x.mean(1), sr)
    d["features"] = feats.as_dict()
    q = quality(rel)
    d.update(quality=q.score, quality_ok=q.ok, quality_reasons=q.reasons)
    emb = None
    if encoder is not None:
        try:
            emb = encoder.embed_file(rel)
        except Exception as exc:  # noqa: BLE001
            log.warning("Écoute CLAP impossible pour %s : %s", rel, exc)
    return d, emb, fingerprint(rel)


# ───────────────────────── 3-5. tri, classement, sélection ─────────────────────────


def _features(d: dict):
    from sonotheque.analysis.identify import Features

    f = d.get("features")
    return Features(**f) if f else None


def classify(items: list[Item], analyses: dict[Path, tuple[dict, np.ndarray | None, np.ndarray | None]]) -> None:
    from sonotheque.analysis.identify import identify

    for it in items:
        if it.kind != "audio":
            continue
        d, emb, pr = analyses.get(it.path, ({}, None, None))
        it.sha1 = d.get("sha1", "")
        it.duration = d.get("duration", 0.0)
        it.sample_rate = d.get("sample_rate", 0)
        it.channels = d.get("channels", 0)
        it.bits = d.get("bits", 0)
        it.fmt = d.get("fmt", "")
        it.quality = d.get("quality", 0.0)
        it.embedding, it.print_ = emb, pr
        it.features = d.get("features", {})
        if d.get("status"):
            it.status, it.reason = d["status"], d.get("reason", "")
            continue
        if not d.get("quality_ok", False):
            it.status, it.reason = "rejeté", "qualité : " + ", ".join(d.get("quality_reasons", []))
            continue
        f = _features(d)
        res = identify(emb, f, f"{it.path.parent.name} {it.path.stem}")
        it.candidates = res.candidates
        if res.reject:
            it.status, it.reason = "boucle", res.reason
        elif res.sub is None:
            it.status, it.reason = "à vérifier", res.reason
        else:
            it.sub, it.confidence = res.sub, res.confidence
            it.status, it.reason = "candidat", res.reason
        if it.quality < MIN_QUALITY and it.status == "candidat":
            it.status, it.reason = "rejeté", f"qualité insuffisante ({it.quality:.2f})"


def dedupe(items: list[Item]) -> int:
    """Doublons exacts (même SHA-1) puis quasi-doublons (même sous-catégorie, écoute ou empreinte quasi identiques)."""
    count = 0
    order = sorted((i for i in items if i.status in ("candidat", "à vérifier")), key=lambda i: (-i.quality, -i.confidence, str(i.path)))
    first: dict[str, Item] = {}
    for it in order:
        if it.sha1 and it.sha1 in first:
            it.status, it.reason, it.duplicate_of = "doublon", "copie exacte", str(first[it.sha1].path)
            count += 1
        elif it.sha1:
            first[it.sha1] = it
    # Empreintes centrées-réduites, comme pour l'équilibrage.
    prints = [i.print_ for i in order if i.print_ is not None and i.status != "doublon"]
    mu = sd = None
    if prints:
        P = np.stack(prints)
        mu, sd = P.mean(0), P.std(0) + 1e-6
    groups: dict[str, list[Item]] = defaultdict(list)
    for it in order:
        if it.status == "doublon":
            continue
        key = it.sub or UNCERTAIN
        kept = groups[key]
        dup = None
        if it.embedding is not None:
            for k in kept:
                if k.embedding is not None and float(k.embedding @ it.embedding) >= DUPLICATE_CLAP:
                    dup = k
                    break
        if dup is None and it.print_ is not None and mu is not None:
            z = (it.print_ - mu) / sd
            z /= np.linalg.norm(z) + 1e-9
            for k in kept:
                if k.print_ is None:
                    continue
                zk = (k.print_ - mu) / sd
                zk /= np.linalg.norm(zk) + 1e-9
                if float(z @ zk) >= DUPLICATE_PRINT:
                    dup = k
                    break
        if dup is not None:
            it.status, it.reason, it.duplicate_of = "doublon", "quasi identique", str(dup.path)
            count += 1
        else:
            kept.append(it)
    return count


def select(items: list[Item], budget: int = BUDGET_BYTES, uncertain_budget: int = UNCERTAIN_BUDGET) -> int:
    """Les meilleurs sons de chaque sous-catégorie, en alternant sous-catégories et banques, jusqu'au budget."""
    by_sub: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        if it.status == "candidat":
            by_sub[it.sub].append(it)
    for sub, lst in by_sub.items():
        # Note : qualité et certitude du classement ; une banque déjà très présente perd un peu d'attrait.
        lst.sort(key=lambda i: -(0.6 * i.quality + 0.4 * i.confidence))
        seen: Counter = Counter()
        ranked = []
        for it in lst:
            ranked.append((0.6 * it.quality + 0.4 * it.confidence - 0.02 * seen[it.source], it))
            seen[it.source] += 1
        by_sub[sub] = [it for _, it in sorted(ranked, key=lambda t: -t[0])]
    used = 0
    taken: Counter = Counter()
    queues = {s: list(lst) for s, lst in by_sub.items()}
    progress = True
    while progress:
        progress = False
        for sub in sorted(queues):
            q = queues[sub]
            while q and taken[sub] < QUOTAS.get(sub, 30):
                it = q.pop(0)
                if used + it.size > budget:
                    it.status, it.reason = "hors quota", "limite de 5 Go atteinte"
                    continue
                it.status = "gardé"
                used += it.size
                taken[sub] += 1
                progress = True
                break
    for q in queues.values():
        for it in q:
            if it.status == "candidat":
                it.status, it.reason = "hors quota", f"quota de la sous-catégorie atteint ({QUOTAS.get(it.sub, 30)})"
    # Une part des sons « À vérifier » (les meilleurs) est gardée pour que tu tranches.
    unsure = sorted((i for i in items if i.status == "à vérifier"), key=lambda i: -i.quality)
    u_used = 0
    for it in unsure:
        if u_used + it.size <= uncertain_budget and used + u_used + it.size <= budget:
            it.target = Path("à vérifier")  # marqueur : copié dans la bibliothèque, dossier « À vérifier »
            u_used += it.size
    return used + u_used


# ───────────────────────── instruments jouables ─────────────────────────

INSTRUMENT_PRIORITY = (
    "salamander-grand-piano", "maestro-concert-grand", "greg-sullivan-epianos", "karoryfer-shinyguitar",
    "karoryfer-fashionbass", "karoryfer-meatbass", "karoryfer-string-cyborgs", "karoryfer-weresax",
    "karoryfer-caveman-cosmonaut", "terkelsen-marimba", "karoryfer-war-tuba", "ixox-flute", "karoryfer-squidpipes",
)


def choose_instruments(items: list[Item], budget: int = INSTRUMENT_BUDGET) -> list[tuple[Item, list[Path], int]]:
    """Instruments SF2/SFZ gardés (avec leurs échantillons), par ordre de priorité, dans la limite du budget."""
    from sonotheque.library.selection import instruments

    out: list[tuple[Item, list[Path], int]] = []
    used = 0
    by_source = defaultdict(list)
    for it in items:
        if it.kind == "instrument":
            by_source[it.source].append(it)
    ranked = sorted(by_source, key=lambda s: (INSTRUMENT_PRIORITY.index(s) if s in INSTRUMENT_PRIORITY else 999, s))
    for src in ranked:
        if src not in INSTRUMENT_PRIORITY:
            for it in by_source[src]:
                it.status, it.reason = "rejeté", "instrument jouable non retenu (budget instruments)"
            continue
        folder = by_source[src][0].path
        while folder.parent.name and folder.parent.name not in (WORK_DIR,) and folder.parent != folder and folder.parent.parent.name != "":
            if folder.parent.name == src or folder.name == src:
                break
            folder = folder.parent
        pack_dir = next((p for p in by_source[src][0].path.parents if p.name == src), by_source[src][0].path.parent)
        keep, _used = instruments(pack_dir)
        keep_set = {p.resolve() for p in keep}
        for it in by_source[src]:
            if it.path.resolve() not in keep_set:
                it.status, it.reason = "doublon", "variante d'un instrument déjà gardé"
                continue
            from sonotheque.audio.instrument import sfz_samples

            files = [p for p in (sfz_samples(it.path) if it.path.suffix.lower() == ".sfz" else []) if p.exists()]
            size = it.size + sum(p.stat().st_size for p in set(files))
            if used + size > budget:
                it.status, it.reason = "hors quota", "budget des instruments jouables atteint"
                continue
            used += size
            it.status, it.reason = "gardé", "instrument jouable"
            it.sub = None
            out.append((it, files, size))
    return out


# ───────────────────────── 6. nouvelle bibliothèque ─────────────────────────

JUNK_TOKENS = re.compile(
    r"^(\d+|v\d+|vl\d+|rr\d+|vel\d+|take\d*|wav|flac|aif|aiff|mono|stereo|st|one ?shot|oneshot|os|sample|samples|"
    r"snd|sfx|fx|var\d*|copy|final|new|edit|mix|master|24bit|16bit|44k|48k|96k)$",
    re.I,
)


def clean_name(item: Item) -> str:
    """Nom lisible : sous-catégorie, mots utiles du nom d'origine, banque. « Kick - Big Rusty Punchy »."""
    words = []
    for tok in re.split(r"[\s_\-.()\[\]]+", item.path.stem):
        if not tok or JUNK_TOKENS.match(tok) or re.fullmatch(r"[A-Z]{2,}\d+", tok):
            continue
        if tok.lower() in {w.lower() for w in words}:
            continue
        words.append(tok if tok.isupper() and len(tok) <= 4 else tok.capitalize())
    sub = item.sub or "Son"
    words = [w for w in words if w.lower() not in sub.lower().split()]
    core = " ".join(words[:5])
    return re.sub(r'[<>:"/\\|?*]+', " ", f"{sub} - {core}" if core else sub).strip()


def link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)  # même disque : aucune place supplémentaire tant que l'original existe
    except OSError:
        shutil.copy2(src, dst)


def build_library(items: list[Item], instruments_kept: list, root: Path, progress: Progress | None = None) -> Path:
    lib = library_dir(root)
    staging = lib.with_name(lib.name + ".nouvelle")
    if staging.exists():
        shutil.rmtree(staging)
    names: set[str] = set()
    todo = [i for i in items if i.status == "gardé" and i.kind == "audio"] + [i for i in items if i.target is not None]
    for n, it in enumerate(todo):
        if progress and n % 50 == 0:
            progress(f"Création de la bibliothèque : {n}/{len(todo)}", n / max(len(todo), 1))
        folder = staging / (it.family or UNCERTAIN) / (it.sub or "") if it.status == "gardé" else staging / UNCERTAIN
        base = clean_name(it) if it.status == "gardé" else re.sub(r'[<>:"/\\|?*]+', " ", it.path.stem)
        name, k = base, 1
        while f"{folder}/{name}".lower() in names:
            k += 1
            name = f"{base} {k:02d}"
        names.add(f"{folder}/{name}".lower())
        dst = folder / f"{name}{it.path.suffix.lower()}"
        link_or_copy(it.path, dst)
        it.target = dst
    # Instruments jouables : le SFZ et ses échantillons, chemins relatifs conservés.
    for it, files, _size in instruments_kept:
        pack_dir = next((p for p in it.path.parents if p.name == it.source), it.path.parent)
        dest_root = staging / "Instruments jouables" / it.source
        for f in [it.path, *files]:
            try:
                rel = f.resolve().relative_to(pack_dir.resolve())
            except ValueError:
                continue
            link_or_copy(f, dest_root / rel)
        it.target = dest_root / it.path.resolve().relative_to(pack_dir.resolve())
        # Fichiers inclus (#include, *.bank.xml) : copiés aussi.
        for extra in list(it.path.parent.rglob("*.txt")) + list(pack_dir.glob("*.bank.xml")) + list(it.path.parent.rglob("*.sfz")):
            try:
                rel = extra.resolve().relative_to(pack_dir.resolve())
            except ValueError:
                continue
            if not (dest_root / rel).exists():
                link_or_copy(extra, dest_root / rel)
    if lib.exists():
        old = lib.with_name(lib.name + ".ancienne")
        if old.exists():
            shutil.rmtree(old)
        lib.rename(old)
        shutil.rmtree(old, ignore_errors=True)
    staging.rename(lib)
    # Les chemins cibles pointent encore vers le dossier provisoire.
    for it in items:
        if it.target is not None and str(it.target).startswith(str(staging)):
            it.target = lib / it.target.relative_to(staging)
    return lib


# ───────────────────────── base de données ─────────────────────────


def rebuild_database(conn: sqlite3.Connection, items: list[Item], root: Path, lib: Path, licenses: dict[str, tuple[str, str]]) -> int:
    """Remplace les sons des banques par ceux de la nouvelle bibliothèque. Tes propres dossiers ne sont pas touchés."""
    prefixes = [str(root.resolve()) + os.sep, str(lib.resolve()) + os.sep, str(inbox_dir(root).resolve()) + os.sep]
    added = 0
    with conn:
        for pre in prefixes:
            conn.execute("DELETE FROM sounds WHERE substr(path, 1, ?) = ?", (len(pre), pre))
        for it in items:
            if it.target is None or not it.target.exists():
                continue
            source_name, license_text = licenses.get(it.source, (it.source, "droits à vérifier"))
            sub = it.sub if it.status == "gardé" and it.kind == "audio" else None
            row = {
                "path": str(it.target.resolve()), "name": it.target.stem, "sound_type": sub,
                "family": "instrument" if it.kind == "instrument" else ("fx" if FAMILY_OF.get(sub or "") == "FX" else "sample"),
                "duration_s": it.duration or None, "audio_format": it.target.suffix.lower().lstrip("."),
                "source": source_name, "license": license_text,
            }
            sid = conn.execute(
                f"INSERT INTO sounds({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())
            ).lastrowid
            cats = []
            if sub:
                cats = [(sid, sub, round(it.confidence, 3), "ia"), (sid, FAMILY_OF[sub], round(it.confidence, 3), "ia")]
            elif it.kind == "audio":
                cats = [(sid, UNCERTAIN, 0.0, "ia")]
            conn.executemany("INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, ?, ?)", cats)
            conn.execute(
                "INSERT OR REPLACE INTO sound_meta(sound_id, sample_rate, channels, bit_depth, sha1, original_path, status, candidates)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, it.sample_rate or None, it.channels or None, it.bits or None, it.sha1 or None, str(it.path),
                 "ok" if sub or it.kind == "instrument" else "à vérifier", json.dumps(it.candidates)),
            )
            if it.embedding is not None:
                from sonotheque.analysis.clap import MODEL_ID

                conn.execute(
                    "INSERT OR REPLACE INTO sound_embeddings(sound_id, model, vector) VALUES (?, ?, ?)",
                    (sid, MODEL_ID, it.embedding.astype(np.float32).tobytes()),
                )
            added += 1
    return added


# ───────────────────────── 7. rapport ─────────────────────────


def write_reports(items: list[Item], root: Path, lib: Path | None, stats: dict) -> Path:
    wd = work_dir(root)
    with open(wd / "inventaire.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["chemin d'origine", "banque", "taille", "sha1", "statut", "raison", "sous-catégorie", "nouveau chemin"])
        for it in items:
            w.writerow([it.path, it.source, it.size, it.sha1, it.status, it.reason, it.sub or "", it.target or ""])
    lists = {
        "rejetes.csv": lambda i: i.status in ("rejeté", "hors quota"),
        "doublons.csv": lambda i: i.status == "doublon",
        "boucles.csv": lambda i: i.status == "boucle",
        "a_verifier.csv": lambda i: i.status == "à vérifier",
    }
    for name, keep in lists.items():
        with open(wd / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["fichier", "banque", "raison", "hypothèses", "doublon de", "dans la bibliothèque"])
            for it in items:
                if keep(it):
                    cands = ", ".join(f"{c} ({p:.0%})" for c, p in it.candidates[:2])
                    w.writerow([it.path, it.source, it.reason, cands, it.duplicate_of, it.target or ""])

    kept = [i for i in items if i.status == "gardé"]
    per_sub = Counter(i.sub for i in kept if i.kind == "audio")
    status = Counter(i.status for i in items)
    initial_bytes = sum(i.size for i in items)
    final_bytes = sum(i.size for i in items if i.target is not None)
    sources = Counter(i.source for i in kept)
    lines = [
        "# Rapport de refonte de la bibliothèque",
        "",
        f"Date : {time.strftime('%d/%m/%Y %H:%M')}",
        "",
        "| | Fichiers | Volume |",
        "|---|---:|---:|",
        f"| Fichiers initiaux | {len(items)} | {initial_bytes / 1e9:.2f} Go |",
        f"| Conservés (sons) | {sum(1 for i in kept if i.kind == 'audio')} | |",
        f"| Conservés (instruments jouables) | {sum(1 for i in kept if i.kind == 'instrument')} | |",
        f"| Gardés « À vérifier » | {sum(1 for i in items if i.status == 'à vérifier' and i.target is not None)} | |",
        f"| Volume final | | {final_bytes / 1e9:.2f} Go |",
        f"| Doublons écartés | {status['doublon']} | |",
        f"| Boucles et séquences écartées | {status['boucle']} | |",
        f"| Rejetés (corrompus, vides, trop longs, qualité) | {status['rejeté']} | |",
        f"| Écartés faute de place ou de quota | {status['hors quota']} | |",
        f"| Classement incertain | {status['à vérifier']} | |",
        "",
        "## Sons par catégorie",
        "",
    ]
    for fam, subs in TAXONOMY.items():
        n = sum(per_sub[s] for s in subs)
        lines.append(f"### {fam} ({n})")
        lines.append("")
        lines += [f"- {s} : {per_sub[s]}" for s in subs]
        lines.append("")
    lines += ["## Sources utilisées", ""] + [f"- {s} : {n} fichiers" for s, n in sources.most_common()] + [""]
    reasons = Counter(i.reason.split(" (")[0] for i in items if i.status == "rejeté")
    lines += ["## Raisons des rejets", ""] + [f"- {r} : {n}" for r, n in reasons.most_common(15)] + [""]
    lines += [
        "## Fichiers",
        "",
        "- `inventaire.csv` : chaque fichier d'origine, son empreinte, ce qui lui est arrivé (permet de tout restaurer).",
        "- `a_verifier.csv` : classement incertain, avec les deux meilleures hypothèses.",
        "- `boucles.csv` : boucles et séquences écartées (à valider si l'une t'intéresse).",
        "- `doublons.csv`, `rejetes.csv` : doublons et rejets, avec leur raison.",
        "",
        f"Durée de l'analyse : {stats.get('seconds', 0) / 60:.0f} min.",
    ]
    report = wd / "rapport.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


# ───────────────────────── orchestration ─────────────────────────


def run(
    conn: sqlite3.Connection,
    root: Path | None = None,
    encoder=None,
    progress: Progress | None = None,
    should_stop: Callable[[], bool] | None = None,
    budget: int = BUDGET_BYTES,
) -> dict:
    """Refonte complète. Renvoie les chiffres clés ; le détail est dans `_refonte/rapport.md`."""
    from sonotheque.library import packs

    t0 = time.time()
    root = root or packs.banks_dir()
    items = inventory(root, inbox_dir(root))
    cache = Cache(work_dir(root) / "analyses.db")
    analyses: dict[Path, tuple] = {}
    audio = [i for i in items if i.kind == "audio"]
    for n, it in enumerate(audio):
        if should_stop and should_stop():
            cache.commit()
            return {"interrompu": True}
        if progress and n % 20 == 0:
            progress(f"Audit : {n}/{len(audio)} fichiers analysés", n / max(len(audio), 1))
        got = cache.get(it)
        if got is None:
            got = analyse_item(it, encoder)
            cache.put(it, *got)
            if n % 200 == 0:
                cache.commit()
        analyses[it.path] = got
    cache.commit()
    if progress:
        progress("Classement et sélection…", 1.0)
    classify(items, analyses)
    dupes = dedupe(items)
    instruments_kept = choose_instruments(items)
    inst_bytes = sum(s for _i, _f, s in instruments_kept)
    used = select(items, budget=budget - inst_bytes)
    lib = build_library(items, instruments_kept, root, progress)
    catalogue = {p.id: (p.name, p.license + (f" — crédit : {p.credit}" if p.credit else "")) for p in packs.bundled_catalogue()}
    added = rebuild_database(conn, items, root, lib, catalogue)
    stats = {
        "fichiers": len(items), "gardés": sum(1 for i in items if i.status == "gardé"), "doublons": dupes,
        "volume": used + inst_bytes, "base": added, "seconds": time.time() - t0,
    }
    write_reports(items, root, lib, stats)
    state = packs.State(root)
    state.data["refonte"] = {"version": REFONTE_VERSION, "date": time.strftime("%Y-%m-%d %H:%M"), "validée": False, **{
        k: v for k, v in stats.items() if k != "seconds"}}
    state.save()
    return stats


def validate(conn: sqlite3.Connection, root: Path | None = None) -> int:
    """Après ta validation : supprime les banques d'origine (la nouvelle bibliothèque reste). Renvoie les octets libérés."""
    from sonotheque.library import packs

    root = root or packs.banks_dir()
    state = packs.State(root)
    if not state.data.get("refonte"):
        raise RuntimeError("Aucune refonte à valider.")
    freed = 0
    consumed = set(state.data.get("consumed", []))
    for d in [p for p in root.iterdir() if p.is_dir() and p.name != WORK_DIR]:
        freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        shutil.rmtree(d, ignore_errors=True)
        consumed.add(d.name)
    inbox = inbox_dir(root)
    for d in [p for p in inbox.iterdir() if p.is_dir()]:
        shutil.rmtree(d, ignore_errors=True)
    state = packs.State(root)
    state.data["consumed"] = sorted(consumed)
    state.data["refonte"]["validée"] = True
    state.save()
    return freed
