"""Reconnaissance du type réel d'un son, à partir de son contenu audio.

Deux avis indépendants, qui doivent concorder :

1. **L'écoute du modèle CLAP** : le son est comparé à des descriptions de
   chaque sous-catégorie (« a kick drum one shot », « an 808 bass »…).
2. **Les mesures du signal** : durée, attaque, chute, hauteur et sa
   stabilité, part de grave et d'aigu, caractère bruité ou tonal, rythme
   (plusieurs frappes régulières = boucle). Chaque sous-catégorie a des
   conditions physiques (une 808 est grave, tonale et décroît ; un
   charleston fermé est court et aigu…). Une sous-catégorie que les
   mesures contredisent est écartée.

Le nom du fichier n'est qu'un indice : il peut départager deux
sous-catégories plausibles, jamais imposer la sienne contre l'audio.
Quand le doute persiste, le son est mis « À vérifier » avec ses deux
meilleures hypothèses, plutôt que rangé au hasard.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from sonotheque.library.taxonomy import FAMILY_OF, SUBCATEGORIES

SR = 22050


# ───────────────────────── mesures du signal ─────────────────────────


@dataclass
class Features:
    duration: float
    attack: float  # s, de 10 % à 90 % de la crête
    decay: float  # s, de la crête à -30 dB
    sustained: float  # part de la durée au-dessus de -20 dB
    f0: float | None  # Hz, hauteur principale si le son est tonal
    tonal: float  # 0 (bruit) … 1 (note pure)
    glide: float  # demi-tons entre le début et la suite de la note (négatif = descend)
    centroid: float  # Hz
    low: float  # part d'énergie sous 150 Hz
    high: float  # part d'énergie au-dessus de 5 kHz
    flatness: float  # 0 tonal … 1 bruit blanc
    onsets: int  # nombre de frappes
    regular: float  # 0 … 1 : régularité des frappes (boucle)
    rising: float  # pente du niveau sur la durée (> 0 : monte)
    brightening: float  # pente du centre spectral (> 0 : s'éclaircit)
    tail_end: float  # niveau des 5 derniers % par rapport à la crête (dB) : coupé net si proche de 0
    peak_pos: float  # position de la crête (0 = début, 1 = fin)

    def as_dict(self) -> dict:
        return {k: (None if v is None else round(float(v), 4)) for k, v in self.__dict__.items()}


def _frames(x: np.ndarray, n: int, hop: int) -> np.ndarray:
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    count = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(count)[:, None]
    return x[idx]


def _yin_f0(seg: np.ndarray, sr: int, fmin: float = 30.0, fmax: float = 1600.0) -> tuple[float | None, float]:
    """Hauteur (Hz) et netteté (0..1) par la méthode YIN simplifiée."""
    n = len(seg)
    tmax = min(int(sr / fmin), n // 2)
    tmin = max(2, int(sr / fmax))
    if tmax <= tmin + 2:
        return None, 0.0
    x = seg - seg.mean()
    w = n - tmax
    d = np.array([np.sum((x[:w] - x[t : t + w]) ** 2) for t in range(tmax)])
    cmnd = np.ones_like(d)
    cmnd[1:] = d[1:] * np.arange(1, tmax) / (np.cumsum(d[1:]) + 1e-12)
    region = cmnd[tmin:tmax]
    below = np.flatnonzero(region < 0.15)
    t = (below[0] if len(below) else int(np.argmin(region))) + tmin
    # On descend jusqu'au minimum local.
    while t + 1 < tmax and cmnd[t + 1] < cmnd[t]:
        t += 1
    clarity = float(np.clip(1 - cmnd[t], 0, 1))
    if t <= 0:
        return None, 0.0
    a, b, c = cmnd[t - 1], cmnd[t], cmnd[t + 1] if t + 1 < tmax else cmnd[t]
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return sr / (t + shift), clarity


def measure(x: np.ndarray, sr: int) -> Features:
    """Mesures objectives sur un son mono (déjà limité à quelques secondes)."""
    import soxr

    if sr != SR:
        x = soxr.resample(x.astype(np.float64), sr, SR)
    x = np.asarray(x, dtype=np.float64)
    duration = len(x) / SR
    peak = float(np.max(np.abs(x))) + 1e-12
    x = x / peak

    hop = 256
    env = np.sqrt(np.mean(_frames(x, 512, hop) ** 2, axis=1)) + 1e-9
    env_db = 20 * np.log10(env / env.max())
    t = np.arange(len(env)) * hop / SR
    ipk = int(np.argmax(env))
    above10 = np.flatnonzero(env >= 0.1 * env.max())
    above90 = np.flatnonzero(env >= 0.9 * env.max())
    attack = max(0.0, (above90[0] - above10[0]) * hop / SR) if len(above10) and len(above90) else 0.0
    after = np.flatnonzero(env_db[ipk:] < -30)
    decay = (after[0] * hop / SR) if len(after) else duration - t[ipk]
    sustained = float(np.mean(env_db > -20))
    tail_n = max(1, len(env) // 20)
    tail_end = float(np.max(env_db[-tail_n:]))
    peak_pos = ipk / max(len(env) - 1, 1)
    slope = np.polyfit(t, env_db, 1)[0] * duration if len(env) > 3 else 0.0

    # Spectre global et par tranche.
    n_fft = 2048
    fr = _frames(x, n_fft, 512) * np.hanning(n_fft)
    spec = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    energy = spec.sum(1) + 1e-12
    total = spec.sum(0)
    tot = total.sum() + 1e-12
    centroid = float((total * freqs).sum() / tot)
    low = float(total[freqs < 150].sum() / tot)
    high = float(total[freqs > 5000].sum() / tot)
    loud = energy > energy.max() * 1e-3
    cent_t = (spec * freqs).sum(1) / energy
    tt = np.arange(len(cent_t))
    brightening = float(np.polyfit(tt[loud], np.log2(cent_t[loud] + 1), 1)[0] * len(cent_t)) if loud.sum() > 3 else 0.0
    band = spec[:, (freqs > 100) & (freqs < 10000)] + 1e-20
    flat_t = np.exp(np.mean(np.log(band), axis=1)) / np.mean(band, axis=1)
    flatness = float(np.average(flat_t, weights=energy))

    # Hauteur : sur la partie la plus forte après l'attaque, puis un peu plus loin (glissé de la 808).
    win = int(0.08 * SR)
    start = min(len(x) - 1, ipk * hop + int(0.01 * SR))
    f0, clarity = _yin_f0(x[start : start + win], SR) if len(x) - start >= win // 2 else (None, 0.0)
    glide = 0.0
    later = start + int(0.15 * SR)
    if f0 and len(x) - later >= win:
        f1, c1 = _yin_f0(x[later : later + win], SR)
        if f1 and c1 > 0.5:
            glide = float(12 * np.log2(f1 / f0))
    tonal = float(np.clip(clarity * (1 - flatness), 0, 1))

    # Frappes : pics de la dérivée du niveau.
    flux = np.maximum(0, np.diff(env_db, prepend=env_db[0]))
    thr = max(6.0, np.percentile(flux, 98) * 0.5)
    hits = np.flatnonzero((flux > thr) & (env_db > -30))
    onsets_t: list[int] = []
    for h in hits:
        if not onsets_t or h - onsets_t[-1] > int(0.06 * SR / hop):
            onsets_t.append(int(h))
    regular = 0.0
    if len(onsets_t) >= 4:
        gaps = np.diff(onsets_t)
        regular = float(np.clip(1 - np.std(gaps) / (np.mean(gaps) + 1e-9), 0, 1))

    return Features(
        duration=duration, attack=attack, decay=float(decay), sustained=sustained,
        f0=f0 if tonal > 0.35 else None, tonal=tonal, glide=glide, centroid=centroid, low=low, high=high,
        flatness=flatness, onsets=len(onsets_t), regular=regular, rising=float(slope),
        brightening=brightening, tail_end=tail_end, peak_pos=float(peak_pos),
    )


# ───────────────────────── conditions physiques ─────────────────────────


def compatible(sub: str, f: Features) -> bool | None:
    """Les mesures autorisent-elles cette sous-catégorie ? None = aucune condition."""
    perc = f.attack < 0.03
    low_pitched = f.f0 is not None and f.f0 < 120
    rules: dict[str, bool] = {
        "Kick": perc and f.duration < 2.0 and (f.low > 0.25 or (f.f0 or 999) < 120) and f.onsets <= 2,
        "Snare": perc and f.duration < 2.5 and f.centroid > 700 and f.low < 0.5 and f.onsets <= 2,
        "Clap": f.duration < 2.0 and f.centroid > 700 and f.low < 0.35 and f.onsets <= 4,
        "Closed Hi-Hat": perc and f.duration < 0.8 and f.decay < 0.35 and f.centroid > 3000 and f.low < 0.15,
        "Open Hi-Hat": perc and f.decay >= 0.2 and f.centroid > 3000 and f.low < 0.15 and f.duration < 4,
        "Ride": perc and f.centroid > 2000 and f.low < 0.2 and f.decay > 0.4,
        "Crash": perc and f.centroid > 2000 and f.low < 0.2 and f.decay > 0.6,
        "Cymbal": perc and f.centroid > 2000 and f.low < 0.2 and f.decay > 0.3,
        "Percussion": perc and f.duration < 3 and f.onsets <= 3,
        "Tom": perc and f.duration < 3 and f.centroid < 2500 and f.onsets <= 2,
        "Rimshot": perc and f.duration < 1.0 and f.centroid > 800 and f.onsets <= 2,
        "Shaker": f.duration < 2.0 and f.centroid > 3000 and f.low < 0.15,
        "Tambourine": f.duration < 2.5 and f.centroid > 3000 and f.low < 0.15,
        "Drum Fill": f.onsets >= 3 and f.duration < 6,
        "808": low_pitched and f.decay > 0.25 and f.duration > 0.3 and f.low > 0.4 and f.flatness < 0.2,
        "Sub Bass": low_pitched and f.low > 0.5 and f.centroid < 400 and f.flatness < 0.15 and f.attack >= 0.005,
        "Synth Bass": f.f0 is not None and f.f0 < 260,
        "Analog Bass": f.f0 is not None and f.f0 < 260,
        "Reese Bass": f.f0 is None or f.f0 < 260,  # le désaccord brouille la hauteur
        "Acid Bass": f.f0 is not None and f.f0 < 330,
        "FM Bass": f.f0 is None or f.f0 < 260,
        "Bass One-Shot": f.low > 0.25 and f.duration < 4,
        "Pad": f.duration > 1.0 and f.attack > 0.02 and f.sustained > 0.4,
        "Pluck": f.decay < 1.5 and f.attack < 0.03,
        "Arpeggio": f.onsets >= 3,
        "Synth Chord": f.duration > 0.1,
        "Synth Texture": f.duration > 1.5,
        "Riser": f.duration > 0.8 and (f.rising > 6 or f.brightening > 0.5) and f.peak_pos > 0.5,
        "Downlifter": f.duration > 0.8 and (f.rising < -6 or f.brightening < -0.5) and f.peak_pos < 0.5,
        "Reverse": f.duration > 0.4 and f.peak_pos > 0.6 and f.tail_end > -18,
        "Impact": perc and f.duration > 0.4 and f.peak_pos < 0.2,
        "Bass Drop": f.duration > 0.4 and f.low > 0.3 and f.peak_pos < 0.4,
        "Sweep": f.duration > 0.5 and f.flatness > 0.15,
        "Whoosh": f.duration > 0.3 and f.duration < 6,
        "Noise FX": f.flatness > 0.2,
        "Stutter": f.onsets >= 3,
        "Glitch": f.duration < 6,
        "Spoken Word": f.duration > 0.5,
    }
    return rules.get(sub)


# ───────────────────────── indices tirés du nom ─────────────────────────

# Du plus précis au plus général : « Sub Drop » est un Bass Drop avant d'être un Sub, « Reverse Cymbal »
# un Reverse avant d'être une cymbale, « Chord Stab » un accord avant d'être un lead.
NAME_HINTS: list[tuple[str, str]] = [
    (r"tape ?stop|transition", "Transition"), (r"sub ?drop|bass ?drop", "Bass Drop"), (r"reverse|\brev\b", "Reverse"),
    (r"riser|uplifter|build ?up", "Riser"), (r"downlifter|downer", "Downlifter"), (r"impact|\bboom\b", "Impact"),
    (r"sweep", "Sweep"), (r"whoosh|swoosh", "Whoosh"), (r"glitch", "Glitch"), (r"stutter", "Stutter"),
    (r"braam|cinematic|cinematique", "Cinematic FX"),
    (r"\b808s?\b", "808"), (r"reese", "Reese Bass"), (r"acid|303", "Acid Bass"), (r"\bfm ?bass", "FM Bass"),
    (r"sub ?bass|\bsub\b", "Sub Bass"),
    (r"kicks?\b|\bkd\b|\bbd\b|bassdrum", "Kick"), (r"rim ?shot|side ?stick|\brim\b", "Rimshot"),
    (r"snares?|\bsn\b", "Snare"), (r"claps?\b", "Clap"),
    (r"(closed|cl|chh|tight).?(hi.?hat|hh|hat)|\bchh\b", "Closed Hi-Hat"),
    (r"open.?(hi.?hat|hh|hat)|(hi.?hat|hh|hat).?open|\bohh\b", "Open Hi-Hat"), (r"\bride\b", "Ride"), (r"crash", "Crash"),
    (r"cymbal|china|splash", "Cymbal"), (r"\btoms?\b|floor ?tom", "Tom"),
    (r"shaker|maraca", "Shaker"), (r"tambourine|\btamb\b", "Tambourine"), (r"\bfill\b", "Drum Fill"),
    (r"conga|bongo|cowbell|djembe|cajon|darbouka|woodblock|clave|cabasa|\bperc", "Percussion"),
    (r"hi.?hat|\bhh\b|\bhats?\b", "Closed Hi-Hat"),
    (r"chord", "Synth Chord"), (r"\bstabs?\b", "Synth One-Shot"), (r"pluck", "Pluck"), (r"\bpads?\b", "Pad"),
    (r"\barp", "Arpeggio"), (r"\bleads?\b|supersaw", "Lead"), (r"drone|texture", "Synth Texture"),
    (r"rhodes|wurli|e.?piano|electric piano", "Electric Piano"), (r"piano", "Piano"), (r"organ", "Organ"),
    (r"violin|viola", "Violin"), (r"cello|contrabass|double ?bass", "Cello"), (r"strings?\b", "Strings"),
    (r"trumpet|trombone|tuba|horn|brass", "Brass"), (r"flute|clarinet|oboe|bassoon|sax|piccolo|pipes", "Woodwinds"),
    (r"bass ?guitar|jazz ?bass|p ?bass|slap", "Bass Guitar"), (r"guitar|banjo|ganjo|ukulele", "Guitar"),
    (r"marimba|xylo|vibraphone|glock|celesta|\bbells?\b", "Mallet Instruments"), (r"harp|timpani", "Orchestral Instruments"),
    (r"noise", "Noise FX"), (r"metal|industrial", "Industrial FX"),
    (r"vocal|vox|voice", "Vocal One-Shot"), (r"\bchop", "Vocal Chop"), (r"\bbass\b", "Synth Bass"),
]
_NAME_RE = [(re.compile(p, re.I), sub) for p, sub in NAME_HINTS]


def name_hint(text: str) -> str | None:
    t = re.sub(r"[_\-.]+", " ", text)
    for rx, sub in _NAME_RE:
        if rx.search(t):
            return sub
    return None


# ───────────────────────── décision ─────────────────────────


@dataclass
class Identification:
    sub: str | None  # sous-catégorie retenue, ou None si à vérifier
    confidence: float
    candidates: list[tuple[str, float]] = field(default_factory=list)  # meilleures hypothèses
    reject: str | None = None  # « boucle de batterie », « boucle musicale », « ambiance »
    reason: str = ""

    @property
    def family(self) -> str | None:
        return FAMILY_OF.get(self.sub or "")


@lru_cache(maxsize=1)
def _prompt_vectors() -> dict[str, np.ndarray]:
    data = np.load(Path(__file__).with_name("prompts.npz"))
    return {str(p): v for p, v in zip(data["prompts"], data["vectors"])}


def _mean(prompts: tuple[str, ...]) -> np.ndarray:
    vecs = _prompt_vectors()
    v = np.mean([vecs[p] for p in prompts], axis=0)
    return v / np.linalg.norm(v)


@lru_cache(maxsize=1)
def _type_matrix() -> tuple[list[str], np.ndarray, list[str], np.ndarray]:
    from sonotheque.analysis.labels import REJECT_PROMPTS, TYPE_PROMPTS

    subs = list(SUBCATEGORIES)
    T = np.stack([_mean(TYPE_PROMPTS[s]) for s in subs])
    rej = list(REJECT_PROMPTS)
    R = np.stack([_mean(REJECT_PROMPTS[r]) for r in rej])
    return subs, T, rej, R


TEMPERATURE = 0.02  # écart de similarité CLAP -> probabilités (descriptions écrites)
REF_TEMPERATURE = 0.03  # idem pour les sons de référence
REF_K = 9  # nombre de références voisines consultées
REF_WEIGHT = 0.7  # part des références dans la décision (le reste : descriptions écrites)
MIN_PROB = 0.45  # probabilité minimale de la sous-catégorie retenue
MIN_MARGIN = 1.8  # rapport minimal entre la première et la deuxième hypothèse
CONFIRM_PROB = 0.05  # une catégorie annoncée (pack, dossier, nom) est confirmée si l'écoute lui donne au moins ceci
GATE = 0.3  # une sous-catégorie que les mesures rendent improbable garde 30 % de sa probabilité


@lru_cache(maxsize=1)
def _references() -> tuple[np.ndarray, np.ndarray] | None:
    """Sons de référence (empreintes CLAP + sous-catégorie), voir tools/build_refs.py."""
    path = Path(__file__).with_name("refs.npz")
    if not path.exists():
        return None
    z = np.load(path)
    emb = z["emb"].astype(np.float32)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9
    subs, _, _, _ = _type_matrix()
    pos = {s: i for i, s in enumerate(subs)}
    idx = np.array([pos.get(str(s), -1) for s in z["sub"]])
    keep = idx >= 0
    return emb[keep], idx[keep]


def probabilities(embedding: np.ndarray) -> np.ndarray:
    """Probabilité de chaque sous-catégorie d'après l'écoute seule (références + descriptions)."""
    subs, T, _, _ = _type_matrix()
    sims = T @ embedding
    zs = np.exp((sims - sims.max()) / TEMPERATURE)
    zs /= zs.sum()
    refs = _references()
    if refs is None:
        return zs
    E, idx = refs
    cos = E @ (embedding / (np.linalg.norm(embedding) + 1e-9))
    top = np.argsort(-cos)[:REF_K]
    w = np.exp((cos[top] - cos[top].max()) / REF_TEMPERATURE)
    pk = np.bincount(idx[top], weights=w, minlength=len(subs))
    pk /= pk.sum()
    return REF_WEIGHT * pk + (1 - REF_WEIGHT) * zs


def identify(embedding: np.ndarray | None, f: Features, name: str = "", declared: str | None = None) -> Identification:
    """Combine l'écoute (CLAP : références + descriptions), les mesures du signal et les indices du pack.

    `declared` est la catégorie annoncée par la banque ou son dossier, sinon celle que suggère le nom du
    fichier : elle n'est retenue que si l'écoute la place parmi les trois hypothèses les plus probables.
    Si l'écoute la contredit, le son va dans « À vérifier » plutôt que d'être classé au hasard.
    """
    hint = name_hint(name)
    # Boucles et longues prises : mesures d'abord (plusieurs frappes régulières).
    if f.onsets >= 4 and f.regular > 0.6 and f.duration > 1.5:
        return Identification(None, 0.0, [], "boucle", "plusieurs frappes régulières")
    if embedding is None:
        guess = declared or hint
        if guess and compatible(guess, f) is not False:
            return Identification(None, 0.3, [(guess, 0.3)], None, "pas d'écoute IA : à vérifier")
        return Identification(None, 0.0, [], None, "pas d'écoute IA")
    subs, T, rej, R = _type_matrix()
    sims = T @ embedding
    rsims = R @ embedding
    if float(rsims.max()) > float(sims.max()) + 0.02 and f.duration > 2.0:
        return Identification(None, 0.0, [], rej[int(np.argmax(rsims))], "reconnu comme boucle ou prise longue")
    allowed = np.array([compatible(s, f) is not False for s in subs])
    p = probabilities(embedding)
    p = np.where(allowed, p, GATE * p)
    p /= p.sum()
    order = np.argsort(-p)
    cands = [(subs[i], round(float(p[i]), 3)) for i in order[:3] if p[i] > 0.01]
    best, p1 = subs[order[0]], float(p[order[0]])
    p2 = float(p[order[1]]) if len(order) > 1 else 0.0
    pos = {s: i for i, s in enumerate(subs)}
    announced = declared if declared in pos else hint
    if announced in pos:
        # Ce que disent la banque, le dossier ou le nom n'est retenu que si l'écoute le rend plausible.
        if p[pos[announced]] >= CONFIRM_PROB and announced in dict(cands[:3]):
            return Identification(announced, round(float(max(p[pos[announced]], 0.5)), 3), cands, None,
                                  "annoncé et confirmé à l'écoute")
        return Identification(None, round(p1, 3), cands, None,
                              f"annoncé {announced}, entendu " + " / ".join(c for c, _ in cands[:2]))
    if p1 >= MIN_PROB and p1 >= MIN_MARGIN * p2:
        return Identification(best, round(p1, 3), cands, None, "écoute")
    return Identification(None, round(p1, 3), cands, None, "hésitation entre " + " / ".join(c for c, _ in cands[:2]))
