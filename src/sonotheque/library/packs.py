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

CATALOGUE_FORMAT = 2  # 2 : urls multiples, banques « usage perso » optionnelles, Freesound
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
    archive: str  # zip | tar.xz | generated | freesound
    size_mb: float
    source: str
    source_url: str
    license: str
    license_status: str
    credit: str = ""
    sound_type: str | None = None
    family: str | None = None
    version: str = "1"
    curation: str = "notes"  # notes | drumgizmo | kit | all (voir library.selection)
    urls: list = field(default_factory=list)  # archive en plusieurs parties
    default_enabled: bool = True  # False : banque proposée, installée seulement si on l'active
    personal: bool = False  # licence « usage dans tes projets, pas de redistribution »
    queries: list = field(default_factory=list)  # Freesound : [dossier, recherche]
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


def auto_enabled(root: Path | None = None) -> bool:
    """Le téléchargement automatique est coupé pour les tests, sur demande, et après « Tout supprimer »."""
    if os.environ.get("SONOTHEQUE_NO_BANKS") or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return not State(root).paused


def resume(root: Path | None = None) -> None:
    """Réactive le téléchargement automatique (après « Tout supprimer »)."""
    state = State(root)
    if state.paused:
        state.data["paused"] = False
        state.save()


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
        from sonotheque.library.selection import CURATION_VERSION

        done = self.data.get("triées", {}).get(pack.id)
        if done is not None:
            # Déjà triée : ses sons gardés sont dans la Bibliothèque, l'archive n'est plus nécessaire.
            from sonotheque.library.refonte import load_manifest

            m = load_manifest()
            return done == "local" or pack.id not in m.get("packs", {}) or done == m.get("version")
        entry = self.installed(pack.id)
        return bool(
            entry
            and entry.get("version") == pack.version
            and entry.get("imported")
            and entry.get("curation") == CURATION_VERSION
        )

    def is_disabled(self, pack: Pack | str) -> bool:
        pid = pack if isinstance(pack, str) else pack.id
        if pid in self.data["disabled"]:
            return True
        default_on = True if isinstance(pack, str) else pack.default_enabled
        if not isinstance(pack, str) and pack.archive == "freesound" and self.freesound_token:
            default_on = True  # une clé Freesound saisie = on veut cette banque
        return not default_on and pid not in self.data.setdefault("enabled", [])

    def set_disabled(self, pack_id: str, disabled: bool) -> None:
        d, e = set(self.data["disabled"]), set(self.data.setdefault("enabled", []))
        if disabled:
            d.add(pack_id)
            e.discard(pack_id)
        else:
            d.discard(pack_id)
            e.add(pack_id)
        self.data["disabled"], self.data["enabled"] = sorted(d), sorted(e)
        self.save()

    @property
    def paused(self) -> bool:
        return bool(self.data.get("paused"))

    @property
    def freesound_token(self) -> str:
        return self.data.get("freesound_token", "")

    def set_freesound_token(self, token: str) -> None:
        self.data["freesound_token"] = token.strip()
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
    todo = [
        p for p in packs
        if not state.is_disabled(p) and not state.is_current(p) and (p.archive != "freesound" or state.freesound_token)
    ]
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
    if pack.archive == "freesound":
        from sonotheque.library import freesound

        freesound.fetch(pack, final, State(root).freesound_token, progress, should_stop)
    elif pack.archive == "generated":
        from sonotheque.library import synth_pack

        old = final / "pack.json"
        try:
            if json.loads(old.read_text(encoding="utf-8")).get("version") != pack.version:
                shutil.rmtree(final, ignore_errors=True)  # nouvelle version du pack : on repart de zéro
        except (OSError, ValueError):
            pass
        synth_pack.build(
            final,
            progress=(lambda i, n, name: progress(f"{pack.name} : création {i}/{n}", i / n)) if progress else None,
            should_stop=should_stop,
        )
        if should_stop and should_stop():
            raise PackError("Arrêt demandé")
    else:
        urls = pack.urls or [pack.url]
        part_mb = pack.size_mb / len(urls)
        tmp_dir = root / ".telechargements"
        staging = tmp_dir / f"{pack.id}.extraction"
        done_file = tmp_dir / f"{pack.id}-{pack.version}.parties"
        done = set(done_file.read_text(encoding="utf-8").split()) if done_file.exists() else set()
        if not done:
            shutil.rmtree(staging, ignore_errors=True)
        for i, url in enumerate(urls, start=1):
            if str(i) in done:
                continue
            need = part_mb * 2.2 * 1e6
            if shutil.disk_usage(root).free < need:
                raise PackError(f"Espace disque insuffisant pour {pack.name} ({need / 1e9:.1f} Go nécessaires).")
            label = pack.name if len(urls) == 1 else f"{pack.name} ({i}/{len(urls)})"
            archive = tmp_dir / f"{pack.id}-{pack.version}-{i}.{pack.archive}"
            if not archive.exists():
                download(url, archive, progress, should_stop, label)
            if progress:
                progress(f"{label} : décompression…", 1.0)
            try:
                extract(archive, staging, pack.archive)
            except (zipfile.BadZipFile, tarfile.TarError) as exc:
                archive.unlink(missing_ok=True)  # archive abîmée : elle sera retéléchargée
                raise PackError(f"Archive illisible pour {label}") from exc
            archive.unlink(missing_ok=True)
            done.add(str(i))
            done_file.write_text(" ".join(sorted(done)), encoding="utf-8")
        shutil.rmtree(final, ignore_errors=True)
        staging.replace(final)
        done_file.unlink(missing_ok=True)
    (final / "pack.json").write_text(json.dumps(pack.info(), ensure_ascii=False, indent=2), encoding="utf-8")
    return final


