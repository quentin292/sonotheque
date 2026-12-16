"""Tri des banques : un seul son représentatif par instrument et articulation.

Une banque d'instrument contient chaque note, à plusieurs nuances, avec
plusieurs prises (round robins) et parfois plusieurs micros. Ces fichiers
servent à jouer l'instrument (SF2/SFZ) et restent sur le disque, mais dans
la bibliothèque de recherche on ne garde qu'**un son par instrument et par
articulation** : la note la plus centrale, à une nuance moyenne-forte,
première prise, micro principal. Les boucles, phrases et bruits de
relâchement sont écartés.

Deux méthodes :
- `notes` (par défaut) : regroupement par dossier et par nom « sans note,
  nuance, prise ni micro ».
- `drumgizmo` : kits multi-micros DrumGizmo (`N-Element-Micro.flac`) :
  pour chaque élément du kit, une frappe forte dont les micros sont
  mélangés en un fichier stéréo, comme dans une vraie batterie.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
CURATION_VERSION = 3
TARGET_NOTE = 60  # Do 5 dans FL Studio (C4 en notation scientifique)
MAX_SECONDS = 10.0  # au-delà, ce n'est plus un son isolé
BPM_NAME_RE = re.compile(r"(?<!\d)\d{2,3}\s*-?\s*bpm", re.I)
RENDER_DIR = "_Sonotheque"
log = logging.getLogger(__name__)

# Fichiers écartés : boucles, phrases musicales, bruits de relâchement / mécaniques.
EXCLUDE_RE = re.compile(
    r"(?<![a-z])(loop|looped|loops|phrase\d*|groove|pattern|riff|fill|rel|release|releases|"
    r"key ?off|keyup|pedal ?(up|down|noise)|noise ?floor|tuning)(?![a-z])",
    re.I,
)
EXCLUDE_LOOP_RE = re.compile(r"(?<!n)loop", re.I)
EXCLUDE_STEM_RE = re.compile(r"^(harm[LS]|harmV\d|pedal[UD]\d|noise ?profile)")  # résonances et bruits de pédale
EXCLUDE_DIRS = {"temp", "tmp", "work", "old", "unused", "originals"}  # « nloop » = version non bouclée : gardée

NOTE_RE = re.compile(r"(?<![a-z])([A-Ga-g])(#|b|s|sharp)?(-?\d)(?![0-9])")  # « HHClosed#1 » n'est pas une note
DYN_TOKENS = {"ppp", "pp", "p", "mp", "mf", "f", "ff", "fff", "soft", "medium", "med", "hard", "loud", "quiet"}
MIC_TOKENS = {
    "main", "close", "closemic", "near", "far", "room", "amb", "ambience", "ambient", "oh", "overhead",
    "overheads", "stereo", "mono", "di", "mic", "mics", "spot", "tree", "decca", "surround", "mid", "side",
    "player", "audience", "wide", "l", "r", "left", "right", "st", "mix", "dry", "wet",
}
NOTE_INDEX = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
DYN_RANK = {"ppp": 1, "pp": 2, "p": 3, "soft": 3, "quiet": 3, "mp": 4, "med": 5, "medium": 5, "mf": 5,
            "f": 6, "loud": 6, "hard": 6, "ff": 7, "fff": 8}


@dataclass
class Mix:
    """Un fichier à créer en mélangeant plusieurs micros (chemin, gain, panoramique -1..1)."""

    name: str
    parts: list[tuple[Path, float, float]] = field(default_factory=list)


def is_excluded(rel: Path) -> bool:
    if EXCLUDE_STEM_RE.search(rel.stem) or any(q.lower() in EXCLUDE_DIRS for q in rel.parts[:-1]):
        return True
    text = " ".join(rel.parts).replace("_", " ").replace("-", " ")
    return bool(EXCLUDE_RE.search(text) or EXCLUDE_LOOP_RE.search(text))


def note_number(stem: str) -> int | None:
    m = None
    for m in NOTE_RE.finditer(stem.replace("_", " ")):
        pass  # la dernière occurrence est en général la note
    if not m:
        return None
    letter, acc, octave = m.group(1).lower(), (m.group(2) or "").lower(), int(m.group(3))
    n = NOTE_INDEX[letter] + (1 if acc in ("#", "s", "sharp") else -1 if acc == "b" else 0)
    return 12 * (octave + 1) + n


def _tokens(stem: str) -> list[str]:
    s = stem.replace("#", "s")
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return [t for t in re.split(r"[\s_\-.,()\[\]]+", s.lower()) if t]


def group_key(rel: Path) -> tuple[str, str]:
    """(dossier, nom sans note, nuance, prise, micro ni numéro)."""
    kept = []
    stem = re.sub(r"#\d+", " ", NOTE_RE.sub(" ", rel.stem.replace("_", " ")))
    for t in _tokens(stem):
        if t in DYN_TOKENS or t in MIC_TOKENS:
            continue
        if re.fullmatch(r"(v|vl|vel|rr|r|take|t|var|layer|dyn|x)?\d+[a-z]?", t):
            continue
        if re.fullmatch(r"\d+|one|two|three|four|five|six|seven|eight|nine|ten", t):
            continue
        t = re.sub(r"(?<=[a-z])\d+[a-z]?$", "", t)  # « zap13 », « timpani2 » : variantes du même son
        if t and t not in kept:
            kept.append(t)
    return (str(rel.parent).lower(), " ".join(kept))


def _score(rel: Path, target_note: float) -> tuple:
    """Plus petit = meilleur représentant."""
    stem = rel.stem
    toks = _tokens(stem)
    note = note_number(stem)
    note_cost = abs(note - target_note) if note is not None else 0
    vel = re.search(r"(?:^|[_\s\d-])(?:v|vl|vel|dyn|layer)(\d+)", stem, re.I)
    dyn = next((DYN_RANK[t] for t in toks if t in DYN_RANK), None)
    if vel:
        vel_cost = 0  # rang relatif calculé par le groupe (voir pick)
        vel_value = int(vel.group(1))
    else:
        vel_value = None
        vel_cost = abs((dyn or 6) - 6)
    rr = re.search(r"rr(\d+)", stem, re.I)
    rr_cost = int(rr.group(1)) - 1 if rr else 0
    mic_cost = 0 if any(t in ("main", "close", "stereo", "mix") for t in toks) else (1 if any(t in MIC_TOKENS for t in toks) else 0)
    return note_cost, vel_cost, vel_value, rr_cost, mic_cost, stem


def pick(group: list[Path]) -> Path:
    notes = sorted(n for n in (note_number(p.stem) for p in group) if n is not None)
    target = float(TARGET_NOTE)  # Do 5 dans FL Studio (Do central, MIDI 60) : la même note partout
    scored = [(_score(p, target), p) for p in group]
    vels = sorted({s[2] for s, _ in scored if s[2] is not None})
    if vels:
        wanted = vels[min(len(vels) - 1, int(len(vels) * 0.7))]  # nuance moyenne-forte
        scored = [((s[0], abs((s[2] if s[2] is not None else wanted) - wanted), *s[3:]), p) for s, p in scored]
    else:
        scored = [((s[0], s[1], *s[3:]), p) for s, p in scored]
    return min(scored, key=lambda sp: sp[0])[1]


def plan_notes(folder: Path, candidates: list[Path] | None = None) -> list[Path]:
    groups: dict[tuple[str, str], list[Path]] = defaultdict(list)
    if candidates is None:
        candidates = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in AUDIO_EXT and p.is_file()]
    for p in candidates:
        rel = p.relative_to(folder)
        if RENDER_DIR in rel.parts or is_excluded(rel):
            continue
        groups[group_key(rel)].append(rel)
    return [folder / pick(g) for g in groups.values()]


def instruments(folder: Path, dedupe: bool = True) -> tuple[list[Path], set[Path]]:
    """SF2/SFZ à garder et échantillons qu'ils utilisent.

    Un SFZ dont tous les échantillons figurent déjà dans un autre SFZ (variante
    « un seul micro », mapping alternatif…) n'est pas gardé : l'instrument
    complet apparaît une seule fois.
    """
    from sonotheque.audio.instrument import sfz_samples

    sf2 = sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".sf2", ".sf3") and p.is_file())
    files = [p for p in sorted(folder.rglob("*.sfz")) if p.is_file()]
    # Fragments inclus par un autre SFZ (#include) : pas des instruments à part entière.
    included: set[str] = set()
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for inc in re.findall(r'#include\s+"([^"]+)"', text):
            included.add(Path(inc.replace("\\", "/")).name.lower())
    sfz = {p: set(sfz_samples(p)) for p in files}
    used: set[Path] = set().union(*sfz.values()) if sfz else set()
    for p in list(sfz):
        found = {q for q in sfz[p] if q.exists()}
        if p.name.lower() in included or len(found) < 0.8 * len(sfz[p]):
            sfz[p] = set()  # fragment, ou échantillons introuvables : instrument injouable
        else:
            sfz[p] = found
    kept: list[Path] = []
    for p in sorted(sfz, key=lambda q: (-len(sfz[q]), len(str(q)), str(q))):
        if not sfz[p]:
            continue
        if dedupe and any(sfz[p] <= sfz[k] for k in kept):
            continue
        kept.append(p)
    return sf2 + sorted(kept), used


DG_RE = re.compile(r"^(\d+)-(.+)-([^-]+)$")


def _mic_role(mic: str, piece: str) -> tuple[float, float]:
    """(gain, pan) d'un micro pour un élément du kit."""
    m = mic.lower().replace("_", "")
    p = re.sub(r"[^a-z]", "", piece.lower())
    pan = -0.7 if re.search(r"(l|left)$", m) else 0.7 if re.search(r"(r|right)$", m) else 0.0
    if m.startswith("trigger"):
        return 0.0, 0.0
    if m.startswith(("oh", "overhead")):
        return 0.7, pan
    if m.startswith(("amb", "room")):
        return 0.45, pan
    base = re.sub(r"(l|r|left|right|top|bottom|front|back)$", "", m)
    piece_base = re.sub(r"(l|r|left|right|closed|open|semiopen|shank|tip|bell|whisker|rest|rim|edge)+$", "", p)
    if base and (base in p or piece_base.startswith(base[:4])):
        return 1.0, pan * 0.5
    return 0.15, pan  # repisse des autres micros : très bas


