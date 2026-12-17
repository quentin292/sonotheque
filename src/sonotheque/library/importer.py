"""Import de dossiers de sons personnels.

Parcourt un dossier (et ses sous-dossiers), ajoute chaque fichier audio à
la bibliothèque avec ce qu'on peut en déduire (indice de type et tempo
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

from sonotheque.library.taxonomy import FAMILY_OF, LEGACY

log = logging.getLogger(__name__)

AUDIO_EXT = {".wav", ".aif", ".aiff", ".flac", ".ogg", ".mp3"}
LICENSE_UNKNOWN = "Droits non vérifiés"

BPM_RE = re.compile(r"(?<!\d)(\d{2,3})\s*-?\s*bpm", re.I)


def guess_categories(path: Path) -> list[str]:
    """Indice tiré du nom du fichier, sinon du dossier le plus proche : [sous-catégorie, famille].

    Provisoire : l'écoute du son (analysis/identify.py) décide ensuite.
    """
    from sonotheque.analysis.identify import name_hint

    for part in [path.stem, *(p.name for p in path.parents)]:
        sub = name_hint(part)
        if sub:
            return [sub, FAMILY_OF[sub]]
    return []


def guess_type(path: Path) -> str | None:
    """Sous-catégorie déduite du nom."""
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
                "INSERT OR REPLACE INTO sound_categories (sound_id, category, confidence, origin) VALUES (?, ?, 0.5, 'nom')",
                [(sid, c) for c in cats],
            )
            fam_fx = cats[1] == "FX"
            conn.execute(
                "UPDATE sounds SET sound_type = ?, family = CASE WHEN ? THEN 'fx' ELSE family END WHERE id = ?",
                (cats[0], fam_fx, sid),
            )
            changed += 1
    return changed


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
            default = LEGACY.get(default_type or "", default_type)
            categories = guess_categories(rel) or ([default, FAMILY_OF[default]] if default in FAMILY_OF else [])
            categories = categories or guess_categories(path)
            sound_type = categories[0] if categories else None
            if path.suffix.lower() in (".sf2", ".sfz"):
                fam = "instrument"
            else:
                fam = "fx" if FAMILY_OF.get(sound_type or "") == "FX" else (family or ("sample" if sound_type else None))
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
            analysis = rate = channels = None
            if analyse:
                analysis, duration, rate, channels = analyse_file(str(path))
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
                if rate:
                    conn.execute("INSERT OR IGNORE INTO sound_meta(sound_id) VALUES (?)", (sid,))
                    conn.execute("UPDATE sound_meta SET sample_rate = ?, channels = ? WHERE sound_id = ?", (rate, channels, sid))
                conn.execute("DELETE FROM sound_categories WHERE sound_id = ? AND origin = 'nom'", (sid,))
                conn.executemany(
                    "INSERT OR REPLACE INTO sound_categories(sound_id, category, confidence, origin) VALUES (?, ?, 0.5, 'nom')",
                    [(sid, c) for c in categories],
                )
        except Exception as exc:  # noqa: BLE001 — un fichier illisible ne bloque pas l'import
            log.warning("Import impossible pour %s : %s", path, exc)
            report.failed += 1
    return report
