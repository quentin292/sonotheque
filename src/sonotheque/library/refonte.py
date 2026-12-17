"""Refonte de la bibliothèque (NEXORA) : audit, tri, classement par type réel, ≤ 5 Go.

Deux temps :

* **Dans le cloud, une fois pour toutes les banques du catalogue** (`tools/curate.py`) :
  chaque banque gratuite est téléchargée, chaque son candidat est analysé (lisible,
  durée, boucle, contrôle qualité, mesures du signal, écoute CLAP comparée à des
  sons de référence), classé, dédoublonné, puis les meilleurs de chaque
  sous-catégorie sont retenus. Le résultat est la *liste de tri* `tri.json` livrée
  avec le logiciel : pour chaque banque, les fichiers gardés, leur sous-catégorie
  et leur nom propre. Aucun son n'est republié : seule la liste l'est.
* **Sur le PC, au lancement** (`apply`) : chaque banque téléchargée est passée à
  la liste de tri. Les sons gardés rejoignent `Bibliothèque/<Famille>/<Sous-catégorie>/`,
  les instruments jouables gardés `Bibliothèque/Instruments jouables/`, les sons
  incertains `Bibliothèque/À vérifier/` ; le reste de la banque est supprimé.
  Une banque absente de la liste (Sonniss, Freesound, packs déposés dans « À
  intégrer ») est analysée sur place avec exactement les mêmes critères.

Avant toute suppression, `_refonte/inventaire.csv` note chaque fichier d'origine,
sa taille, sa banque, l'adresse de téléchargement de la banque et ce qui lui est
arrivé : les banques gratuites se retéléchargent, rien n'est perdu sans trace.
Les dossiers personnels importés à la main ne sont jamais touchés.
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

from sonotheque.library.taxonomy import FAMILY_OF, LEGACY, TAXONOMY, UNCERTAIN

log = logging.getLogger(__name__)

REFONTE_VERSION = 3
BUDGET_BYTES = 5 * 1000**3  # 5 Go de sons uniques au maximum, instruments jouables compris
UNCERTAIN_BUDGET = 250 * 1000**2  # sons « À vérifier » gardés pour que tu tranches
INSTRUMENT_BUDGET = 1200 * 1000**2  # instruments jouables (SFZ) conservés avec leurs échantillons
MAX_SECONDS = 10.0
MIN_SECONDS = 0.03
MIN_QUALITY = 0.7  # note minimale pour entrer dans la bibliothèque
DUPLICATE_CLAP = 0.985  # même son à peu de chose près (écoute CLAP)
DUPLICATE_PRINT = 0.97  # empreinte de timbre et d'enveloppe
AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
INSTRUMENT_EXT = {".sf2", ".sfz"}
LIBRARY_DIR = "Bibliothèque"
INSTRUMENTS_DIR = "Instruments jouables"
INBOX_DIR = "À intégrer"
WORK_DIR = "_refonte"
MANIFEST = Path(__file__).with_name("tri.json")

# Quotas par sous-catégorie : un plafond, pas un objectif (un son médiocre n'entre pas pour remplir).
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

# Instruments jouables gardés, par ordre de préférence (un ou deux par type d'instrument).
INSTRUMENT_PRIORITY = (
    "salamander-grand-piano", "greg-sullivan-epianos", "karoryfer-shinyguitar", "karoryfer-fashionbass",
    "karoryfer-meatbass", "karoryfer-string-cyborgs", "karoryfer-weresax", "terkelsen-marimba",
    "karoryfer-war-tuba", "ixox-flute", "karoryfer-caveman-cosmonaut", "maestro-concert-grand",
)

Progress = Callable[[str, float], None]


def library_dir(root: Path) -> Path:
    return root.parent / LIBRARY_DIR


def work_dir(root: Path) -> Path:
    d = root / WORK_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def inbox_dir(root: Path) -> Path:
    d = root.parent / INBOX_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def pack_rel(folder: Path, path: Path) -> str:
    """Chemin d'un fichier dans sa banque, sans le dossier racine de l'archive (« VCSL-1.2.2-RC/… »).

    Ainsi la liste de tri faite dans le cloud désigne le même fichier sur le PC, quel que soit le
    nom du dossier racine créé par l'archive.
    """
    parts = path.resolve().relative_to(folder.resolve()).parts
    if len(parts) > 1 and parts[0] != "_Sonotheque":
        tops = [c for c in folder.iterdir() if c.name not in ("pack.json", "_Sonotheque", ".done") and not c.name.startswith(".")]
        if len(tops) == 1 and tops[0].is_dir() and tops[0].name == parts[0]:
            parts = parts[1:]
    return "/".join(parts)


# ───────────────────────── 1. inventaire ─────────────────────────


@dataclass
class Item:
    path: Path
    size: int
    source: str  # banque (id) ou « À intégrer/<dossier> »
    kind: str  # audio | instrument
    rel: str = ""  # chemin dans la banque (voir pack_rel)
    declared: str | None = None  # catégorie annoncée par la banque (à confirmer à l'écoute)
    sha1: str = ""
    status: str = ""  # gardé | rejeté | doublon | boucle | à vérifier | hors quota | candidat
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
    name: str = ""  # nom propre dans la bibliothèque
    extra_size: int = 0  # instruments : taille des échantillons
    target: Path | None = None

    @property
    def family(self) -> str | None:
        return FAMILY_OF.get(self.sub or "")


def pack_items(pack, folder: Path) -> list[Item]:
    """Candidats d'une banque : les fichiers que la sélection par note/articulation retient
    (un son par note près du Do 5, rendus de kits), plus ses instruments SFZ/SF2."""
    from sonotheque.library.selection import select

    declared = LEGACY.get(pack.sound_type or "", pack.sound_type) if pack is not None else None
    if declared not in FAMILY_OF:
        declared = None
    items = []
    for p in select(folder, pack.curation if pack is not None else "notes"):
        ext = p.suffix.lower()
        try:
            size = p.stat().st_size
        except OSError:
            continue
        kind = "instrument" if ext in INSTRUMENT_EXT else "audio"
        src = pack.id if pack is not None else folder.name
        items.append(Item(p, size, src, kind, pack_rel(folder, p), declared))
        if ext == ".sfz":
            # Une note de chaque instrument jouable est aussi auditée comme son isolé (basse, guitare, sax…).
            note = sfz_note_sample(p)
            if note is not None and all(i.path != note for i in items):
                it = Item(note, note.stat().st_size, src, "audio", pack_rel(folder, note), declared)
                it.name = p.stem  # nom de l'instrument, plus parlant que celui de l'échantillon
                items.append(it)
    return items


def sfz_note_sample(sfz: Path, note: int = 60, velocity: int = 100) -> Path | None:
    """L'échantillon qu'un instrument SFZ joue sur le Do 5 (ou la note la plus proche), à vélocité moyenne."""
    from sonotheque.audio.instrument import parse_sfz, sfz_note

    try:
        regions = parse_sfz(sfz.read_text(encoding="utf-8", errors="replace"), sfz.parent)
    except (OSError, ValueError):
        return None
    best, best_key = None, None
    for r in regions:
        if "sample" not in r or r["sample"].startswith("*"):
            continue
        try:
            key = sfz_note(r["key"]) if "key" in r else -1
            lo = sfz_note(r["lokey"]) if "lokey" in r else (key if key >= 0 else 0)
            hi = sfz_note(r["hikey"]) if "hikey" in r else (key if key >= 0 else 127)
            center = sfz_note(r["pitch_keycenter"]) if "pitch_keycenter" in r else (key if key >= 0 else 60)
            vlo, vhi = int(r.get("lovel", 1)), int(r.get("hivel", 127))
        except (ValueError, KeyError):
            continue
        rank = (0 if lo <= note <= hi else 1, abs(center - note), 0 if vlo <= velocity <= vhi else 1)
        if best_key is None or rank < best_key:
            path = (sfz.parent / r["_default_path"].replace("\\", "/") / r["sample"].replace("\\", "/")).resolve()
            if path.exists():
                best, best_key = path, rank
    return best


def folder_items(folder: Path, source: str) -> list[Item]:
    """Tous les fichiers audio d'un dossier déposé par l'utilisateur (« À intégrer »)."""
    items = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix.lower() in AUDIO_EXT:
            items.append(Item(p, p.stat().st_size, source, "audio", pack_rel(folder, p)))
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


# Un tempo seul (« Riser 4 mesures 128 BPM ») ne fait pas une boucle : l'écoute des frappes régulières en décide.
BPM_RE = re.compile(r"\bloops?\b|\bgroove\b|\bbeat\b|construction ?kit|\bfull ?mix\b", re.I)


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
        d.update(status="boucle", reason="nom de boucle (loop, groove, beat…)")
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


# Saturation voulue sur les sons de batterie et les 808, attaque immédiate et son bref sur les charleys :
# ces « défauts » ne font pas rejeter ces sons (constat de l'audit sur le PC).
TOLERATED = {
    "saturé": {"808", "Kick", "Snare", "Clap", "Rimshot", "Bass One-Shot", "Impact", "Industrial FX"},
    "silence au début": set(),
}


def _tolerated(reasons: list[str], sub: str) -> bool:
    """Le son reste acceptable malgré le refus du contrôle qualité ?"""
    hard = {"8 bits", "souffle", "saturé", "silence au début", "trop court"}
    for r in reasons:
        if r.endswith(" Hz") and r[:-3].isdigit() and int(r[:-3]) < 22050:
            return False
        if r in hard and not (r in TOLERATED and sub in TOLERATED[r]):
            if r == "trop court" and sub in ("Closed Hi-Hat", "Rimshot", "Percussion"):
                continue
            return False
    return True


def declared_label(it: Item) -> str | None:
    """Catégorie annoncée par la banque ou ses dossiers. Jamais suffisante seule : l'écoute doit la confirmer."""
    from sonotheque.analysis.identify import name_hint

    parts = Path(it.rel).parts
    if parts and parts[0] == "_Sonotheque":
        # Rendus de kits : le nom vient de la définition de l'instrument (« Kit - Snare »).
        return name_hint(Path(it.rel).stem) or it.declared
    exact = [p for p in parts[:-1] if p in FAMILY_OF]  # dossier déjà nommé selon la taxonomie (Freesound)
    return exact[-1] if exact else name_hint(" ".join(parts[:-1])) or it.declared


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
        f = _features(d)
        res = identify(emb, f, f"{it.path.parent.name} {it.path.stem}", declared=declared_label(it))
        if not d.get("quality_ok", False) and not _tolerated(d.get("quality_reasons", []), res.sub or ""):
            it.status, it.reason = "rejeté", "qualité : " + ", ".join(d.get("quality_reasons", []))
            continue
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
        z = None
        if it.print_ is not None and mu is not None:
            z = (it.print_ - mu) / sd
            z /= np.linalg.norm(z) + 1e-9
        dup = None
        for k in kept:
            clap = float(k.embedding @ it.embedding) if k.embedding is not None and it.embedding is not None else None
            env = None
            if z is not None and k.print_ is not None:
                zk = (k.print_ - mu) / sd
                env = float(z @ (zk / (np.linalg.norm(zk) + 1e-9)))
            # Même écoute ET même timbre/enveloppe (un « sweep up » et un « sweep down » ne sont pas des doublons).
            if clap is not None and (clap >= 0.995 or (clap >= DUPLICATE_CLAP and (env is None or env >= 0.9))):
                dup = k
            elif clap is None and env is not None and env >= DUPLICATE_PRINT:
                dup = k
            if dup is not None:
                break
        if dup is not None:
            it.status, it.reason, it.duplicate_of = "doublon", "quasi identique", str(dup.path)
            count += 1
        else:
            kept.append(it)
    return count


