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


def test_installation_et_import_avec_provenance(tmp_path, conn):
    pack = _zip_pack(tmp_path)
    root = tmp_path / "banques"
    root.mkdir()
    db_path = tmp_path / "library.db"
    done = []
    errors = packs.sync(db_path, [pack], root=root, on_pack_done=lambda p, r: done.append(r.added))
    assert errors == [] and done == [2]
    info = json.loads((root / "demo" / "pack.json").read_text(encoding="utf-8"))
    assert info["license"] == "CC BY 4.0" and info["credit"].startswith("Demo")
    from sonotheque.library import db

    c = db.connect(db_path)
    rows = {r["name"]: r for r in c.execute("SELECT name, sound_type, source, license, family FROM sounds")}
    assert rows["Deep Bass C1"]["sound_type"] == "Basses"  # deviné d'après le nom
    assert rows["Kick 01"]["sound_type"] == "Kicks"  # sous-catégorie de Percussions
    assert all(r["source"] == "Demo" and "crédit" in r["license"] for r in rows.values())
    # Déjà à jour : rien à refaire
    assert packs.pending([pack], packs.State(root)) == []
    # Suppression : retirée du disque, de la base, et désactivée
    packs.remove("demo", c, root)
    assert c.execute("SELECT COUNT(*) FROM sounds").fetchone()[0] == 0
    assert not (root / "demo").exists() and packs.State(root).is_disabled("demo")
    c.close()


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
    assert guess_type(Path(riser.folder) / riser.name) == "Risers"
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
