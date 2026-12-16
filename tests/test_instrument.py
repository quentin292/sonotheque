"""Instruments SF2 / SFZ : lecture, zones, jeu au clavier, écoute, export."""

import struct

import numpy as np
import pytest
import soundfile as sf

from sonotheque.audio import instrument as ins
from sonotheque.audio.engine import SamplerEngine

SR = 44100


def sine(freq, seconds=1.0, sr=SR):
    t = np.arange(int(sr * seconds)) / sr
    return 0.5 * np.sin(2 * np.pi * freq * t)


def dominant_freq(x, sr=SR):
    x = x.mean(axis=1) if x.ndim == 2 else x
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / sr)[spec.argmax()]


def _chunk(cid: bytes, data: bytes) -> bytes:
    pad = b"\0" if len(data) & 1 else b""
    return cid + struct.pack("<I", len(data)) + data + pad


def _list(kind: bytes, *chunks: bytes) -> bytes:
    return _chunk(b"LIST", kind + b"".join(chunks))


def make_sf2(path, samples):
    """SoundFont minimale : un préréglage par entrée de `samples` = (nom, signal, note d'origine, plage de notes)."""
    smpl = b""
    shdr = b""
    inst = b""
    ibag = b""
    igen = b""
    phdr = b""
    pbag = b""
    pgen = b""
    offset = 0
    for i, (name, signal, root, (lo, hi)) in enumerate(samples):
        data = (np.asarray(signal) * 32767).astype("<i2").tobytes()
        n = len(signal)
        smpl += data + b"\0" * 92  # 46 échantillons de silence après chaque son (exigé par la norme)
        shdr += struct.pack("<20sIIIIIBbHH", name.encode(), offset, offset + n, offset + 1000, offset + n - 1000, SR, root, 0, 0, 1)
        offset += n + 46
        # instrument i : une zone (plage de notes, boucle, échantillon i)
        inst += struct.pack("<20sH", name.encode(), i)
        ibag += struct.pack("<HH", 3 * i, 0)
        igen += struct.pack("<HH", 43, lo | (hi << 8)) + struct.pack("<HH", 54, 1) + struct.pack("<HH", 53, i)
        phdr += struct.pack("<20sHHHIII", name.encode(), i, 0, i, 0, 0, 0)
        pbag += struct.pack("<HH", i, 0)
        pgen += struct.pack("<HH", 41, i)
    k = len(samples)
    shdr += struct.pack("<20sIIIIIBbHH", b"EOS", 0, 0, 0, 0, 0, 0, 0, 0, 0)
    inst += struct.pack("<20sH", b"EOI", k)
    ibag += struct.pack("<HH", 3 * k, 0)
    igen += struct.pack("<HH", 0, 0)
    phdr += struct.pack("<20sHHHIII", b"EOP", 0, 0, k, 0, 0, 0)
    pbag += struct.pack("<HH", k, 0)
    pgen += struct.pack("<HH", 0, 0)
    body = b"sfbk" + _list(b"INFO", _chunk(b"ifil", struct.pack("<HH", 2, 1)))
    body += _list(b"sdta", _chunk(b"smpl", smpl))
    body += _list(
        b"pdta",
        _chunk(b"phdr", phdr), _chunk(b"pbag", pbag), _chunk(b"pmod", b"\0" * 10), _chunk(b"pgen", pgen),
        _chunk(b"inst", inst), _chunk(b"ibag", ibag), _chunk(b"imod", b"\0" * 10), _chunk(b"igen", igen),
        _chunk(b"shdr", shdr),
    )
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path


@pytest.fixture
def sf2(tmp_path):
    return make_sf2(tmp_path / "Grand Piano.sf2", [("Piano", sine(440), 69, (0, 127)), ("Bass", sine(110), 45, (20, 60))])


@pytest.fixture
def sfz(tmp_path):
    d = tmp_path / "Strings"
    (d / "samples").mkdir(parents=True)
    sf.write(d / "samples" / "low A2.wav", sine(110), SR)
    sf.write(d / "samples" / "high A4.wav", sine(440), SR)
    (d / "Strings.sfz").write_text(
        "// cordes\n<control> default_path=samples/\n<group> ampeg_release=0.3\n"
        "<region> sample=low A2.wav lokey=c1 hikey=b3 pitch_keycenter=a2\n"
        "<region> sample=high A4.wav lokey=c4 hikey=127 pitch_keycenter=69 volume=-6\n",
        encoding="utf-8",
    )
    return d / "Strings.sfz"


def test_sf2_prereglages_et_zones(sf2):
    assert ins.sf2_presets(sf2) == ["000:000 Piano", "000:001 Bass"]
    piano = ins.load(sf2)
    assert piano.kind == "sf2" and len(piano.zones) == 1
    z = piano.zones[0]
    assert z.root == 69 and z.loop is not None and z.sr == SR
    bass = ins.load(sf2, preset=1)
    assert bass.key_range == (20, 60) and bass.preset_index == 1


