"""Emplacements des données utilisateur.

Les données (base, favoris, réglages, cache) sont stockées hors du dossier
d'installation : une mise à jour ou une réinstallation ne les touche jamais.
"""

from __future__ import annotations

import os
from pathlib import Path

from sonotheque import APP_ID


def data_dir() -> Path:
    override = os.environ.get("SONOTHEQUE_DATA_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / f"{APP_ID}Data"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_ID.lower()
    base.mkdir(parents=True, exist_ok=True)
    return base


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