def select(
    items: list[Item], budget: int = BUDGET_BYTES, uncertain_budget: int = UNCERTAIN_BUDGET, already: Counter | None = None
) -> int:
    """Les meilleurs sons de chaque sous-catégorie, en alternant sous-catégories et banques, jusqu'au budget.

    `already` : sons déjà présents par sous-catégorie (la bibliothèque existante compte dans les quotas).
    """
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
    taken: Counter = Counter(already or {})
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



JUNK_TOKENS = re.compile(
    r"^(\d+|v\d+|vl\d+|rr\d+|vel\d+|take\d*|wav|flac|aif|aiff|mono|stereo|st|one ?shot|oneshot|os|sample|samples|"
    r"snd|sfx|fx|var\d*|copy|final|new|edit|mix|master|24bit|16bit|44k|48k|96k)$",
    re.I,
)


def clean_name(item: Item) -> str:
    """Nom lisible : sous-catégorie, mots utiles du nom d'origine, banque. « Kick - Big Rusty Punchy »."""
    words = []
    for tok in re.split(r"[\s_\-.()\[\]]+", item.name or item.path.stem):
        if not tok or JUNK_TOKENS.match(tok) or re.fullmatch(r"[A-Z]{2,}\d+", tok):
            continue
        if tok.lower() in {w.lower() for w in words}:
            continue
        words.append(tok if tok.isupper() and len(tok) <= 4 else tok.capitalize())
    sub = item.sub or "Son"
    words = [w for w in words if w.lower() not in sub.lower().split()]
    core = " ".join(words[:5])
    return re.sub(r'[<>:"/\\|?*]+', " ", f"{sub} - {core}" if core else sub).strip()




