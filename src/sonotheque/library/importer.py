"""Import de dossiers de sons personnels.

Parcourt un dossier (et ses sous-dossiers), ajoute chaque fichier audio à
la bibliothèque avec ce qu'on peut en déduire (type de son, genre, tempo
d'après le nom et le chemin) puis lance une première analyse audio.
Réimporter un dossier met à jour les fichiers sans créer de doublons.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from sonotheque.search.categories import CATEGORY_TREE, PARENT

log = logging.getLogger(__name__)

AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
LICENSE_UNKNOWN = "Droits non vérifiés"

# Mot-clé (nom ou dossier) -> catégorie. Un nom peut correspondre à plusieurs catégories
# (« Reverse Crash » = Reverses + Cymbales). L'ordre va du plus précis au plus général.
TYPE_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("808",), "808"),
    (("reese",), "Reese"),
    (("acid", "303"), "Acid"),
    (("wobble",), "Wobbles"),
    (("sub bass", "subbass", "sub "), "Sub-basses"),
    (("supersaw",), "Supersaws"),
    (("rhodes", "epiano", "e piano", "wurli", "electric piano"), "Pianos électriques"),
    (("piano",), "Pianos"),
    (("organ", "orgue"), "Orgues"),
    (("stab",), "Stabs"),
    (("chord", "accord"), "Chords"),
    (("drum loop", "drumloop", "beat loop", "top loop", "perc loop", "groove"), "Boucles de batterie"),
    (("kick", "bassdrum", "bass drum"), "Kicks"),
    (("snare", "snr"), "Snares"),
    (("clap",), "Claps"),
    (("hihat", "hi hat", "hat", "hh "), "Hi-hats"),
    (("crash", "ride", "cymbal", "cymbale"), "Cymbales"),
    (("tom",), "Toms"),
    (("rim",), "Rimshots"),
    (("shaker", "tamb"), "Shakers"),
    (("conga", "bongo", "cowbell", "perc"), "Percussions diverses"),
    (("vocal chop", "vox chop", "chop"), "Vocal chops"),
    (("vocal", "vox", "voice", "voix", "acapella"), "Chants"),
    (("guitar", "gtr", "guitare"), "Guitares"),
    (("string", "violin", "violon", "cello", "viola"), "Cordes"),
    (("brass", "cuivre", "trumpet", "trombone", "horn"), "Cuivres"),
    (("flute", "clarinet", "oboe", "woodwind", "bassoon"), "Bois"),
    (("orchestr",), "Instruments orchestraux"),
    (("downlifter", "downsweep", "fall"), "Downlifters"),
    (("riser", "uplifter", "build", "rise", "upsweep", "montee"), "Risers"),
    (("impact", "boom", "braam", "slam", "hit"), "Impacts"),
    (("sweep",), "Sweeps"),
    (("glitch", "stutter", "repeat"), "Glitches"),
    (("tape stop", "tapestop"), "Tape stops"),
    (("whoosh", "swoosh"), "Whooshes"),
    (("reverse", "reversed"), "Reverses"),
    (("transition",), "Transitions"),
    (("drone",), "Drones"),
    (("noise", "bruit"), "Bruits"),
    (("texture",), "Textures"),
    (("atmo", "ambience", "ambiance", "ambient", "soundscape", "field"), "Ambiances"),
    (("bass", "basse"), "Basses"),
    (("lead",), "Leads"),
    (("pad", "nappe"), "Pads"),
    (("pluck",), "Plucks"),
    (("arp",), "Arpeggios"),
    (("keys",), "Keys"),
    (("synth",), "Synthés"),
    (("drum", "percussion"), "Percussions"),
    (("loop", "boucle"), "Boucles"),
    (("fx", "sfx", "effect"), "FX"),
]
FX_FAMILY = set(CATEGORY_TREE["FX"]) | {"FX", "Ambiances", "Textures", "Drones", "Bruits"}

GENRE_KEYWORDS: list[tuple[str, str]] = [
    ("hard techno", "Hard Techno"), ("hardtechno", "Hard Techno"), ("industrial techno", "Industrial Techno"),
    ("melodic techno", "Melodic Techno"), ("deep house", "Deep House"), ("progressive house", "Progressive House"),
    ("psytrance", "Psytrance"), ("psy trance", "Psytrance"), ("drum and bass", "Drum & Bass"), ("dnb", "Drum & Bass"),
    ("drum & bass", "Drum & Bass"), ("dubstep", "Dubstep"), ("trance", "Trance"), ("techno", "Techno"),
    ("house", "House"), ("edm", "EDM"), ("ambient", "Ambient"), ("electro", "Electro"), ("cinematic", "Cinematic"),
    ("trailer", "Cinematic"), ("orchestral", "Classical"), ("classical", "Classical"), ("experimental", "Experimental"),
]

BPM_RE = re.compile(r"(?<!\d)(\d{2,3})\s*-?\s*bpm", re.I)


def _norm(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[_\-.]+", " ", text)


def _match(words: str) -> list[str]:
    found: list[str] = []
    for keys, category in TYPE_KEYWORDS:
        if any(re.search(rf"(?<![a-z0-9]){re.escape(k)}", words) for k in keys):
            if category not in found:
                found.append(category)
    # Une catégorie principale déjà couverte par une sous-catégorie trouvée est superflue.
    return [c for c in found if not any(PARENT.get(o) == c for o in found)]


def guess_categories(path: Path) -> list[str]:
    """Catégories d'après le nom du fichier, sinon d'après le dossier le plus proche qui en dit quelque chose.

    « Drum Loop » donne Boucles de batterie ; un dossier « Kicks » classe tous ses fichiers en Kicks.
    """
    for part in [path.stem, *(p.name for p in path.parents)]:
        found = _match(" " + _norm(part) + " ")
        if found:
            if "Boucles de batterie" in found:
                found = [c for c in found if PARENT.get(c) != "Percussions" and c != "Percussions"] or found
            return found
    return []


def guess_type(path: Path) -> str | None:
    """Catégorie principale déduite du nom (la plus précise)."""
    cats = guess_categories(path)
    return cats[0] if cats else None


def refresh_name_categories(conn) -> int:
    """Reclasse d'après les noms de fichiers les sons déjà importés (mise à niveau de la taxonomie)."""
    rows = conn.execute("SELECT id, path FROM sounds").fetchall()
    changed = 0
    with conn:
        for sid, path in rows:
            cats = guess_categories(Path(path))
            if not cats:
                continue
            conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin = 'nom'", (sid,))
            conn.executemany(
                "INSERT OR REPLACE INTO sound_categories (sound_id, category, confidence, origin) VALUES (?, ?, 1.0, 'nom')",
                [(sid, c) for c in cats],
            )
            fam_fx = cats[0] in FX_FAMILY
            conn.execute(
                "UPDATE sounds SET sound_type = ?, family = CASE WHEN ? THEN 'fx' ELSE family END WHERE id = ?",
                (cats[0], fam_fx, sid),
            )
            changed += 1
    return changed