def prune(conn: sqlite3.Connection, folder: Path, keep: list[Path]) -> int:
    """Retire de la bibliothèque les sons de la banque qui ne font plus partie de la sélection.

    Les fichiers restent sur le disque (ils servent à jouer les instruments SF2/SFZ).
    """
    prefix = str(folder.resolve()) + os.sep
    kept = {str(p.resolve()) for p in keep}
    rows = conn.execute("SELECT id, path FROM sounds WHERE substr(path, 1, ?) = ?", (len(prefix), prefix)).fetchall()
    gone = [r[0] for r in rows if r[1] not in kept]
    with conn:
        conn.executemany("DELETE FROM sounds WHERE id = ?", [(i,) for i in gone])
    return len(gone)


def import_pack(conn: sqlite3.Connection, pack: Pack, folder: Path, progress: Progress | None = None, should_stop: Callable[[], bool] | None = None):
    from sonotheque.library.importer import import_folder
    from sonotheque.library.selection import select

    if progress:
        progress(f"{pack.name} : sélection des sons…", 0.0)
    files = select(folder, pack.curation)
    prune(conn, folder, files)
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
        files=files,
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
    from sonotheque.library import db, refonte

    root = root or banks_dir()
    state = State(root)
    full = packs is None  # catalogue complet : on peut retirer les banques qui n'y sont plus
    packs = load_catalogue() if packs is None else packs
    errors: list[tuple[Pack, str]] = []
    conn = db.connect(db_path)  # connexion propre à ce fil
    try:
        if full and retire(conn, packs, root):
            state = State(root)
        for pack in pending(packs, state):
            if should_stop and should_stop():
                break
            try:
                entry = state.installed(pack.id) or {}
                folder = root / pack.id
                if entry.get("version") != pack.version or not entry.get("files") or not folder.exists():
                    install(pack, root, progress, should_stop)
                    state.mark(pack, files=True, imported=False, installed_at=time.strftime("%Y-%m-%d %H:%M"))
            except PackError as exc:
                if should_stop and should_stop():
                    break
                log.warning("Banque %s : %s", pack.id, exc)
                errors.append((pack, str(exc)))
            except Exception as exc:  # noqa: BLE001 — une banque en échec ne bloque pas les autres
                log.exception("Banque %s en échec", pack.id)
                errors.append((pack, str(exc)))
        if not (should_stop and should_stop()):
            # Refonte NEXORA : chaque banque téléchargée passe au tri (sons gardés -> Bibliothèque, reste supprimé).
            try:
                totals = refonte.apply(conn, root, _encoder(), progress, should_stop, catalogue=packs)
            except Exception as exc:  # noqa: BLE001
                log.exception("Tri des banques en échec")
                errors.append((Pack("tri", "Tri des banques", "", "", "", "generated", 0, "", "", "", ""), str(exc)))
                totals = {}
            if on_pack_done and totals:
                on_pack_done(None, totals)
    finally:
        conn.close()
    return errors