# ───────────────────────── instruments jouables ─────────────────────────


def choose_instruments(items: list[Item], budget: int = INSTRUMENT_BUDGET) -> int:
    """Instruments SFZ/SF2 gardés avec leurs échantillons, par ordre de préférence, dans la limite du budget."""
    from sonotheque.audio.instrument import sfz_samples

    used = 0
    by_source: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        if it.kind == "instrument":
            by_source[it.source].append(it)
    for src in sorted(by_source, key=lambda s: (INSTRUMENT_PRIORITY.index(s) if s in INSTRUMENT_PRIORITY else 999, s)):
        for it in by_source[src]:
            if src not in INSTRUMENT_PRIORITY:
                it.status, it.reason = "rejeté", "instrument jouable non retenu (un ou deux par type d'instrument)"
                continue
            files = [p for p in (sfz_samples(it.path) if it.path.suffix.lower() == ".sfz" else []) if p.exists()]
            it.extra_size = sum(p.stat().st_size for p in set(files))
            if used + it.size + it.extra_size > budget:
                it.status, it.reason = "hors quota", "budget des instruments jouables atteint"
                continue
            used += it.size + it.extra_size
            it.status, it.reason = "gardé", "instrument jouable"
    return used


# ───────────────────────── liste de tri (cloud) ─────────────────────────