def guess_genres(path: Path) -> set[str]:
    text = _norm(str(path))
    found, taken = set(), text
    for key, genre in GENRE_KEYWORDS:
        if re.search(rf"(?<![a-z]){re.escape(key)}(?![a-z])", taken):
            found.add(genre)
            taken = taken.replace(key, " ")  # « hard techno » ne compte pas aussi pour « techno »
    return found


def guess_bpm(path: Path) -> float | None:
    m = BPM_RE.search(path.stem)
    if m and 40 <= int(m.group(1)) <= 250:
        return float(m.group(1))
    return None


def find_audio_files(folder: Path) -> Iterator[Path]:
    """Sons et instruments (SF2, SFZ). Les échantillons utilisés par un SFZ ne sont pas listés un par un :
    l'instrument entier apparaît une seule fois."""
    from sonotheque.audio.instrument import INSTRUMENT_EXT, sfz_samples

    files = [p for p in sorted(folder.rglob("*")) if p.suffix.lower() in AUDIO_EXT | INSTRUMENT_EXT and p.is_file()]
    used: set[Path] = set()
    for p in files:
        if p.suffix.lower() == ".sfz":
            used.update(sfz_samples(p))
    for p in files:
        if not used or p.resolve() not in used:
            yield p


@dataclass
class ImportReport:
    added: int = 0
    updated: int = 0
    failed: int = 0


