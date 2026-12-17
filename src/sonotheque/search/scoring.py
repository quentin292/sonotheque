"""Score de pertinence d'un son par rapport aux critères.

Principes (cahier des charges, section 5) :
- Chaque critère actif donne une correspondance entre 0 et 1, pondérée.
- Un bouton non sélectionné n'a AUCUN effet.
- Une caractéristique inconnue ne pénalise pas : le critère est compté
  comme « neutre » (0,5) avec un faible poids, au lieu de compter comme
  un échec. Un son très bien décrit et qui correspond passe donc devant un
  son inconnu, mais un son inconnu n'est pas éliminé.
- La confiance du classement (catégorie sûre ou probable) module le score.
- Les filtres techniques et le type de son sont des conditions : un son qui
  ne les respecte pas est écarté, sauf si l'information est inconnue.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from sonotheque.search.categories import narrow
from sonotheque.search.criteria import SearchCriteria

# Poids relatifs des familles de critères.
W_TYPE = 1.2
W_TEXT = 1.0
# Poids donné à un critère dont l'information est inconnue (compté à 0,5).
W_UNKNOWN = 0.25
NEUTRAL = 0.5


@dataclass
class SoundProfile:
    """Ce que le moteur sait d'un son. Tout champ peut être inconnu (None / vide)."""

    id: int
    name: str
    sound_type: str | None = None
    categories: dict[str, float] = field(default_factory=dict)  # catégorie -> confiance
    duration_s: float | None = None
    bpm: float | None = None
    musical_key: str | None = None
    audio_format: str | None = None
    sample_rate: int | None = None
    keywords: str = ""  # nom, banque, étiquettes : pour la recherche texte


@dataclass
class ScoreResult:
    sound_id: int
    score: float  # 0 à 1
    matched: list[str]  # critères bien respectés (pour « pourquoi ce résultat »)
    unknown: list[str]  # critères impossibles à évaluer pour ce son
    known_ratio: float  # part des critères évalués

    @property
    def percent(self) -> int:
        return round(self.score * 100)

    @property
    def label(self) -> str:
        if self.score >= 0.85:
            return "Très pertinent"
        if self.score >= 0.65:
            return "Pertinent"
        if self.score >= 0.45:
            return "Partiel"
        return "Peu pertinent"


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def sound_categories(sound: SoundProfile) -> set[str]:
    cats = set(sound.categories)
    if sound.sound_type:
        cats.add(sound.sound_type)
    return cats


def passes_filters(sound: SoundProfile, criteria: SearchCriteria) -> bool:
    """Conditions strictes. Une information inconnue laisse passer le son."""
    if criteria.types:
        known = sound_categories(sound)
        if known and not (known & narrow(criteria.types)):
            return False

    t = criteria.technical
    if t.sample_rate is not None and sound.sample_rate is not None and sound.sample_rate != t.sample_rate:
        return False
    if sound.duration_s is not None:
        if t.duration_min is not None and sound.duration_s < t.duration_min:
            return False
        if t.duration_max is not None and sound.duration_s > t.duration_max:
            return False
    if sound.bpm is not None:
        if t.bpm_min is not None and sound.bpm < t.bpm_min:
            return False
        if t.bpm_max is not None and sound.bpm > t.bpm_max:
            return False
    for attr in ("musical_key", "audio_format"):
        wanted_value = getattr(t, attr)
        actual = getattr(sound, attr)
        if wanted_value is not None and actual is not None and _norm(actual) != _norm(wanted_value):
            return False
    return True


def score(sound: SoundProfile, criteria: SearchCriteria) -> ScoreResult | None:
    """Renvoie le score du son, ou None s'il est écarté par un filtre strict."""
    if not passes_filters(sound, criteria):
        return None

    total = 0.0
    weights = 0.0
    known_w = 0.0
    full_w = 0.0
    matched: list[str] = []
    unknown: list[str] = []

    def add(label: str, match: float | None, weight: float) -> None:
        nonlocal total, weights, known_w, full_w
        full_w += weight
        if match is None:
            unknown.append(label)
            total += NEUTRAL * W_UNKNOWN * weight
            weights += W_UNKNOWN * weight
            return
        known_w += weight
        total += match * weight
        weights += weight
        if match >= 0.75:
            matched.append(label)

    # Type de son (déjà filtré ; inconnu = neutre)
    if criteria.types:
        label = " / ".join(sorted(criteria.types))
        wanted = narrow(criteria.types)
        matches = [sound.categories.get(c, 1.0 if c == sound.sound_type else 0.0) for c in sound_categories(sound) & wanted]
        add(label, max(matches) if matches else None, W_TYPE)

    # Texte libre : part des mots trouvés
    words = [w for w in _norm(criteria.text).split() if len(w) > 2]
    if words:
        hay = _norm(f"{sound.name} {sound.keywords}")
        found = sum(1 for w in words if w in hay)
        add(f"« {criteria.text.strip()} »", found / len(words), W_TEXT)

    if weights == 0:
        # Aucun critère pondéré (recherche vide ou uniquement des filtres stricts).
        return ScoreResult(sound.id, 1.0, [], [], 1.0)
    return ScoreResult(sound.id, total / weights, matched, unknown, known_w / full_w if full_w else 1.0)


def rank(sounds: list[SoundProfile], criteria: SearchCriteria, limit: int | None = None) -> list[ScoreResult]:
    """Classe les sons du plus pertinent au moins pertinent (à score égal : le mieux décrit d'abord)."""
    results = [r for s in sounds if (r := score(s, criteria)) is not None]
    names = {s.id: s.name for s in sounds}
    results.sort(key=lambda r: (-r.score, -r.known_ratio, names[r.sound_id].lower()))
    return results[:limit] if limit else results
