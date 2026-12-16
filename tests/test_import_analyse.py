from pathlib import Path

import numpy as np
import soundfile as sf

from sonotheque.analysis.basic import analyse
from sonotheque.library.importer import guess_bpm, guess_categories, guess_genres, guess_type, import_folder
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
    assert guess_type(Path("Packs/Hard Techno FX/Risers/Dark_Rise_01.wav")) == "Risers"
    assert guess_type(Path("Packs/Basses/Reese 128bpm.wav")) == "Reese"
    assert guess_categories(Path("FX/Reverse Crash 02.wav")) == ["Cymbales", "Reverses"]
    assert guess_categories(Path("Loops/Techno Drum Loop 130bpm.wav")) == ["Boucles de batterie"]
    assert guess_categories(Path("Kits/Kicks/BD_01.wav")) == ["Kicks"]  # d'après le dossier
    assert guess_type(Path("808 Long Dist.wav")) == "808"
    assert guess_type(Path("Packs/Harp/notes.wav")) is None  # « harp » n'est pas « arp »
    assert guess_genres(Path("Hard Techno Vol 2/kick.wav")) == {"Hard Techno"}
    assert guess_bpm(Path("Loop_Acid_132BPM_Fmin.wav")) == 132.0


def test_analyse_enveloppes():
    assert analyse(riser(), SR).evolution == "montée"
    imp = analyse(impact(), SR)
    assert imp.evolution == "impact" and imp.articulation == "percussif"
    assert imp.freq_band in ("sub", "grave")
    a_pad, a_noise = analyse(pad(), SR), analyse(riser(), SR)
    assert a_noise.traits["Luminosité"][0] > a_pad.traits["Luminosité"][0]
    for value, conf in a_pad.traits.values():
        assert 1 <= value <= 10 and 0 < conf < 1
    assert analyse(np.zeros(SR, dtype=np.float32), SR).traits == {}  # silence : rien d'inventé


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
    assert rows["Dark Riser"]["sound_type"] == "Risers" and rows["Dark Riser"]["evolution"] == "montée"
    assert rows["Soft Pad"]["audio_format"] == "flac"
    assert rows["Big Impact"]["license"] == "Droits non vérifiés"

    c = SearchCriteria(types={"FX"})
    c.technical.evolution = "montée"
    assert [r.sound_id for r in search(conn, c)] == [rows["Dark Riser"]["id"]]
    tech = SearchCriteria(genres={"Techno"})
    assert all(r.score > 0.5 for r in search(conn, tech))
