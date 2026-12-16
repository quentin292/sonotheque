import numpy as np

from sonotheque.audio.engine import SamplerEngine
from sonotheque.audio.notes import KEYMAP, note_name
from sonotheque.audio.pitch import detect_midi

SR = 44100


def tone(freq, seconds=1.0):
    t = np.arange(int(SR * seconds)) / SR
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def dominant_freq(x):
    spec = np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / SR)[np.argmax(spec)]


def test_noms_de_notes_et_clavier():
    from PySide6.QtCore import Qt

    assert note_name(60) == "Do5" and note_name(62) == "Ré5" and note_name(69) == "La5"
    k = Qt.Key
    assert [KEYMAP[x] for x in (k.Key_A, k.Key_Z, k.Key_E, k.Key_R, k.Key_T, k.Key_Y, k.Key_U)] == [0, 2, 4, 5, 7, 9, 11]
    assert KEYMAP[k.Key_Eacute] == 1  # Do#


def test_detection_de_hauteur():
    assert round(detect_midi(tone(440), SR)) == 69
    assert round(detect_midi(tone(110), SR)) == 45
    noise = np.random.default_rng(1).standard_normal(SR).astype(np.float32)
    assert detect_midi(noise, SR) is None  # pas de hauteur : on ne l'invente pas


def test_transposition_polyphonie_et_relachement():
    e = SamplerEngine(SR)
    e.load(tone(440, 2.0), SR, root=69)
    e.note_on(81)  # une octave au-dessus
    out = e.render(8192)
    assert abs(dominant_freq(out) - 880) < 15
    e.note_on(69)
    assert e.active_notes == {69, 81}
    e.note_off(81)
    e.note_off(69)
    e.render(SR // 2)  # le fondu de relâchement se termine
    assert e.voices == []


def test_sustain():
    e = SamplerEngine(SR)
    e.load(tone(220, 3.0), SR, root=57)
    e.set_sustain(True)
    e.note_on(60)
    e.note_off(60)
    e.render(4096)
    assert e.active_notes == {60}
    e.set_sustain(False)
    e.render(SR // 2)
    assert e.voices == []
