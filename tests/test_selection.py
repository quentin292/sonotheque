from pathlib import Path

import numpy as np
import soundfile as sf

from sonotheque.library import packs
from sonotheque.library.selection import note_number, plan_drumgizmo, select


def touch(root: Path, *names: str) -> None:
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()


def rel(paths, root):
    return sorted(str(p.relative_to(root)).replace("\\", "/") for p in paths)


def test_un_son_par_instrument_et_articulation(tmp_path):
    notes = ["C2", "G2", "C3", "G3", "C4", "G4", "C5"]
    names = [f"Strings/Violin/sus/Vln_sus_{n}_v{v}_rr{r}.wav" for n in notes for v in (1, 2, 3, 4) for r in (1, 2)]
    names += [f"Strings/Violin/pizz/Vln_pizz_{n}_v{v}.wav" for n in notes for v in (1, 2, 3)]
    names += [f"Strings/Violin/Releases/Vln_rel_{n}.wav" for n in notes]
    touch(tmp_path, *names)
    kept = rel(select(tmp_path), tmp_path)
    assert len(kept) == 2  # sustain + pizzicato, pas les relâchements
    sus = next(k for k in kept if "/sus/" in k)
    assert "_C4_" in sus or "_G3_" in sus  # note centrale
    assert "_v3_" in sus and "rr1" in sus  # nuance moyenne-forte, première prise


def test_variantes_numerotees_regroupees_et_boucles_ecartees(tmp_path):
    touch(
        tmp_path,
        "Misc/zap1.wav", "Misc/zap2.wav", "Misc/zap13.wav", "Misc/siren1.wav",
        "Misc/chain_loop.wav", "Bongos/bongo roll 02 looped.wav", "Didgeridoo/Didge_Phrase1_Main.wav",
        "Cymbal/susCymb1_roll_f1_nloop.wav", "Kit/HHClosed.flac", "Kit/HHClosed#1.flac",
        "work/01 - clip fix/hard_38.wav", "Samples/pedalD1.flac",
    )
    kept = rel(select(tmp_path), tmp_path)
    assert kept == ["Cymbal/susCymb1_roll_f1_nloop.wav", "Kit/HHClosed.flac", "Misc/siren1.wav", "Misc/zap1.wav"]


def test_reconnaissance_des_notes():
    assert note_number("Vln_sus_C4_v3") == 60
    assert note_number("A#3v12") == 58
    assert note_number("HHClosed#1") is None


def _wav(path: Path, amp: float, freq: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(4410) / 44100
    sf.write(str(path), amp * np.sin(2 * np.pi * freq * t), 44100)


def test_kit_multi_micros_melange_en_un_son(tmp_path):
    kit = tmp_path / "MyKit" / "Samples" / "Snare"
    for i in (1, 2, 3):
        for mic in ("Snare_top", "OHL", "OHR", "KdrumL", "Trigger"):
            _wav(kit / f"{i}-Snare-{mic}.flac", 0.1 * i, 200)
    mixes = plan_drumgizmo(tmp_path)
    assert len(mixes) == 1 and mixes[0].name == "MyKit - Snare"
    mics = {p.stem.split("-")[-1]: (g, pan) for p, g, pan in mixes[0].parts}
    assert "Trigger" not in mics and mics["Snare_top"][0] == 1.0
    assert mics["OHL"][1] < 0 < mics["OHR"][1] and mics["KdrumL"][0] < 0.5
    out = select(tmp_path, "drumgizmo")
    assert len(out) == 1
    x, _ = sf.read(str(out[0]))
    assert x.shape[1] == 2 and np.abs(x).max() > 0.5


def test_reimport_retire_les_sons_non_selectionnes(tmp_path, conn):
    from sonotheque.library.importer import import_folder

    folder = tmp_path / "banques" / "demo"
    for v in (1, 2, 3):
        _wav(folder / f"Piano/Piano_C4_v{v}.wav", 0.3, 262)
    import_folder(conn, folder, analyse=False)  # ancienne version : tout était indexé
    assert conn.execute("SELECT COUNT(*) FROM sounds").fetchone()[0] == 3
    pack = packs.Pack(id="demo", name="Demo", description="", author="", url="", archive="zip", size_mb=1,
                      source="", source_url="", license="CC0", license_status="libre")
    packs.import_pack(conn, pack, folder)
    names = [r[0] for r in conn.execute("SELECT name FROM sounds")]
    assert names == ["Piano C4 v3"]
    assert (folder / "Piano/Piano_C4_v1.wav").exists()  # le fichier reste pour jouer l'instrument
