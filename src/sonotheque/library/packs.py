"""Banques de sons intégrées : catalogue, téléchargement, installation, import.

Le catalogue (`banques.json`, livré avec l'application et mis à jour en
ligne) liste des banques dont la licence autorise l'usage et la diffusion
(CC0, CC BY, domaine public…). Chaque banque est téléchargée **depuis sa
source d'origine** (elle n'est jamais rehébergée), ou générée localement
pour la banque « Sonothèque FX & Techno ».

Chaque banque installée vit dans `data_dir()/banques/<id>/` avec un fichier
`pack.json` qui garde sa provenance. Ses champs `id`, `name`, `version`,
`source`, `source_url`, `license`, `license_status` et `credit` sont stables :
d'autres modules (instruments SF2/SFZ) les lisent.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tarfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from sonotheque import REPO_URL, __version__

log = logging.getLogger(__name__)

CATALOGUE_FORMAT = 1
REMOTE_CATALOGUE = REPO_URL.replace("github.com", "raw.githubusercontent.com") + "/main/src/sonotheque/library/banques.json"
PACK_FIELDS = ("id", "name", "version", "author", "source", "source_url", "license", "license_status", "credit")

Progress = Callable[[str, float], None]  # (texte, fraction 0..1)


class PackError(Exception):
    pass


@dataclass
class Pack:
    id: str
    name: str
    description: str
    author: str
    url: str
    archive: str  # zip | tar.xz | generated
    size_mb: float
    source: str
    source_url: str
    license: str
    license_status: str
    credit: str = ""
    sound_type: str | None = None
    family: str | None = None
    version: str = "1"
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> Pack:
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d and k != "extra"}
        return cls(**known, extra={k: v for k, v in d.items() if k not in cls.__dataclass_fields__})

    def info(self) -> dict:
        return {k: getattr(self, k) for k in PACK_FIELDS}


# ───────────────────────── emplacements et état ─────────────────────────


def banks_dir() -> Path:
    from sonotheque.paths import data_dir

    path = data_dir() / "banques"
    path.mkdir(parents=True, exist_ok=True)
    return path


def auto_enabled() -> bool:
    """Le téléchargement automatique est coupé pour les tests et sur demande."""
    return not os.environ.get("SONOTHEQUE_NO_BANKS") and not os.environ.get("PYTEST_CURRENT_TEST")


class State:
    """`state.json` : banques installées et réglages (banques désactivées)."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or banks_dir()
        self.path = self.root / "state.json"
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("installed", {})
        self.data.setdefault("disabled", [])

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def installed(self, pack_id: str) -> dict | None:
        return self.data["installed"].get(pack_id)

    def is_current(self, pack: Pack) -> bool:
        entry = self.installed(pack.id)
        return bool(entry and entry.get("version") == pack.version and entry.get("imported"))

    def is_disabled(self, pack_id: str) -> bool:
        return pack_id in self.data["disabled"]

    def set_disabled(self, pack_id: str, disabled: bool) -> None:
        d = set(self.data["disabled"])
        (d.add if disabled else d.discard)(pack_id)
        self.data["disabled"] = sorted(d)
        self.save()

    def mark(self, pack: Pack, **values) -> None:
        entry = self.data["installed"].setdefault(pack.id, {})
        entry.update(values, version=pack.version)
        self.save()


# ───────────────────────── catalogue ─────────────────────────


def bundled_catalogue() -> list[Pack]:
    text = resources.files("sonotheque.library").joinpath("banques.json").read_text(encoding="utf-8")
    return [Pack.from_dict(p) for p in json.loads(text)["packs"]]


