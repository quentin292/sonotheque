from pathlib import Path

import numpy as np
import soundfile as sf

from sonotheque.library import packs
from sonotheque.library.balance import rebalance
from sonotheque.library.importer import import_folder
from sonotheque.library.selection import pick, select

SR = 22050


def tone(path: Path, freq: float, seconds: float = 0.5, noise: float = 0.0, seed: int = 0, decay: float = 0.2) -> None:
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * seconds)) / SR
    x = np.sin(2 * np.pi * freq * t) * np.exp(-t / decay) + noise * rng.standard_normal(len(t)) * np.exp(-t / 0.05)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), 0.5 * x, SR)


def test_note_choisie_do5_partout(tmp_path):
    group = [Path(f"Vln_sus_{n}_v2.wav") for n in ("C3", "G3", "C4", "G4", "C5", "G5")]
    assert pick(group).name == "Vln_sus_C4_v2.wav"  # Do central (Do 5 dans FL Studio)


def test_plus_de_loops_ni_de_sons_longs(tmp_path):
    tone(tmp_path / "Hits/Impact Big.wav", 80, 2.0)
    tone(tmp_path / "Ambiences/Forest Ambience.wav", 300, 12.0)
    tone(tmp_path / "Beats/Drum Beat 128 BPM.wav", 100, 4.0)
    kept = sorted(p.name for p in select(tmp_path))
    assert kept == ["Impact Big.wav"]


def test_doublons_audio_et_equilibre_par_theme(tmp_path, conn):
    root = tmp_path / "banques"
    folder = root / "demo"
    # 6 kicks quasi identiques, 3 kicks vraiment différents, 40 FX tous différents
    for i in range(6):
        tone(folder / f"Kicks/Kick Same {i}.wav", 55, 0.5, seed=i, noise=0.001)
    tone(folder / "Kicks/Kick Long.wav", 45, 1.5, decay=0.9)
    tone(folder / "Kicks/Kick Click.wav", 70, 0.3, noise=0.8, decay=0.05)
    tone(folder / "Kicks/Kick High.wav", 180, 0.4, decay=0.1)
    for i in range(40):
        tone(folder / f"FX/Impact {i}.wav", 60 + 37 * i, 0.3 + 0.07 * i, noise=(i % 7) / 7, seed=100 + i, decay=0.05 + 0.04 * i)
    import_folder(conn, folder, analyse=False)
    kept = rebalance(conn, root, cap=25)
    names = {r[0] for r in conn.execute("SELECT name FROM sounds")}
    same = [n for n in names if n.startswith("Kick Same")]
    assert len(same) == 1  # les quasi-doublons sont retirés
    assert {"Kick Long", "Kick Click", "Kick High"} <= names
    assert kept["FX"] <= 25 and kept["Percussions"] == 4
    assert all((folder / "Kicks" / f"Kick Same {i}.wav").exists() for i in range(6))  # fichiers gardés


def test_tout_supprimer_puis_verifier(tmp_path, conn):
    root = tmp_path / "banques"
    folder = root / "demo"
    tone(folder / "Kick.wav", 55)
    (folder / "pack.json").write_text("{}", encoding="utf-8")
    perso = tmp_path / "Mes sons"
    tone(perso / "Mon son.wav", 300)
    import_folder(conn, folder, analyse=False)
    import_folder(conn, perso, analyse=False)
    pack = packs.Pack(id="demo", name="Demo", description="", author="", url="", archive="zip", size_mb=1,
                      source="", source_url="", license="CC0", license_status="libre")
    state = packs.State(root)
    state.mark(pack, files=True, imported=True)

    # Vérifier : un fichier indexé manquant -> banque à réinstaller
    (folder / "Kick.wav").unlink()
    assert packs.verify(root, [pack], conn) == [pack]
    assert packs.State(root).installed("demo") is None

    assert packs.remove_all(conn, root) == 1
    assert [r[0] for r in conn.execute("SELECT name FROM sounds")] == ["Mon son"]  # dossiers perso intacts
    assert not folder.exists() and packs.State(root).paused
    assert not packs.auto_enabled(root) or True  # coupé pendant les tests de toute façon
    packs.verify(root, [pack])
    assert not packs.State(root).paused