def plan_drumgizmo(folder: Path) -> list[Mix]:
    pieces: dict[Path, dict[int, list[tuple[str, Path]]]] = defaultdict(lambda: defaultdict(list))
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() not in AUDIO_EXT or RENDER_DIR in p.parts:
            continue
        m = DG_RE.match(p.stem)
        if m:
            pieces[p.parent][int(m.group(1))].append((m.group(3), p))
    mixes = []
    for piece_dir, hits in sorted(pieces.items()):
        idx = sorted(hits)
        chosen = idx[min(len(idx) - 1, int(len(idx) * 0.85))]  # frappe forte, pas la plus extrême
        piece = DG_RE.match(hits[chosen][0][1].stem).group(2)
        parts = [(path, *_mic_role(mic, piece)) for mic, path in hits[chosen]]
        parts = [pp for pp in parts if pp[1] > 0]
        if parts:
            kit = next((q.name for q in piece_dir.parents if q.name.lower() not in ("samples", "")), "")
            label = re.sub(r"^Kdrum", "Kick", piece).replace("_", " ")
            mixes.append(Mix(f"{kit} - {label}" if kit else label, parts))
    return mixes


def render_mix(mix: Mix, out: Path) -> Path:
    import numpy as np
    import soundfile as sf

    total, sr = None, None
    for path, gain, pan in mix.parts:
        x, rate = sf.read(str(path), always_2d=True, dtype="float32")
        sr = sr or rate
        if x.shape[1] == 1:
            left, right = np.sqrt((1 - pan) / 2), np.sqrt((1 + pan) / 2)
            x = np.concatenate([x * left, x * right], axis=1) * np.sqrt(2)
        else:
            x = x[:, :2]
        x = x * gain
        if total is None:
            total = x
        else:
            if len(x) > len(total):
                total = np.pad(total, ((0, len(x) - len(total)), (0, 0)))
            total[: len(x)] += x
    peak = float(np.abs(total).max()) or 1.0
    total = total / peak * 10 ** (-1 / 20)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), total, sr, subtype="PCM_24", format="WAV")
    return out


