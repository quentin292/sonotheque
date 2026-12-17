from pathlib import Path

import numpy as np
import soundfile as sf

from sonotheque.analysis.basic import analyse
from sonotheque.library.importer import guess_bpm, guess_categories, guess_type, import_folder
from sonotheque.search.criteria import SearchCriteria
from sonotheque.search.engine import search

SR = 44100


def riser(seconds=4.0):
    t = np.linspace(0, seconds, int(SR * seconds), endpoint=False)
    noise = np.random.default_rng(0).standard_normal(len(t)).astype(np.float32)
    return 0.5 * noise * (t / seconds) ** 2


def impact(seconds=1.5):
    t = np.linspace(0, seconds, int(SR * seconds), endpoint=False)
    return (0.9 * np.sin(2 * np.pi * 50 * t) * np.exp(-t * 6)).astype(np.float32)


def pad(seconds=6.0):
    t = np.linspace(0, seconds, int(SR * seconds), endpoint=False)
    return (0.2 * np.sin(2 * np.pi * 440 * t) + 0.1 * np.sin(2 * np.pi * 660 * t)).astype(np.float32)


def test_deductions_depuis_le_nom():
    assert guess_type(Path("Packs/Hard Techno FX/Risers/Dark_Rise_01.wav")) == "Riser"
    assert guess_categories(Path("Packs/Basses/Reese 128bpm.wav")) == ["Reese Bass", "Bass"]
    assert guess_categories(Path("FX/Reverse Crash 02.wav")) == ["Reverse", "FX"]  # le plus précis d'abord
    assert guess_categories(Path("Loops/Techno Drum Loop 130bpm.wav")) == []
    assert guess_categories(Path("Kits/Kicks/BD_01.wav")) == ["Kick", "Drums & Percussions"]  # d'après le dossier
    assert guess_type(Path("808 Long Dist.wav")) == "808"
    assert guess_type(Path("Packs/Harp/notes.wav")) == "Orchestral Instruments"  # « harp » n'est pas « arp »
    assert guess_bpm(Path("Loop_Acid_132BPM_Fmin.wav")) == 132.0


def test_analyse_enveloppes():
    assert analyse(riser(), SR).evolution == "montée"
    imp = analyse(impact(), SR)
    assert imp.evolution == "impact" and imp.articulation == "percussif"
    assert imp.freq_band in ("sub", "grave")
    assert analyse(np.zeros(SR, dtype=np.float32), SR).evolution is None  # silence : rien d'inventé


def test_import_dossier_et_recherche(conn, tmp_path):
    root = tmp_path / "Mes Sons Techno"
    (root / "FX").mkdir(parents=True)
    (root / "Pads").mkdir()
    sf.write(root / "FX" / "Dark Riser.wav", riser(), SR)
    sf.write(root / "FX" / "Big Impact.wav", impact(), SR)
    sf.write(root / "Pads" / "Soft Pad.flac", pad(), SR)
    (root / "FX" / "corrompu.wav").write_bytes(b"pas du son")

    seen = []
    report = import_folder(conn, root, progress=lambda i, n, name: seen.append((i, n)))
    assert (report.added, report.failed) == (3, 1)
    assert seen[-1] == (4, 4)
    again = import_folder(conn, root)
    assert (again.added, again.updated) == (0, 3)  # pas de doublon

    rows = {r["name"]: r for r in conn.execute("SELECT * FROM sounds")}
    assert rows["Dark Riser"]["sound_type"] == "Riser" and rows["Dark Riser"]["evolution"] == "montée"
    assert rows["Soft Pad"]["audio_format"] == "flac"
    assert rows["Big Impact"]["license"] == "Droits non vérifiés"

    c = SearchCriteria(types={"Riser"})
    assert [r.sound_id for r in search(conn, c)][0] == rows["Dark Riser"]["id"]