def test_sf2_joue_juste_et_tient_la_note_grace_a_la_boucle(sf2):
    eng = SamplerEngine()
    eng.set_instrument(ins.load(sf2))
    eng.note_on(81, 100)  # La5 = une octave au-dessus de la note d'origine
    out = eng.render(SR // 2)
    assert abs(dominant_freq(out) - 880) < 10
    eng.render(SR * 2)  # plus long que l'échantillon : la boucle maintient le son
    assert np.abs(eng.render(1024)).max() > 0.05
    eng.note_off(81)
    eng.render(SR)
    assert not eng.voices


def test_sfz_regions_notes_et_volume(sfz):
    inst = ins.load(sfz)
    assert inst.kind == "sfz" and len(inst.zones) == 2
    low, high = sorted(inst.zones, key=lambda z: z.lokey)
    assert (low.lokey, low.hikey, low.root) == (24, 59, 45)
    assert high.lokey == 60 and abs(high.gain - 0.501) < 0.01 and low.release == pytest.approx(0.3)
    assert {p.name for p in inst.files} == {"Strings.sfz", "low A2.wav", "high A4.wav"}
    eng = SamplerEngine()
    eng.set_instrument(inst)
    eng.note_on(57, 100)  # La3 : joué avec l'échantillon grave, transposé d'une octave
    assert abs(dominant_freq(eng.render(SR // 2)) - 220) < 6
    assert ins.sfz_note("c4") == 60 and ins.sfz_note("f#3") == 54 and ins.sfz_note("eb2") == 39


def test_ecoute_et_analyse_d_un_instrument(sf2, sfz):
    data, sr, dur = ins.read_audio(sf2)
    assert sr == SR and dur == pytest.approx(2.5, abs=0.01)
    assert abs(dominant_freq(data[: SR]) - 261.6) < 6  # une note : Do5 (60)
    data, _sr, _ = ins.read_audio(sfz)
    assert np.abs(data).max() > 0.1


def test_import_d_instruments_sans_les_echantillons_du_sfz(tmp_path, sf2, sfz, conn):
    from sonotheque.library.importer import import_folder

    report = import_folder(conn, tmp_path)
    rows = {r["name"]: r for r in conn.execute("SELECT * FROM sounds")}
    assert set(rows) == {"Grand Piano", "Strings"}, "les échantillons d'un SFZ ne sont pas importés un par un"
    assert rows["Grand Piano"]["audio_format"] == "sf2" and rows["Grand Piano"]["family"] == "instrument"
    assert "Pianos" in {r[0] for r in conn.execute("SELECT category FROM sound_categories WHERE sound_id = ?", (rows["Grand Piano"]["id"],))}
    assert rows["Strings"]["duration_s"] == pytest.approx(2.5, abs=0.01)
    assert report.failed == 0


def test_export_de_l_instrument(tmp_path, sf2, sfz):
    from sonotheque.library.export import export_instrument

    dest = tmp_path / "export"
    dest.mkdir()
    out = export_instrument(sf2, dest)
    assert out == dest / "Grand Piano.sf2" and out.read_bytes() == sf2.read_bytes()
    out = export_instrument(sfz, dest)
    assert out == dest / "Strings" / "Strings.sfz"
    assert (dest / "Strings" / "samples" / "low A2.wav").is_file()
    assert len(ins.load(out).zones) == 2  # l'instrument exporté fonctionne tel quel
    wav = tmp_path / "Kick.wav"
    sf.write(wav, sine(60, 0.2), SR)
    assert export_instrument(wav, dest) == dest / "Kick.wav"
    assert export_instrument(wav, dest) == dest / "Kick (2).wav"  # ne remplace jamais un fichier


def test_sfz_define_include_couches_et_variantes(tmp_path):
    """Comme les vraies banques (Splendid Grand Piano, DrumGizmo) : macros, fichiers inclus, conditions."""
    d = tmp_path / "Piano"
    (d / "Samples").mkdir(parents=True)
    (d / "Data").mkdir()
    for n in ("pp C4", "ff C4", "rr2 C4", "res C4", "rel C4"):
        sf.write(d / "Samples" / f"{n}.wav", sine(261.6, 0.3), SR)
    (d / "Data" / "PP.txt").write_text("<region> key=60 sample=pp C4.$EXT\n")
    (d / "Data" / "FF.txt").write_text(
        "<region> key=60 sample=ff C4.$EXT seq_length=2 seq_position=1\n"
        "<region> key=60 sample=rr2 C4.$EXT seq_length=2 seq_position=2\n"
    )
    (d / "Data" / "Res.txt").write_text("<region> key=60 sample=res C4.$EXT\n")
    (d / "Piano.sfz").write_text(
        "#define $EXT wav\n#define $DIR Data\n#define $RES 70\n"
        "<control> default_path=Samples/ set_cc$RES=0\n"
        "<group> locc64=65 // résonance : pédale enfoncée seulement\n#include \"$DIR/Res.txt\"\n"
        "<group> lovel=1 hivel=64\n#define $DYN PP\n#include \"$DIR/$DYN.txt\"\n"
        "<group> lovel=65 hivel=127 #define $DYN FF\n#include \"$DIR/$DYN.txt\"\n"
        "<group> trigger=release\n<region> key=60 sample=rel C4.$EXT\n"
    )
    inst = ins.load(d / "Piano.sfz")
    assert [z._data.path.name for z in inst.zones_for(60, 30)] == ["pp C4.wav"]
    assert [z._data.path.name for z in inst.zones_for(60, 110)] == ["ff C4.wav"]
    assert len(inst.zones) == 2
    assert {p.name for p in ins.sfz_samples(d / "Piano.sfz")} == {f"{n}.wav" for n in ("pp C4", "ff C4", "rr2 C4", "res C4", "rel C4")}