def import_folder(
    conn: sqlite3.Connection,
    folder: Path | str,
    progress: Callable[[int, int, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    analyse: bool = True,
    source: str | None = None,
    license: str | None = None,
    default_type: str | None = None,
    family: str | None = None,
    files: list[Path] | None = None,
) -> ImportReport:
    """`source`, `license` : provenance enregistrée pour chaque son (par défaut : nom du dossier, droits non vérifiés).
    `default_type`, `family` : utilisés quand le nom du fichier ne permet pas de deviner le type.
    `files` : liste précise des fichiers à indexer (banques triées) ; par défaut tout le dossier."""
    from sonotheque.analysis.basic import analyse_file

    folder = Path(folder)
    files = list(find_audio_files(folder)) if files is None else [Path(f) for f in files]
    report = ImportReport()
    for i, path in enumerate(files, start=1):
        if should_stop and should_stop():
            break
        if progress:
            progress(i, len(files), path.name)
        try:
            rel = path.relative_to(folder)
            categories = guess_categories(rel) or ([default_type] if default_type else []) or guess_categories(path)
            sound_type = categories[0] if categories else None
            if path.suffix.lower() in (".sf2", ".sfz"):
                fam = "instrument"
            else:
                fam = "fx" if sound_type in FX_FAMILY else (family or ("sample" if sound_type else None))
            row = {
                "path": str(path.resolve()),
                "name": path.stem.replace("_", " ").strip(),
                "sound_type": sound_type,
                "family": fam,
                "bpm": guess_bpm(path),
                "audio_format": {"aif": "aiff"}.get(path.suffix.lower().lstrip("."), path.suffix.lower().lstrip(".")),
                "source": source or folder.name,
                "license": license or LICENSE_UNKNOWN,
            }
            analysis = None
            if analyse:
                analysis, duration, _sr, _ch = analyse_file(str(path))
                row.update(
                    duration_s=duration,
                    evolution=analysis.evolution,
                    articulation=analysis.articulation,
                    freq_band=analysis.freq_band,
                )
            existing = conn.execute("SELECT id FROM sounds WHERE path = ?", (row["path"],)).fetchone()
            with conn:
                if existing:
                    sid = existing[0]
                    sets = ", ".join(f"{k} = ?" for k in row if k != "path")
                    conn.execute(f"UPDATE sounds SET {sets} WHERE id = ?", [v for k, v in row.items() if k != "path"] + [sid])
                    report.updated += 1
                else:
                    cols = ", ".join(row)
                    sid = conn.execute(
                        f"INSERT INTO sounds({cols}) VALUES ({', '.join('?' * len(row))})", list(row.values())
                    ).lastrowid
                    report.added += 1
                conn.execute("DELETE FROM sound_tags WHERE sound_id = ? AND kind = 'genre'", (sid,))
                conn.executemany(
                    "INSERT INTO sound_tags(sound_id, kind, tag, weight) VALUES (?, 'genre', ?, 0.8)",
                    [(sid, g) for g in sorted(guess_genres(Path(folder.name) / rel))],
                )
                conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin = 'nom'", (sid,))
                conn.executemany(
                    "INSERT OR REPLACE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, 1.0, 'nom')",
                    [(sid, c) for c in categories],
                )
                if analysis:
                    traits = [(sid, t, round(v, 2), c) for t, (v, c) in analysis.traits.items()]
                    conn.execute("DELETE FROM sound_trait_sources WHERE sound_id = ? AND origin = 'dsp'", (sid,))
                    conn.executemany(
                        "INSERT INTO sound_trait_sources(sound_id, trait, origin, value, confidence) VALUES (?, ?, 'dsp', ?, ?)",
                        traits,
                    )
                    conn.execute("DELETE FROM sound_traits WHERE sound_id = ?", (sid,))
                    conn.executemany(
                        "INSERT INTO sound_traits(sound_id, trait, value, confidence) VALUES (?, ?, ?, ?)", traits
                    )
        except Exception as exc:  # noqa: BLE001 — un fichier illisible ne bloque pas l'import
            log.warning("Import impossible pour %s : %s", path, exc)
            report.failed += 1
    return report