KIT_VELOCITY = 110
# Abréviations courantes des kits SFZ -> noms parlants (en anglais, comme dans FL Studio).
PIECE_NAMES = {
    "sn": "Snare", "snare": "Snare", "ss": "Sidestick", "sidestick": "Sidestick", "sr": "Rimshot",
    "rim": "Rimshot", "rimshot": "Rimshot", "sb": "Snare Brush", "sm": "Snare Muted", "kd": "Kick", "bd": "Kick",
    "kick": "Kick", "kdrum": "Kick", "hh": "Hi-Hat", "hhc": "Hi-Hat Closed", "hho": "Hi-Hat Open",
    "hhp": "Hi-Hat Pedal", "tom": "Tom", "ft": "Floor Tom", "rd": "Ride", "ride": "Ride", "cr": "Crash",
    "crash": "Crash", "ch": "China", "china": "China", "spl": "Splash", "splash": "Splash", "cb": "Cowbell",
    "k": "Kick", "ht": "Hi-Hat", "cn": "China", "ed": "Edge", "bl": "Bell", "rds": "Ride 2", "crs": "Crash 2",
}
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


KIT_DROP_TOKEN = re.compile(r"^(v|vl|vel|rr|l|layer)?\d+$|^(top|btm|bottom|reso|sub|in|out|dry|wet)$", re.I)


