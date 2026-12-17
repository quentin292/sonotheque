"""Sons Freesound (freesound.org) téléchargés avec la clé API personnelle de l'utilisateur.

Freesound exige une clé gratuite, liée à un compte : https://freesound.org/apiv2/apply.
Avec une clé simple, l'API donne accès aux pré-écoutes de haute qualité
(OGG ~192 kb/s) ; les fichiers originaux demandent une connexion OAuth2.
Seuls les sons sous licence CC0 (domaine public) sont pris, en écartant
les boucles. Limites de l'API : 60 requêtes par minute, 2 000 par jour.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from sonotheque import __version__

log = logging.getLogger(__name__)

API = "https://freesound.org/apiv2"
APPLY_URL = "https://freesound.org/apiv2/apply"
FILTER = 'license:"Creative Commons 0" duration:[0.05 TO 10]'  # pas de sons de plus de 10 s


def _get(url: str, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"Sonotheque/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def search(token: str, query: str, count: int) -> list[dict]:
    params = {
        "query": f"{query} -loop -loops",
        "filter": FILTER,
        "fields": "id,name,username,license,duration,previews,url",
        "sort": "rating_desc",
        "page_size": str(count),
        "token": token,
    }
    data = json.loads(_get(f"{API}/search/text/?{urllib.parse.urlencode(params)}"))
    return [r for r in data.get("results", []) if "loop" not in r.get("name", "").lower()]


def check_token(token: str) -> bool:
    try:
        search(token, "kick", 1)
        return True
    except Exception:  # noqa: BLE001
        return False


def _safe(name: str) -> str:
    name = re.sub(r"\.(wav|aiff?|flac|mp3|ogg)$", "", name, flags=re.I)
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip()[:80] or "son"


def fetch(pack, dest: Path, token: str, progress: Callable[[str, float], None] | None = None, should_stop: Callable[[], bool] | None = None, per_query: int = 30) -> int:
    """Télécharge les pré-écoutes CC0 de chaque recherche du pack dans `dest/<dossier>/`."""
    from sonotheque.library.packs import PackError

    if not token:
        raise PackError("Clé Freesound manquante (Fichier › Banques de sons… › Clé Freesound).")
    dest.mkdir(parents=True, exist_ok=True)
    credits_path = dest / "credits.csv"
    seen: set[int] = set()
    rows = []
    total = 0
    for qi, (folder, query) in enumerate(pack.queries, start=1):
        if should_stop and should_stop():
            raise PackError("Arrêt demandé")
        if progress:
            progress(f"{pack.name} : « {query} » ({qi}/{len(pack.queries)})", (qi - 1) / len(pack.queries))
        try:
            results = search(token, query, per_query)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise PackError("Clé Freesound refusée : vérifie-la dans Fichier › Banques de sons…") from exc
            if exc.code == 429:
                raise PackError("Limite quotidienne de Freesound atteinte : la suite se fera demain.") from exc
            log.warning("Freesound « %s » : %s", query, exc)
            continue
        except Exception as exc:  # noqa: BLE001 — réseau : on passe à la recherche suivante
            log.warning("Freesound « %s » : %s", query, exc)
            continue
        for r in results:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            url = (r.get("previews") or {}).get("preview-hq-ogg")
            if not url:
                continue
            out = dest / folder / f"{_safe(r['name'])} ({r['id']}).ogg"
            if not out.exists():
                try:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    tmp = out.with_suffix(".part")
                    tmp.write_bytes(_get(url, timeout=60))
                    tmp.replace(out)
                    total += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("Freesound %s : %s", r["id"], exc)
                    continue
            rows.append((out.relative_to(dest).as_posix(), r["name"], r["username"], r.get("url", ""), "CC0 1.0"))
        time.sleep(1.1)  # moins de 60 requêtes par minute
    with open(credits_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fichier", "nom", "auteur", "page", "licence"])
        w.writerows(rows)
    return total