def load_catalogue(online: bool = True, timeout: float = 8) -> list[Pack]:
    """Catalogue en ligne s'il est lisible (nouvelles banques sans nouvelle version), sinon celui livré."""
    if online:
        try:
            req = urllib.request.Request(REMOTE_CATALOGUE, headers={"User-Agent": f"Sonotheque/{__version__}"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            if data.get("format") == CATALOGUE_FORMAT:
                return [Pack.from_dict(p) for p in data["packs"]]
        except Exception as exc:  # noqa: BLE001 — hors ligne : catalogue livré
            log.info("Catalogue en ligne indisponible : %s", exc)
    return bundled_catalogue()


def pending(packs: list[Pack], state: State) -> list[Pack]:
    """Banques à installer ou à mettre à jour, les plus légères d'abord."""
    todo = [p for p in packs if not state.is_disabled(p.id) and not state.is_current(p)]
    return sorted(todo, key=lambda p: (p.archive != "generated", p.size_mb))


# ───────────────────────── téléchargement et extraction ─────────────────────────


def download(url: str, dest: Path, progress: Progress | None = None, should_stop: Callable[[], bool] | None = None, label: str = "") -> None:
    """Télécharge avec reprise (Range) : une coupure ne fait pas tout recommencer."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(5):
        done = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": f"Sonotheque/{__version__}"}
        if done:
            headers["Range"] = f"bytes={done}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                if done and r.getcode() != 206:
                    done = 0  # le serveur ne reprend pas : on recommence
                length = r.headers.get("Content-Length")
                total = int(length) + done if length else None
                last = 0.0
                with open(part, "ab" if done else "wb") as f:
                    while chunk := r.read(1 << 20):
                        if should_stop and should_stop():
                            raise PackError("Arrêt demandé")
                        f.write(chunk)
                        done += len(chunk)
                        if progress and time.monotonic() - last > 0.3:
                            last = time.monotonic()
                            mb = done / 1e6
                            text = f"{label} : {mb:.0f} / {total / 1e6:.0f} Mo" if total else f"{label} : {mb:.0f} Mo"
                            progress(text, done / total if total else 0.0)
            part.replace(dest)
            return
        except PackError:
            raise
        except Exception as exc:  # noqa: BLE001 — réseau instable : nouvel essai
            log.warning("Téléchargement interrompu (%s), essai %d : %s", url, attempt + 1, exc)
            if should_stop and should_stop():
                raise PackError("Arrêt demandé") from exc
            time.sleep(2 * (attempt + 1))
    raise PackError(f"Téléchargement impossible : {url}")


def _safe_target(root: Path, name: str) -> Path:
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()):
        raise PackError(f"Chemin refusé dans l'archive : {name}")
    return target


def extract(archive: Path, dest: Path, kind: str) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = _safe_target(dest, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
    elif kind in ("tar.xz", "tar.gz", "tar"):
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                _safe_target(dest, m.name)
            t.extractall(dest, filter="data")
    else:
        raise PackError(f"Format d'archive inconnu : {kind}")


def install(pack: Pack, root: Path | None = None, progress: Progress | None = None, should_stop: Callable[[], bool] | None = None) -> Path:
    """Installe (ou réinstalle) une banque. Renvoie son dossier."""
    root = root or banks_dir()
    final = root / pack.id
    if pack.archive == "generated":
        from sonotheque.library import synth_pack

        synth_pack.build(
            final,
            progress=(lambda i, n, name: progress(f"{pack.name} : création {i}/{n}", i / n)) if progress else None,
            should_stop=should_stop,
        )
        if should_stop and should_stop():
            raise PackError("Arrêt demandé")
    else:
        need = pack.size_mb * 2.2 * 1e6
        free = shutil.disk_usage(root).free
        if free < need:
            raise PackError(f"Espace disque insuffisant pour {pack.name} ({need / 1e9:.1f} Go nécessaires).")
        tmp_dir = root / ".telechargements"
        archive = tmp_dir / f"{pack.id}-{pack.version}.{pack.archive}"
        if not archive.exists():
            download(pack.url, archive, progress, should_stop, pack.name)
        if progress:
            progress(f"{pack.name} : décompression…", 1.0)
        staging = tmp_dir / f"{pack.id}.extraction"
        shutil.rmtree(staging, ignore_errors=True)
        try:
            extract(archive, staging, pack.archive)
        except (zipfile.BadZipFile, tarfile.TarError) as exc:
            archive.unlink(missing_ok=True)  # archive abîmée : elle sera retéléchargée
            raise PackError(f"Archive illisible pour {pack.name}") from exc
        shutil.rmtree(final, ignore_errors=True)
        staging.replace(final)
        archive.unlink(missing_ok=True)
    (final / "pack.json").write_text(json.dumps(pack.info(), ensure_ascii=False, indent=2), encoding="utf-8")
    return final


def import_pack(conn: sqlite3.Connection, pack: Pack, folder: Path, progress: Progress | None = None, should_stop: Callable[[], bool] | None = None):
    from sonotheque.library.importer import import_folder

    license_text = pack.license + (f" — crédit : {pack.credit}" if pack.credit else "")
    return import_folder(
        conn,
        folder,
        progress=(lambda i, n, name: progress(f"{pack.name} : analyse {i}/{n}", i / n)) if progress else None,
        should_stop=should_stop,
        source=pack.name,
        license=license_text,
        default_type=pack.sound_type,
        family=pack.family,
    )


def installed_packs(root: Path | None = None) -> list[dict]:
    """Les `pack.json` des banques présentes sur le disque."""
    root = root or banks_dir()
    out = []
    for f in sorted(root.glob("*/pack.json")):
        try:
            out.append({**json.loads(f.read_text(encoding="utf-8")), "path": str(f.parent)})
        except (OSError, ValueError):
            continue
    return out


def sync(
    db_path: Path,
    packs: list[Pack] | None = None,
    root: Path | None = None,
    progress: Progress | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_pack_done: Callable[[Pack, object], None] | None = None,
) -> list[tuple[Pack, str]]:
    """Installe et importe toutes les banques en attente. Renvoie les erreurs (banque, message)."""
    from sonotheque.library import db

    state = State(root)
    packs = load_catalogue() if packs is None else packs
    errors: list[tuple[Pack, str]] = []
    conn = db.connect(db_path)  # connexion propre à ce fil
    try:
        for pack in pending(packs, state):
            if should_stop and should_stop():
                break
            try:
                entry = state.installed(pack.id) or {}
                folder = (root or banks_dir()) / pack.id
                if entry.get("version") != pack.version or not entry.get("files") or not folder.exists():
                    folder = install(pack, root, progress, should_stop)
                    state.mark(pack, files=True, imported=False, installed_at=time.strftime("%Y-%m-%d %H:%M"))
                report = import_pack(conn, pack, folder, progress, should_stop)
                if should_stop and should_stop():
                    break
                state.mark(pack, imported=True, sounds=report.added + report.updated)
                if on_pack_done:
                    on_pack_done(pack, report)
            except PackError as exc:
                if should_stop and should_stop():
                    break
                log.warning("Banque %s : %s", pack.id, exc)
                errors.append((pack, str(exc)))
            except Exception as exc:  # noqa: BLE001 — une banque en échec ne bloque pas les autres
                log.exception("Banque %s en échec", pack.id)
                errors.append((pack, str(exc)))
    finally:
        conn.close()
    return errors


def remove(pack_id: str, conn: sqlite3.Connection, root: Path | None = None) -> None:
    """Supprime une banque du disque et de la bibliothèque, et la désactive."""
    root = root or banks_dir()
    folder = root / pack_id
    with conn:
        conn.execute("DELETE FROM sounds WHERE path LIKE ?", (str(folder.resolve()) + os.sep + "%",))
    shutil.rmtree(folder, ignore_errors=True)
    state = State(root)
    state.data["installed"].pop(pack_id, None)
    state.set_disabled(pack_id, True)
