"""Exporter un instrument ou un son vers un dossier (pour FL Studio ou ailleurs).

- son simple (WAV, FLAC…) : copie du fichier, à glisser dans le Sampler ou le Slicer ;
- SoundFont (.sf2) : copie du fichier, à ouvrir avec Fruity SoundFont Player ;
- SFZ : le fichier .sfz et tous ses échantillons, dans un dossier à son nom, en gardant
  leur organisation pour que l'instrument fonctionne tel quel (DirectWave, sfizz…).
Un fichier existant n'est jamais remplacé : « Nom (2).wav ».
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from sonotheque.audio.instrument import sfz_samples


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
        i += 1


def export_instrument(source: str | Path, dest_dir: str | Path) -> Path:
    """Copie l'instrument dans dest_dir. Renvoie le chemin du fichier principal exporté."""
    src, dest_dir = Path(source), Path(dest_dir)
    if not src.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {src}")
    if src.suffix.lower() != ".sfz":
        target = _unique(dest_dir / src.name)
        shutil.copy2(src, target)
        return target
    folder = _unique(dest_dir / src.stem)
    folder.mkdir(parents=True)
    samples = [p for p in sfz_samples(src) if p.is_file()]
    # Base commune : les échantillons peuvent être dans « ../Samples » ; on reproduit l'arborescence utile.
    base = Path(os.path.commonpath([str(src.parent.resolve()), *(str(p) for p in samples)]))
    target = folder / src.resolve().relative_to(base)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, target)
    for sample in samples:
        out = folder / sample.relative_to(base)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample, out)
    return target