def piece_name(stem: str) -> str:
    """« t22_vl7_rr1 » -> « Tom 22 », « sn_center_vl5 » -> « Snare Center »."""
    words = []
    for tok in re.split(r"[\s_\-.]+", stem):
        low = tok.lower()
        if not tok or KIT_DROP_TOKEN.match(tok) or low in MIC_TOKENS:
            continue
        m = re.fullmatch(r"t(\d{1,2})", low)
        if m:
            words.append(f"Tom {m.group(1)}")
        else:
            words.append(PIECE_NAMES.get(low, tok.capitalize()))
    out: list[str] = []
    for w in words:  # « Snare Snare Brush » -> « Snare Brush »
        if out and w.split()[0] == out[-1].split()[-1]:
            w = " ".join(w.split()[1:])
        if w:
            out.append(w)
    return " ".join(out)[:60]


def plan_kit(folder: Path) -> list[tuple[Path, int, str]]:
    """Kits de batterie SFZ : (instrument, touche, nom) pour chaque élément frappé (une touche = un élément).

    Seuls les SFZ « complets » sont gardés (pas les variantes) ; un élément
    déjà rendu depuis un autre SFZ (même échantillons) n'est pas répété.
    """
    from sonotheque.audio.instrument import InstrumentError, load_sfz

    insts, _used = instruments(folder, dedupe=False)  # chaque programme = une caisse claire, un kit…
    plan: list[tuple[Path, int, str]] = []
    seen: set[frozenset] = set()
    for sfz in [p for p in insts if p.suffix.lower() == ".sfz"]:
        try:
            inst = load_sfz(sfz)
        except (InstrumentError, OSError, ValueError) as exc:
            log.warning("Kit %s illisible : %s", sfz, exc)
            continue
        # Un élément = une touche, ou une petite plage de touches (variantes d'une même frappe).
        keys = sorted({z.lokey for z in inst.zones if z.hikey - z.lokey <= 4})
        for key in keys:
            zones = [z for z in inst.zones_for(key, KIT_VELOCITY) if z.hikey - z.lokey <= 4]
            if not zones:
                continue
            files = frozenset(str(getattr(z._data, "path", id(z))) for z in zones)
            if files in seen:
                continue
            seen.add(files)
            first = getattr(zones[0]._data, "path", None)
            if first is not None and (EXCLUDE_RE.search(first.stem.replace("_", " ")) or EXCLUDE_LOOP_RE.search(first.stem)):
                continue  # bruits de relâchement, boucles
            piece = piece_name(first.stem) if first is not None else ""
            piece = piece or f"{NOTE_NAMES[key % 12]}{key // 12 - 1}"
            program = re.sub(r"^\d+\s*[-_ ]\s*", "", sfz.stem).replace("_", " ").strip() or sfz.stem
            plan.append((sfz, key, f"{program} {piece}"))
    return plan