def name_items(items: list[Item]) -> None:
    """Noms propres uniques par sous-catégorie : « Kick - Rusty Punchy », « Kick - Rusty Punchy 02 »…"""
    seen: set[str] = set()
    for it in sorted(items, key=lambda i: (i.sub or "", -i.quality, str(i.path))):
        if it.kind != "audio" or not (it.status == "gardé" or it.target is not None):
            continue
        base = clean_name(it) if it.status == "gardé" else re.sub(r'[<>:"/\\|?*]+', " ", it.path.stem).strip()
        name, k = base, 1
        while f"{it.sub}/{name}".lower() in seen:
            k += 1
            name = f"{base} {k:02d}"
        seen.add(f"{it.sub}/{name}".lower())
        it.name = name


def make_manifest(items: list[Item], stats: dict) -> dict:
    """La liste de tri livrée avec le logiciel : uniquement des chemins, catégories et noms (aucun son)."""
    packs: dict[str, dict] = defaultdict(lambda: {"keep": {}, "check": {}, "instruments": [], "reasons": {}, "audited": 0})
    for it in items:
        entry = packs[it.source]
        entry["audited"] += 1
        if it.kind == "instrument" and it.status == "gardé":
            entry["instruments"].append(it.rel)
        elif it.kind == "audio" and it.status == "gardé":
            entry["keep"][it.rel] = [it.sub, it.name, round(it.confidence, 2)]
        elif it.kind == "audio" and it.target is not None:
            entry["check"][it.rel] = [it.name, " / ".join(c for c, _ in it.candidates[:2])]
        else:
            entry["reasons"][it.rel] = f"{it.status} : {it.reason}"[:90] if it.reason else it.status
    return {"version": REFONTE_VERSION, "date": time.strftime("%Y-%m-%d"), "stats": stats, "packs": dict(packs)}


def load_manifest(path: Path = MANIFEST) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def manifest_bytes(manifest: dict) -> int:
    return int(manifest.get("stats", {}).get("volume", 0))


# ───────────────────────── application sur le PC ─────────────────────────


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.replace(src, dst)
    except OSError:
        shutil.copy2(src, dst)
        src.unlink(missing_ok=True)


def _place(src: Path, dst: Path) -> Path:
    """Déplace `src` vers `dst` ; si un fichier identique y est déjà (banque retriée), il est réutilisé."""
    if dst.exists() and src.exists() and dst.stat().st_size == src.stat().st_size:
        src.unlink()
        return dst
    dst = _unique(dst)
    _move(src, dst)
    return dst


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    k = 2
    while (cand := path.with_name(f"{path.stem} {k:02d}{path.suffix}")).exists():
        k += 1
    return cand


