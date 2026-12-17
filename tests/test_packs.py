import json
import zipfile
from itertools import islice

import numpy as np
import pytest
import soundfile as sf

from sonotheque.library import packs, synth_pack

FORBIDDEN = ("NC", "ND", "non commercial", "Commercial")


def test_catalogue_livre_valide():
    catalogue = packs.bundled_catalogue()
    ids = [p.id for p in catalogue]
    assert len(ids) == len(set(ids)) >= 20
    for p in catalogue:
        assert p.name and p.license and p.license_status and p.source_url
        assert not any(word in p.license for word in FORBIDDEN), p.id
        if p.archive not in ("generated", "freesound"):
            assert all(u.startswith("https://") for u in (p.urls or [p.url])), p.id
        if "BY" in p.license or "GPL" in p.license or "Sampling" in p.license:
            assert p.credit, f"{p.id} : crédit obligatoire manquant"


def test_pack_genere_en_premier_puis_les_plus_legers(tmp_path):
    catalogue = packs.bundled_catalogue()
    todo = packs.pending(catalogue, packs.State(tmp_path))
    assert todo[0].archive == "generated"
    sizes = [p.size_mb for p in todo[1:]]
    assert sizes == sorted(sizes)


def test_banques_desactivees_ignorees(tmp_path):
    state = packs.State(tmp_path)
    state.set_disabled("vcsl", True)
    assert "vcsl" not in [p.id for p in packs.pending(packs.bundled_catalogue(), packs.State(tmp_path))]


def _wav(path, seconds=0.3):
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(44100 * seconds)) / 44100
    sf.write(str(path), 0.5 * np.sin(2 * np.pi * 220 * t), 44100)


def _zip_pack(tmp_path, name="demo"):
    src = tmp_path / "src"
    _wav(src / "Demo-main" / "Basses" / "Deep Bass C1.wav")
    _wav(src / "Demo-main" / "Kit" / "Kick 01.wav")
    archive = tmp_path / f"{name}.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for f in src.rglob("*.wav"):
            z.write(f, f.relative_to(src))
    return packs.Pack(
        id=name, name="Demo", description="", author="Auteur", url=archive.as_uri(), archive="zip", size_mb=1,
        source="Test", source_url="https://example.org", license="CC BY 4.0", license_status="crédit obligatoire",
        credit="Demo par Auteur (CC BY 4.0)", sound_type="Percussions", family="instrument", version="2",
    )


def _manifest(monkeypatch, entries):
    from sonotheque.library import refonte

    m = {"version": 9, "stats": {}, "packs": entries}
    monkeypatch.setattr(refonte, "load_manifest", lambda *a: m)
    return m


def test_installation_puis_tri_automatique(tmp_path, monkeypatch):
    pack = _zip_pack(tmp_path)
    _manifest(monkeypatch, {"demo": {
        "keep": {"Kit/Kick 01.wav": ["Kick", "Kick - Demo", 0.9]},
        "check": {"Basses/Deep Bass C1.wav": ["Deep Bass C1", "Sub Bass / 808"]},
        "instruments": [], "reasons": {},
    }})
    root = tmp_path / "data" / "banques"
    root.mkdir(parents=True)
    db_path = tmp_path / "library.db"
    done = []
    errors = packs.sync(db_path, [pack], root=root, on_pack_done=lambda p, totals: done.append(totals))
    assert errors == [] and done[0]["gardés"] == 1 and done[0]["à vérifier"] == 1
    lib = tmp_path / "data" / "Bibliothèque"
    kick = lib / "Drums & Percussions" / "Kick" / "Kick - Demo.wav"
    assert kick.exists() and (lib / "À vérifier" / "Deep Bass C1.wav").exists()
    assert not (root / "demo").exists()  # le reste de la banque est supprimé
    inventory = (root / "_refonte" / "inventaire.csv").read_text(encoding="utf-8")
    assert "Kick 01.wav" in inventory and "gardé" in inventory  # trace écrite avant la suppression
    from sonotheque.library import db

    c = db.connect(db_path)
    rows = {r["name"]: r for r in c.execute("SELECT id, name, path, source, license FROM sounds")}
    assert set(rows) == {"Kick - Demo", "Deep Bass C1"}
    assert rows["Kick - Demo"]["path"] == str(kick.resolve())
    assert all(r["source"] == "Demo" and "crédit" in r["license"] for r in rows.values())
    cats = {r[0] for r in c.execute("SELECT category FROM sound_categories WHERE sound_id = ?", (rows["Kick - Demo"]["id"],))}
    assert cats == {"Kick", "Drums & Percussions"}
    # Déjà triée : ni retéléchargée, ni retriée
    assert packs.pending([pack], packs.State(root)) == []
    assert packs.verify(root, [pack], c) == []
    # Un son de la bibliothèque disparu : la banque est retéléchargée et retriée, sans doublon
    kick.unlink()
    assert [p.id for p in packs.verify(root, [pack], c)] == ["demo"]
    c.close()
    packs.sync(db_path, [pack], root=root)
    assert kick.exists() and not (kick.parent / "Kick - Demo 02.wav").exists()