def _encoder():
    """Modèle d'écoute CLAP s'il est installé (nécessaire pour trier les banques absentes de la liste de tri)."""
    try:
        from sonotheque.analysis import clap

        return clap.ClapAudio() if clap.model_ready() else None
    except Exception:  # noqa: BLE001
        return None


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


def retire(conn: sqlite3.Connection, catalogue: list[Pack], root: Path | None = None) -> list[str]:
    """Supprime les banques installées qui ne sont plus au catalogue (retirées pour leur qualité)."""
    if not catalogue:
        return []
    known = {p.id for p in catalogue}
    state = State(root)
    gone = [pid for pid in list(state.data["installed"]) if pid not in known]
    for pid in gone:
        log.info("Banque %s retirée du catalogue : suppression", pid)
        remove(pid, conn, root)
    if gone:
        state = State(root)
        state.data["disabled"] = [d for d in state.data["disabled"] if d not in gone]
        state.save()
    return gone


def remove_all(conn: sqlite3.Connection, root: Path | None = None) -> int:
    """« Tout supprimer » : efface toutes les banques installées (fichiers et sons de la bibliothèque).

    Le téléchargement automatique est mis en pause jusqu'à `verify()`, `resume()`
    ou « Installer maintenant ». Les dossiers personnels importés ne sont pas touchés.
    """
    root = root or banks_dir()
    prefix = str(root.resolve()) + os.sep
    with conn:
        removed = conn.execute("DELETE FROM sounds WHERE substr(path, 1, ?) = ?", (len(prefix), prefix)).rowcount
    for child in root.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
    (root / "empreintes.npz").unlink(missing_ok=True)
    from sonotheque.library.refonte import library_dir

    lib = library_dir(root)
    lib_prefix = str(lib.resolve()) + os.sep
    with conn:
        removed += conn.execute("DELETE FROM sounds WHERE substr(path, 1, ?) = ?", (len(lib_prefix), lib_prefix)).rowcount
    shutil.rmtree(lib, ignore_errors=True)
    state = State(root)
    state.data["installed"] = {}
    state.data["triées"] = {}
    state.data.pop("balance", None)
    state.data["paused"] = True
    state.save()
    return removed


def verify(root: Path | None = None, catalogue: list[Pack] | None = None, conn: sqlite3.Connection | None = None) -> list[Pack]:
    """Vérifie que chaque banque installée est complète ; marque à réinstaller celles qui ne le sont pas.

    Une banque est incomplète si son dossier ou son `pack.json` manque, ou si des
    fichiers indexés dans la bibliothèque ont disparu (avec `conn`). Lance ensuite
    `BanksController.start()` (ou `sync`) pour réinstaller et compléter. Retire aussi la
    pause de « Tout supprimer » : les banques de base seront réinstallées.
    """
    root = root or banks_dir()
    catalogue = bundled_catalogue() if catalogue is None else catalogue
    state = State(root)
    state.data["paused"] = False
    broken: list[Pack] = []
    triees = state.data.setdefault("triées", {})
    for pack in catalogue:
        entry = state.installed(pack.id)
        if not entry:
            continue
        folder = root / pack.id
        if pack.id in triees and not folder.exists():
            # Banque déjà triée : on vérifie ses sons dans la Bibliothèque.
            ok = conn is None or all(
                os.path.exists(r[0]) for r in conn.execute("SELECT path FROM sounds WHERE source = ?", (pack.name,))
            )
            if not ok:
                broken.append(pack)
                triees.pop(pack.id, None)
                state.data["installed"].pop(pack.id, None)
            continue
        ok = folder.is_dir() and (folder / "pack.json").exists()
        if ok and conn is not None:
            prefix = str(folder.resolve()) + os.sep
            paths = [r[0] for r in conn.execute("SELECT path FROM sounds WHERE substr(path, 1, ?) = ?", (len(prefix), prefix))]
            ok = all(os.path.exists(p) for p in paths)
        if not ok:
            broken.append(pack)
            state.data["installed"].pop(pack.id, None)
    state.save()
    return broken