def _file_info(path: Path) -> dict:
    import soundfile as sf

    from sonotheque.library.quality import BITS

    try:
        info = sf.info(str(path))
        return {"duration": info.frames / info.samplerate if info.samplerate else 0.0, "sample_rate": info.samplerate,
                "channels": info.channels, "bits": BITS.get(info.subtype, 0)}
    except Exception:  # noqa: BLE001
        return {}


def _log_inventory(root: Path, rows: list[list]) -> None:
    path = work_dir(root) / "inventaire.csv"
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if new:
            w.writerow(["date", "banque", "adresse de la banque", "fichier d'origine", "taille", "décision", "raison",
                        "sous-catégorie", "nouveau chemin"])
        w.writerows(rows)


def _store(conn: sqlite3.Connection, old: Path, new: Path, name: str, sub: str | None, conf: float, source: str,
           license_text: str, kind: str, status: str, candidates: str = "") -> int:
    """Enregistre un son de la bibliothèque. Si l'original était déjà indexé, sa ligne est reprise
    (favoris, collections et catégories choisies à la main restent attachés)."""
    info = _file_info(new) if kind == "audio" else {}
    family = "instrument" if kind == "instrument" else ("fx" if FAMILY_OF.get(sub or "") == "FX" else "sample")
    row = conn.execute("SELECT id FROM sounds WHERE path IN (?, ?) ORDER BY path = ? DESC LIMIT 1",
                       (str(old.resolve()), str(new.resolve()), str(old.resolve()))).fetchone()
    values = {"path": str(new.resolve()), "name": name, "sound_type": sub, "family": family,
              "duration_s": info.get("duration"), "audio_format": new.suffix.lower().lstrip("."),
              "source": source, "license": license_text}
    if row:
        sid = row[0]
        conn.execute("DELETE FROM sounds WHERE path = ? AND id != ?", (values["path"], sid))
        conn.execute(f"UPDATE sounds SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", [*values.values(), sid])
        conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin != 'utilisateur'", (sid,))
    else:
        sid = conn.execute(
            f"INSERT INTO sounds({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values())
        ).lastrowid
    cats = [(sid, sub, conf, "ia"), (sid, FAMILY_OF[sub], conf, "ia")] if sub in FAMILY_OF else []
    if kind == "audio" and not cats:
        cats = [(sid, UNCERTAIN, 0.0, "ia")]
    conn.executemany("INSERT OR IGNORE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, ?, ?)", cats)
    conn.execute(
        "INSERT OR REPLACE INTO sound_meta(sound_id, sample_rate, channels, bit_depth, sha1, original_path, status, candidates)"
        " VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
        (sid, info.get("sample_rate"), info.get("channels"), info.get("bits"), str(old), status, candidates),
    )
    return sid


def _move_instrument(sfz: Path, pack_dir: Path, dest_root: Path) -> Path:
    """Déplace un instrument SFZ avec ses échantillons et fichiers inclus, chemins relatifs conservés."""
    from sonotheque.audio.instrument import sfz_samples

    files = {sfz, *[p for p in sfz_samples(sfz) if p.exists()]}
    for extra in list(sfz.parent.glob("*.txt")) + list(sfz.parent.rglob("*.sfz")) + list(pack_dir.rglob("*.bank.xml")):
        files.add(extra)
    # Fichiers inclus (#include "…") : copiés aussi, avec le dossier des macros.
    for inc in re.findall(r'#include\s+"([^"]+)"', sfz.read_text(encoding="utf-8", errors="replace")):
        p = (sfz.parent / inc).resolve()
        if p.exists():
            files.add(p)
    for f in files:
        try:
            rel = f.resolve().relative_to(pack_dir.resolve())
        except ValueError:
            continue
        dst = dest_root / rel
        if f == sfz or f.suffix.lower() in AUDIO_EXT:
            _move(f, dst)
        elif not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
    return dest_root / sfz.resolve().relative_to(pack_dir.resolve())


