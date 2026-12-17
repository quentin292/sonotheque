"""Audit de toutes les banques gratuites du catalogue et création de la liste de tri `tri.json`.

Usage : python tools/curate.py <dossier modèle CLAP> <sortie> <dossier de banques>...

Chaque dossier de banques contient un sous-dossier par banque, nommé par son id
(`vcsl/`, `karoryfer-meatbass/`…), tel que le logiciel l'installe. Écrit
`<sortie>/tri.json` (à copier dans src/sonotheque/library/) et les listes
détaillées (`audit.csv`, `rapport.md`).
"""

from __future__ import annotations

import csv
import json
import logging
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sonotheque.analysis.clap import ClapAudio  # noqa: E402
from sonotheque.library import packs, refonte  # noqa: E402
from sonotheque.library.taxonomy import TAXONOMY  # noqa: E402


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    model, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    catalogue = {p.id: p for p in packs.bundled_catalogue()}
    folders = []
    for base in map(Path, sys.argv[3:]):
        for d in sorted(base.iterdir()):
            if d.is_dir() and d.name in catalogue and all(d.name != f.name for _p, f in folders):
                folders.append((catalogue[d.name], d))
    print("Banques auditées :", ", ".join(p.id for p, _ in folders), flush=True)
    enc = ClapAudio(model / "clap_audio.onnx", threads=4)
    manifest, items = refonte.curate(folders, enc, out / "analyses.db", progress=lambda t, f: print(t, flush=True))
    (out / "tri.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    with open(out / "audit.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["banque", "fichier", "type", "taille", "durée", "Hz", "bits", "qualité", "décision", "raison",
                    "sous-catégorie", "confiance", "hypothèses", "nom propre", "doublon de"])
        for it in items:
            w.writerow([it.source, it.rel, it.kind, it.size, round(it.duration, 2), it.sample_rate, it.bits,
                        round(it.quality, 2), it.status, it.reason, it.sub or "", it.confidence,
                        " / ".join(f"{c} {p:.0%}" for c, p in it.candidates[:3]), it.name, it.duplicate_of])
    kept = Counter(i.sub for i in items if i.status == "gardé" and i.kind == "audio")
    st = manifest["stats"]
    lines = ["# Audit du catalogue", "", *(f"- {k} : {v}" for k, v in st.items()), "", "## Gardés par catégorie", ""]
    for fam, subs in TAXONOMY.items():
        lines.append(f"### {fam} ({sum(kept[s] for s in subs)})")
        lines += [f"- {s} : {kept[s]}" for s in subs]
        lines.append("")
    by_pack = Counter(i.source for i in items if i.status == "gardé")
    lines += ["## Gardés par banque", "", *(f"- {p} : {n}" for p, n in by_pack.most_common())]
    (out / "rapport.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(st, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