def test_banque_hors_liste_attend_le_modele_d_ecoute(tmp_path, monkeypatch):
    pack = _zip_pack(tmp_path)
    _manifest(monkeypatch, {})
    monkeypatch.setattr(packs, "_encoder", lambda: None)
    root = tmp_path / "banques"
    root.mkdir()
    assert packs.sync(tmp_path / "library.db", [pack], root=root) == []
    assert (root / "demo" / "Demo-main" / "Kit" / "Kick 01.wav").exists()  # rien supprimé à l'aveugle


def test_archive_malveillante_refusee(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("../../evil.txt", "x")
    with pytest.raises(packs.PackError):
        packs.extract(archive, tmp_path / "out", "zip")
    assert not (tmp_path / "evil.txt").exists()


def test_erreur_reseau_nempeche_pas_les_autres(tmp_path, monkeypatch):
    monkeypatch.setattr(packs.time, "sleep", lambda s: None)
    bad = _zip_pack(tmp_path, "bad")
    bad.url = (tmp_path / "absent.zip").as_uri()
    good = _zip_pack(tmp_path, "good")
    root = tmp_path / "banques"
    root.mkdir()
    _manifest(monkeypatch, {"good": {"keep": {"Kit/Kick 01.wav": ["Kick", "Kick - Demo", 0.9]}}})
    errors = packs.sync(tmp_path / "library.db", [bad, good], root=root)
    assert [p.id for p, _ in errors] == ["bad"]
    assert packs.State(root).is_current(good)


def test_sons_generes_deterministes_et_reconnus(tmp_path, monkeypatch):
    sample = [s for s in synth_pack.sounds() if s.folder.split("/")[-1] in ("Risers", "Kicks", "Acid Bass")]
    sample = [next(s for s in sample if "Riser" in s.name), next(s for s in sample if "Kick" in s.name), next(s for s in sample if "Acid" in s.name)]
    monkeypatch.setattr(synth_pack, "sounds", lambda: iter(sample))
    assert synth_pack.build(tmp_path / "a") == 3
    assert synth_pack.build(tmp_path / "b") == 3
    for s in sample:
        a, sr = sf.read(str(tmp_path / "a" / s.folder / f"{s.name}.wav"))
        b, _ = sf.read(str(tmp_path / "b" / s.folder / f"{s.name}.wav"))
        assert sr == 44100 and a.shape[1] == 2 and np.array_equal(a, b)
        assert 0.5 < np.abs(a).max() <= 1.0
    from sonotheque.library.importer import guess_bpm, guess_type
    from pathlib import Path

    riser = sample[0]
    assert guess_type(Path(riser.folder) / riser.name) == "Riser"
    assert guess_bpm(Path(riser.name)) is not None


def test_catalogue_complet_des_sons_generes():
    items = list(islice(synth_pack.sounds(), 10_000))
    names = [f"{s.folder}/{s.name}" for s in items]
    assert len(items) > 150 and len(names) == len(set(names))


def test_banque_en_plusieurs_parties_et_banques_optionnelles(tmp_path):
    a = _zip_pack(tmp_path, "a")
    b = _zip_pack(tmp_path, "b")
    big = packs.Pack.from_dict({**a.__dict__, "id": "big", "url": "", "urls": [a.url, b.url], "extra": None,
                                "default_enabled": False, "personal": True})
    root = tmp_path / "banques"
    root.mkdir()
    state = packs.State(root)
    assert packs.pending([big], state) == []  # proposée, pas activée
    state.set_disabled("big", False)
    assert packs.pending([big], packs.State(root)) == [big]
    folder = packs.install(big, root)
    assert len(list(folder.rglob("*.wav"))) == 2  # les deux parties sont réunies (mêmes fichiers)
    assert not (root / ".telechargements" / "big-2.parties").exists()


def test_freesound_seulement_avec_une_cle(tmp_path, monkeypatch):
    fs_pack = next(p for p in packs.bundled_catalogue() if p.archive == "freesound")
    root = tmp_path / "banques"
    root.mkdir()
    assert fs_pack not in packs.pending([fs_pack], packs.State(root))
    packs.State(root).set_freesound_token("abc")
    assert packs.pending([fs_pack], packs.State(root)) == [fs_pack]

    from sonotheque.library import freesound

    calls = []

    def fake_search(token, query, count):
        calls.append(query)
        return [{"id": len(calls), "name": f"{query}.wav", "username": "x", "url": "u", "previews": {"preview-hq-ogg": "http://p"}}]

    monkeypatch.setattr(freesound, "search", fake_search)
    monkeypatch.setattr(freesound, "_get", lambda url, timeout=30: b"OggS")
    monkeypatch.setattr(freesound.time, "sleep", lambda s: None)
    fs_pack.queries = fs_pack.queries[:3]
    n = freesound.fetch(fs_pack, tmp_path / "fs", "abc")
    assert n == 3 and (tmp_path / "fs" / "credits.csv").read_text(encoding="utf-8").count("CC0") == 3