def apply_pack(
    conn: sqlite3.Connection, pack, folder: Path, entry: dict, root: Path, should_stop: Callable[[], bool] | None = None
) -> dict:
    """Passe une banque téléchargée à la liste de tri : déplace les sons gardés dans la bibliothèque,
    supprime le reste de la banque. Renvoie les chiffres de l'opération."""
    lib = library_dir(root)
    license_text = (pack.license + (f" — crédit : {pack.credit}" if pack.credit else "")) if pack else ""
    source = pack.name if pack else folder.name
    by_rel: dict[str, Path] = {}
    for p in folder.rglob("*"):
        if p.is_file():
            by_rel[pack_rel(folder, p)] = p
    rows, kept, checked, inst = [], 0, 0, 0
    now = time.strftime("%Y-%m-%d %H:%M")
    url = (pack.url or (pack.urls[0] if pack.urls else "")) if pack else ""
    moved: set[str] = set()
    with conn:
        for rel in entry.get("instruments", []):
            p = by_rel.get(rel)
            if p is None:
                continue
            dst = _move_instrument(p, folder, lib / INSTRUMENTS_DIR / (pack.id if pack else folder.name))
            _store(conn, p, dst, p.stem, None, 1.0, source, license_text, "instrument", "ok")
            inst += 1
            moved.add(rel)
        for rel, (sub, name, conf) in entry.get("keep", {}).items():
            p = by_rel.get(rel)
            if p is None or not p.exists():
                continue
            dst = _place(p, lib / FAMILY_OF.get(sub, UNCERTAIN) / sub / f"{name}{p.suffix.lower()}")
            _store(conn, p, dst, dst.stem, sub, conf, source, license_text, "audio", "ok")
            rows.append([now, source, url, str(p), dst.stat().st_size, "gardé", "", sub, str(dst)])
            kept += 1
            moved.add(rel)
        for rel, (name, cands) in entry.get("check", {}).items():
            p = by_rel.get(rel)
            if p is None or not p.exists():
                continue
            dst = _place(p, lib / UNCERTAIN / f"{name}{p.suffix.lower()}")
            _store(conn, p, dst, dst.stem, None, 0.0, source, license_text, "audio", "à vérifier", cands)
            rows.append([now, source, url, str(p), dst.stat().st_size, "à vérifier", f"hésitation entre {cands}", "", str(dst)])
            checked += 1
            moved.add(rel)
        reasons = entry.get("reasons", {})
        for rel, p in by_rel.items():
            if rel in moved or p.name == "pack.json" or p.suffix.lower() not in AUDIO_EXT | INSTRUMENT_EXT:
                continue
            rows.append([now, source, url, str(p), p.stat().st_size if p.exists() else 0, "supprimé",
                         reasons.get(rel, "non retenu par le tri"), "", ""])
        prefix = str(folder.resolve()) + os.sep
        conn.execute("DELETE FROM sounds WHERE substr(path, 1, ?) = ?", (len(prefix), prefix))
    _log_inventory(root, rows)  # l'inventaire est écrit AVANT la suppression
    shutil.rmtree(folder, ignore_errors=True)
    return {"gardés": kept, "à vérifier": checked, "instruments": inst, "supprimés": len(rows) - kept - checked}


def library_counts(conn: sqlite3.Connection, root: Path) -> tuple[Counter, int]:
    """Sons déjà dans la bibliothèque par sous-catégorie, et volume occupé."""
    lib = library_dir(root)
    prefix = str(lib.resolve()) + os.sep
    counts: Counter = Counter()
    for (cat,) in conn.execute(
        "SELECT c.category FROM sound_categories c JOIN sounds s ON s.id = c.sound_id WHERE substr(s.path, 1, ?) = ?",
        (len(prefix), prefix),
    ):
        if cat in QUOTAS:
            counts[cat] += 1
    used = sum(f.stat().st_size for f in lib.rglob("*") if f.is_file()) if lib.exists() else 0
    return counts, used