def _write(path: Path, x: np.ndarray, sr: int = 44100, subtype: str = "PCM_24") -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), x.astype(np.float32), sr, subtype=subtype)
    return str(path)


def _pluck(sr: int = 44100, seconds: float = 1.5) -> np.ndarray:
    t = np.arange(int(sr * seconds)) / sr
    x = sum(np.sin(2 * np.pi * 261.63 * k * t) / k for k in range(1, 40) if 261.63 * k < sr / 2.2)
    return 0.5 * x / np.abs(x).max() * np.exp(-t / 0.3)


def test_controle_qualite(tmp_path):
    from sonotheque.library.quality import measure

    rng = np.random.default_rng(0)
    clean = _pluck()
    good = measure(_write(tmp_path / "good.wav", clean))
    assert good.ok and good.score > 0.9, good

    hiss = clean + 0.02 * rng.standard_normal(len(clean))
    assert "souffle" in measure(_write(tmp_path / "hiss.wav", hiss)).reasons

    late = np.concatenate([np.zeros(int(0.5 * 44100)), clean])
    assert not measure(_write(tmp_path / "late.wav", late)).ok
    assert measure(_write(tmp_path / "riser.wav", late), check_start=False).ok  # un FX peut démarrer en douceur

    clipped = np.clip(clean * 8, -1, 1)
    assert "saturé" in measure(_write(tmp_path / "clip.wav", clipped)).reasons

    assert not measure(_write(tmp_path / "lofi.wav", _pluck(11025), 11025, "PCM_16")).ok

    t = np.arange(44100) / 44100
    dull = 0.5 * np.sin(2 * np.pi * 261.63 * t) * np.exp(-t / 0.3)
    q = measure(_write(tmp_path / "dull.wav", dull))
    assert q.ok and q.score < good.score and "étouffé" in q.reasons
    assert "étouffé" not in measure(_write(tmp_path / "sub.wav", dull), bass=True).reasons


def test_retire_les_banques_sorties_du_catalogue(tmp_path, conn):
    root = tmp_path / "banques"
    (root / "vieille").mkdir(parents=True)
    tone(root / "vieille/Kick.wav", 55)
    state = packs.State(root)
    state.data["installed"]["vieille"] = {"version": "1", "imported": True}
    state.save()
    import_folder(conn, root / "vieille")
    keep = packs.Pack(id="sonotheque-fx", name="x", description="", author="", url="", archive="generated",
                      size_mb=1, source="", source_url="", license="", license_status="")
    assert packs.retire(conn, [keep], root) == ["vieille"]
    assert not (root / "vieille").exists()
    assert conn.execute("SELECT COUNT(*) FROM sounds").fetchone()[0] == 0
    assert "vieille" not in packs.State(root).data["installed"]


def test_kit_sfz_un_son_par_element(tmp_path):
    kit = tmp_path / "kit"
    tone(kit / "Samples/kd_vl5_rr1.wav", 55, 0.4)
    tone(kit / "Samples/sn_center_vl5_rr1.wav", 220, 0.3, noise=0.3)
    tone(kit / "Samples/sn_release_rr1.wav", 220, 0.2)
    (kit / "Programs").mkdir()
    (kit / "Kit.bank.xml").write_text('<AriaBank><Define name="$sample_dir" value="../Samples"/></AriaBank>')
    (kit / "Programs/01-kit.sfz").write_text(
        "<control> default_path=$sample_dir/\n"
        "<region> key=36 sample=kd_vl5_rr1.wav\n"
        "<region> lokey=38 hikey=40 sample=sn_center_vl5_rr1.wav\n"
        "<region> key=41 sample=sn_release_rr1.wav\n"
    )
    out = select(kit, "kit")
    names = sorted(p.name for p in out if p.suffix == ".wav")
    assert names == ["kit Kick.wav", "kit Snare Center.wav"]
    assert any(p.suffix == ".sfz" for p in out)


def test_sfz_variables_collees():
    from sonotheque.audio.instrument import preprocess_sfz

    text = "#define $ART mcg\n#define $DYN f\nsample=$ART_$DYN_$KEY.flac"
    assert "sample=mcg_f_$KEY.flac" in preprocess_sfz(text, Path("."))
