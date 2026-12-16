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

log = logging.getLogger(__name__)

AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
LICENSE_UNKNOWN = "Droits non vérifiés"

# Mot-clé (nom ou dossier) -> type de son. Le premier trouvé l'emporte, du plus précis au plus général.
TYPE_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("downlifter", "downsweep", "fall"), "Downlifters"),
    (("riser", "uplifter", "build", "rise", "upsweep", "montee"), "Risers"),
    (("impact", "boom", "braam", "slam", "hit"), "Impacts"),
    (("sweep",), "Sweeps"),
    (("glitch", "stutter", "tape stop", "tapestop", "repeat"), "Glitches"),
    (("transition", "whoosh", "reverse", "crash"), "Transitions"),
    (("drone", "texture", "noise"), "Textures"),
    (("atmo", "ambience", "ambiance", "ambient", "soundscape"), "Ambiances"),
    (("bass", "basse", "808", "reese", "sub"), "Basses"),
    (("lead",), "Leads"),
    (("pad", "nappe"), "Pads"),
    (("pluck",), "Plucks"),
    (("arp",), "Arpeggios"),
    (("piano", "keys", "rhodes", "organ", "orgue", "epiano"), "Keys"),
    (("string", "violin", "violon", "cello", "brass", "cuivre", "orchestr", "flute", "woodwind"), "Instruments orchestraux"),
    (("kick", "snare", "hat", "clap", "perc", "tom", "cymbal", "ride", "shaker", "drum"), "Percussions"),
    (("fx", "sfx", "effect"), "FX"),
]
FX_FAMILY = {"FX", "Transitions", "Risers", "Impacts", "Sweeps", "Glitches", "Downlifters", "Ambiances", "Textures"}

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


def guess_type(path: Path) -> str | None:
    """D'abord le nom du fichier, puis les dossiers du plus proche au plus lointain."""
    for part in [path.stem, *(p.name for p in path.parents)]:
        words = _norm(part)
        for keys, sound_type in TYPE_KEYWORDS:
            if any(re.search(rf"(?<![a-z]){re.escape(k)}", words) for k in keys):
                return sound_type
    return None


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
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() in AUDIO_EXT and p.is_file():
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
) -> ImportReport:
    """`source`, `license` : provenance enregistrée pour chaque son (par défaut : nom du dossier, droits non vérifiés).
    `default_type`, `family` : utilisés quand le nom du fichier ne permet pas de deviner le type."""
    from sonotheque.analysis.basic import analyse_file

    folder = Path(folder)
    files = list(find_audio_files(folder))
    report = ImportReport()
    for i, path in enumerate(files, start=1):
        if should_stop and should_stop():
            break
        if progress:
            progress(i, len(files), path.name)
        try:
            rel = path.relative_to(folder)
            sound_type = guess_type(rel) or default_type or guess_type(path)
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
                if analysis:
                    conn.execute("DELETE FROM sound_traits WHERE sound_id = ?", (sid,))
                    conn.executemany(
                        "INSERT INTO sound_traits(sound_id, trait, value, confidence) VALUES (?, ?, ?, ?)",
                        [(sid, t, round(v, 2), c) for t, (v, c) in analysis.traits.items()],
                    )
        except Exception as exc:  # noqa: BLE001 — un fichier illisible ne bloque pas l'import
            log.warning("Import impossible pour %s : %s", path, exc)
            report.failed += 1
    return report