def render_kit_hit(sfz: Path, key: int, out: Path, sr: int = 44100) -> Path | None:
    """Joue un élément du kit (frappe forte, micros mélangés comme le prévoit le SFZ) dans un WAV."""
    import numpy as np
    import soundfile as sf

    from sonotheque.audio.engine import SamplerEngine
    from sonotheque.audio.instrument import load_sfz

    inst = load_sfz(sfz)
    zones = [z for z in inst.zones_for(key, KIT_VELOCITY)]
    if not zones:
        return None
    length = max(len(z.data) / z.sr for z in zones)
    seconds = min(max(length, 0.2), MAX_SECONDS - 0.5)
    eng = SamplerEngine(sr)
    eng.set_instrument(inst)
    eng.volume = 1.0
    eng.note_on(key, KIT_VELOCITY)
    x = eng.render(int(sr * seconds))
    eng.note_off(key)
    x = np.concatenate([x, eng.render(int(sr * 0.3))])
    level = np.abs(x).max(1)
    peak = float(level.max())
    if peak <= 1e-5:
        return None
    end = int(np.flatnonzero(level > peak * 10 ** (-70 / 20)).max()) + 1
    x = x[: max(end, int(0.05 * sr))]
    fade = min(len(x) // 4, int(0.02 * sr))
    if fade:
        x[-fade:] *= np.linspace(1, 0, fade)[:, None]
    x = x / peak * 10 ** (-1 / 20)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), x.astype(np.float32), sr, subtype="PCM_24", format="WAV")
    return out


def duration(path: Path) -> float | None:
    import soundfile as sf

    try:
        info = sf.info(str(path))
        return info.frames / info.samplerate if info.samplerate else None
    except Exception:  # noqa: BLE001 — format illisible ici : on ne juge pas
        return None


def short_enough(path: Path) -> bool:
    d = duration(path)
    return d is None or d <= MAX_SECONDS


def select(folder: Path, mode: str = "notes") -> list[Path]:
    """Fichiers à indexer pour une banque : instruments SF2/SFZ (sans doublons), un son représentatif
    par instrument et articulation pour les échantillons libres, et les rendus de kits multi-micros."""
    audio = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in AUDIO_EXT and p.is_file()]
    if mode == "all":
        return [p for p in audio if short_enough(p)]
    # Un nom avec un tempo (« 128 BPM ») désigne presque toujours une boucle.
    audio = [p for p in audio if not BPM_NAME_RE.search(p.stem)]
    insts, used = instruments(folder)
    free = [p for p in audio if p.resolve() not in used and RENDER_DIR not in p.relative_to(folder).parts]
    if mode == "drumgizmo":
        free = [p for p in free if not DG_RE.match(p.stem)]  # couverts par les rendus multi-micros
    out = insts + ([] if mode == "kit" else [p for p in plan_notes(folder, free) if short_enough(p)])
    if mode == "kit":
        names: set[str] = set()
        for sfz, key, name in plan_kit(folder):
            safe = re.sub(r'[<>:"/\\|?*]+', " ", name).strip()
            base, n = safe, 1
            while safe.lower() in names:
                n += 1
                safe = f"{base} {n}"
            names.add(safe.lower())
            target = folder / RENDER_DIR / f"{safe}.wav"
            if target.exists() or render_kit_hit(sfz, key, target):
                out.append(target)
    if mode == "drumgizmo":
        for mix in plan_drumgizmo(folder):
            target = folder / RENDER_DIR / f"{mix.name}.wav"
            if not target.exists():
                render_mix(mix, target)
            out.append(target)
    return out
