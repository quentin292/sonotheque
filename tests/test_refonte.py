from collections import Counter
from pathlib import Path

import numpy as np

from sonotheque.library import refonte
from sonotheque.library.refonte import Item, dedupe, pack_rel, select


def test_chemin_dans_la_banque_sans_dossier_racine_de_l_archive(tmp_path):
    f = tmp_path / "vcsl" / "VCSL-1.2.2-RC" / "Idiophones" / "a.wav"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    (tmp_path / "vcsl" / "pack.json").write_text("{}")
    assert pack_rel(tmp_path / "vcsl", f) == "Idiophones/a.wav"  # même clé que la copie faite dans le cloud


def test_saturation_toleree_seulement_sur_les_sons_de_batterie():
    assert refonte._tolerated(["saturé"], "808")
    assert refonte._tolerated(["saturé"], "Kick")
    assert not refonte._tolerated(["saturé"], "Pad")
    assert not refonte._tolerated(["16000 Hz"], "Kick")
    assert refonte._tolerated(["32000 Hz"], "Pad")  # pénalisé, pas bloquant


def _item(name, sub, quality=0.9, size=1000, emb=None, sha1=""):
    it = Item(Path(name), size, "banque", "audio", name)
    it.status, it.sub, it.quality, it.confidence, it.embedding, it.sha1 = "candidat", sub, quality, 0.8, emb, sha1
    return it


def test_doublons_exacts_et_quasi_identiques():
    e = np.ones(4, np.float32) / 2
    a = _item("a.wav", "Kick", 0.95, emb=e, sha1="1")
    b = _item("b.wav", "Kick", 0.90, sha1="1")  # même contenu que a
    c = _item("c.wav", "Kick", 0.85, emb=e.copy(), sha1="2")  # même écoute que a
    d = _item("d.wav", "Snare", 0.85, emb=e.copy(), sha1="3")  # même écoute mais autre sous-catégorie
    assert dedupe([a, b, c, d]) == 2
    assert (a.status, b.status, c.status, d.status) == ("candidat", "doublon", "doublon", "candidat")


def test_quotas_budget_et_sons_deja_presents(monkeypatch):
    monkeypatch.setitem(refonte.QUOTAS, "Kick", 3)
    kicks = [_item(f"k{i}.wav", "Kick", 0.9 - i / 100) for i in range(5)]
    pads = [_item(f"p{i}.wav", "Pad", 0.9) for i in range(5)]
    used = select(kicks + pads, budget=6000, already=Counter({"Kick": 1}))
    assert [k.status for k in kicks] == ["gardé", "gardé", "hors quota", "hors quota", "hors quota"]
    assert sum(p.status == "gardé" for p in pads) == 4 and used == 6000  # budget atteint


def test_dossier_nomme_selon_la_taxonomie():
    it = Item(Path("x.ogg"), 1, "freesound-cc0", "audio", "Bass/Analog Bass/123 - warm.ogg")
    assert refonte.declared_label(it) == "Analog Bass"