def triage_local(
    conn: sqlite3.Connection, items: list[Item], root: Path, encoder=None, progress: Progress | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, dict]:
    """Banques absentes de la liste de tri (Sonniss, Freesound, « À intégrer ») : même analyse, sur le PC.

    Renvoie une entrée de liste de tri par banque, prête pour `apply_pack`.
    """
    cache = Cache(work_dir(root) / "analyses.db")
    analyses: dict[Path, tuple] = {}
    audio = [i for i in items if i.kind == "audio"]
    for n, it in enumerate(audio):
        if should_stop and should_stop():
            cache.commit()
            return {}
        if progress and n % 20 == 0:
            progress(f"Tri des nouvelles banques : {n}/{len(audio)} sons écoutés", n / max(len(audio), 1))
        got = cache.get(it)
        if got is None:
            got = analyse_item(it, encoder)
            cache.put(it, *got)
            if n % 200 == 0:
                cache.commit()
        analyses[it.path] = got
    cache.commit()
    classify(items, analyses)
    dedupe(items)
    for it in items:
        if it.kind == "instrument":
            it.status, it.reason = "rejeté", "instrument jouable non retenu"
    already, used = library_counts(conn, root)
    select(items, budget=max(0, BUDGET_BYTES - used), uncertain_budget=max(0, UNCERTAIN_BUDGET // 3), already=already)
    name_items(items)
    out: dict[str, dict] = {}
    for it in items:
        e = out.setdefault(it.source, {"keep": {}, "check": {}, "instruments": [], "reasons": {}})
        if it.status == "gardé" and it.kind == "audio":
            e["keep"][it.rel] = [it.sub, it.name, round(it.confidence, 2)]
        elif it.target is not None and it.kind == "audio":
            e["check"][it.rel] = [it.name, " / ".join(c for c, _ in it.candidates[:2])]
        else:
            e["reasons"][it.rel] = f"{it.status} : {it.reason}" if it.reason else it.status
    return out


def apply(
    conn: sqlite3.Connection, root: Path | None = None, encoder=None, progress: Progress | None = None,
    should_stop: Callable[[], bool] | None = None, manifest: dict | None = None, catalogue: list | None = None,
) -> dict:
    """Applique la refonte à toutes les banques présentes sur le disque. Appelée au lancement après les
    téléchargements : une banque déjà triée n'est plus dans le dossier des banques (elle est dans la
    bibliothèque), donc rien n'est refait deux fois."""
    from sonotheque.library import packs as packs_mod

    root = root or packs_mod.banks_dir()
    manifest = load_manifest() if manifest is None else manifest
    entries = manifest.get("packs", {})
    catalogue = {p.id: p for p in (packs_mod.bundled_catalogue() if catalogue is None else catalogue)}
    state = packs_mod.State(root)
    totals: Counter = Counter()
    local: list[tuple] = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        if should_stop and should_stop():
            break
        pack = catalogue.get(folder.name)
        if pack is None or not (folder / "pack.json").exists():
            continue  # pas une banque du catalogue (ou installation inachevée)
        if folder.name in entries:
            if progress:
                progress(f"Tri : {pack.name}", 0.0)
            totals.update(apply_pack(conn, pack, folder, entries[folder.name], root, should_stop))
            state.data.setdefault("triées", {})[folder.name] = manifest.get("version")
        else:
            local.append((pack, folder, pack_items(pack, folder)))
    inbox = inbox_dir(root)
    for folder in sorted(p for p in inbox.iterdir() if p.is_dir()):
        local.append((None, folder, folder_items(folder, f"{INBOX_DIR}/{folder.name}")))
    if local and encoder is None:
        # Sans le modèle d'écoute, on ne trie pas à l'aveugle : ces banques attendent qu'il soit installé.
        log.info("Tri de %d banque(s) reporté : modèle d'écoute absent", len(local))
        local = []
    if local and not (should_stop and should_stop()):
        items = [it for _p, _f, lst in local for it in lst]
        decided = triage_local(conn, items, root, encoder, progress, should_stop)
        for pack, folder, lst in local:
            if should_stop and should_stop():
                break
            src = pack.id if pack else f"{INBOX_DIR}/{folder.name}"
            entry = decided.get(src, {})
            if pack is None:
                # Packs déposés par toi : les sons gardés rejoignent la bibliothèque, le reste reste dans « À intégrer ».
                totals.update(_apply_inbox(conn, folder, entry, root))
            else:
                totals.update(apply_pack(conn, pack, folder, entry, root, should_stop))
                state.data.setdefault("triées", {})[pack.id] = "local"
    state.save()
    totals["volume"] = library_counts(conn, root)[1]
    if totals.get("gardés") or totals.get("supprimés"):
        write_report(conn, root, manifest)
    return dict(totals)


def _apply_inbox(conn: sqlite3.Connection, folder: Path, entry: dict, root: Path) -> dict:
    lib = library_dir(root)
    kept = 0
    rows = []
    now = time.strftime("%Y-%m-%d %H:%M")
    with conn:
        for rel, (sub, name, conf) in entry.get("keep", {}).items():
            p = folder / rel
            if not p.exists():
                continue
            dst = _unique(lib / FAMILY_OF.get(sub, UNCERTAIN) / sub / f"{name}{p.suffix.lower()}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            _store(conn, p, dst, dst.stem, sub, conf, f"{INBOX_DIR}/{folder.name}", "droits à vérifier", "audio", "ok")
            rows.append([now, folder.name, "", str(p), p.stat().st_size, "gardé (copie)", "", sub, str(dst)])
            kept += 1
    _log_inventory(root, rows)
    return {"gardés": kept}


# ───────────────────────── rapport ─────────────────────────


def write_report(conn: sqlite3.Connection, root: Path, manifest: dict) -> Path:
    """`_refonte/rapport.md` : ce que contient la bibliothèque et ce que le tri a écarté."""
    lib = library_dir(root)
    counts, used = library_counts(conn, root)
    inv = work_dir(root) / "inventaire.csv"
    decisions: Counter = Counter()
    if inv.exists():
        with open(inv, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter=";"):
                decisions[row.get("décision", "")] += 1
    unsure = conn.execute(
        "SELECT COUNT(*) FROM sound_categories WHERE category = ?", (UNCERTAIN,)
    ).fetchone()[0]
    st = manifest.get("stats", {})
    lines = [
        "# Bibliothèque NEXORA : rapport de tri",
        "",
        f"Mis à jour le {time.strftime('%d/%m/%Y à %H:%M')}. Volume de la bibliothèque : {used / 1e9:.2f} Go (limite 5 Go).",
        "",
        "## Sur ce PC",
        "",
        f"- Sons gardés : {decisions['gardé'] + decisions['gardé (copie)']}",
        f"- Sons « À vérifier » : {unsure}",
        f"- Fichiers supprimés par le tri : {decisions['supprimé']}",
        "",
    ]
    if st:
        lines += [
            "## Audit du catalogue (fait une fois pour toutes les banques gratuites)",
            "",
            f"- Fichiers audités : {st.get('fichiers', 0)}",
            f"- Gardés : {st.get('gardés', 0)}, doublons écartés : {st.get('doublons', 0)}, boucles : {st.get('boucles', 0)}, "
            f"rejetés : {st.get('rejetés', 0)}, hors quota : {st.get('hors quota', 0)}, à vérifier : {st.get('à vérifier', 0)}",
            "",
        ]
    lines += ["## Sons par catégorie", ""]
    for fam, subs in TAXONOMY.items():
        lines.append(f"### {fam} ({sum(counts[s] for s in subs)})")
        lines += [f"- {s} : {counts[s]}" for s in subs]
        lines.append("")
    lines += [
        "## Fichiers",
        "",
        f"- Bibliothèque : `{lib}`",
        "- `inventaire.csv` : chaque fichier d'origine, sa banque, l'adresse de la banque et la décision prise.",
    ]
    path = work_dir(root) / "rapport.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ───────────────────────── audit du catalogue (cloud) ─────────────────────────


def curate(
    pack_folders: list[tuple[object, Path]], encoder, cache_path: Path, progress: Progress | None = None,
    budget: int = BUDGET_BYTES,
) -> tuple[dict, list[Item]]:
    """Audit complet des banques du catalogue et liste de tri. Utilisé par tools/curate.py."""
    items: list[Item] = []
    for pack, folder in pack_folders:
        items += pack_items(pack, folder)
    cache = Cache(cache_path)
    analyses: dict[Path, tuple] = {}
    audio = [i for i in items if i.kind == "audio"]
    t0 = time.time()
    for n, it in enumerate(audio):
        if progress and n % 50 == 0:
            progress(f"{n}/{len(audio)} ({time.time() - t0:.0f} s)", n / max(len(audio), 1))
        got = cache.get(it)
        if got is None:
            got = analyse_item(it, encoder)
            cache.put(it, *got)
            if n % 100 == 0:
                cache.commit()
        analyses[it.path] = got
    cache.commit()
    classify(items, analyses)
    dupes = dedupe(items)
    inst = choose_instruments(items)
    used = select(items, budget=budget - inst)
    name_items(items)
    status = Counter(i.status for i in items)
    stats = {
        "fichiers": len(items), "gardés": status["gardé"], "doublons": dupes, "boucles": status["boucle"],
        "rejetés": status["rejeté"], "hors quota": status["hors quota"], "à vérifier": status["à vérifier"],
        "volume": used + inst, "instruments": inst,
    }
    return make_manifest(items, stats), items
