"""Construit les sons de référence qui servent à reconnaître un instrument à l'écoute.

Chaque référence est un son dont la nature est connue sans ambiguïté : rangé par
le facteur dans un dossier « Violin Section », « Snare Drum », « hat_open »…, ou
synthétisé par l'application elle-même avec une recette connue (808, riser…).
On en garde l'empreinte CLAP (et quelques mesures du signal) ; le classement
d'un son inconnu compare ensuite son écoute à ces références.

Usage : python tools/build_refs.py <dossier modèle CLAP> <sortie .npz> <racine>...
Les racines contiennent VCSL, VSCO-2-CE, les kits Karoryfer… ; chaque règle de
REFERENCES s'applique au chemin relatif des fichiers trouvés.
"""

from __future__ import annotations

import logging
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sonotheque.analysis.clap import ClapAudio  # noqa: E402
from sonotheque.analysis.identify import measure  # noqa: E402
from sonotheque.audio.instrument import read_audio  # noqa: E402

AUDIO = {".wav", ".flac", ".ogg", ".aif", ".aiff"}
PER_SOURCE = 40      # au plus N fichiers par (catégorie, source), tirés au hasard
PER_SUB = 160        # au plus N références par catégorie

# (motif sur le chemin, sous-catégorie, source). Le premier motif qui correspond gagne.
REFERENCES: list[tuple[str, str, str]] = [
    # VSCO 2 CE
    (r"VSCO-2-CE/Strings/(Solo Violin|Violin Section)", "Violin", "vsco"),
    (r"VSCO-2-CE/Strings/Cello", "Cello", "vsco"),
    (r"VSCO-2-CE/Strings/(Viola|Solo Contrabass)", "Strings", "vsco"),
    (r"VSCO-2-CE/Strings/Harp", "Orchestral Instruments", "vsco"),
    (r"VSCO-2-CE/Brass/", "Brass", "vsco"),
    (r"VSCO-2-CE/Woodwinds/", "Woodwinds", "vsco"),
    (r"VSCO-2-CE/Percussion/Timpani", "Orchestral Instruments", "vsco"),
    (r"VSCO-2-CE/Percussion/(Glock|Xylo|Marimba)", "Mallet Instruments", "vsco"),
    (r"VSCO-2-CE/Keys/Upright", "Piano", "vsco"),
    (r"VSCO-2-CE/Keys/Organ", "Organ", "vsco"),
    (r"VSCO 1 Percussion/drums/snare", "Snare", "vsco"),
    (r"VSCO 1 Percussion/varMetal/Cymbals", "Cymbal", "vsco"),
    (r"VSCO 1 Percussion/varMetal/triangle", "Percussion", "vsco"),
    (r"VSCO 1 Percussion/varWood/.*(claves|guiro|ratchet|slapstick|log_drum)", "Percussion", "vsco"),
    (r"VSCO 1 Percussion/varWood/.*(maraca|Shaker)", "Shaker", "vsco"),
    # VCSL
    (r"VCSL/.*(Pipe Organ|Renaissance Organ)", "Organ", "vcsl"),
    (r"VCSL/.*(Recorder|Saxello|Tenor Saxophone)", "Woodwinds", "vcsl"),
    (r"VCSL/.*TX81Z/(FM Piano|Piano 1)", "Electric Piano", "vcsl"),
    (r"VCSL/.*TX81Z/Clavisynth", "Synth Keys", "vcsl"),
    (r"VCSL/.*/(Bongos|Conga|Darbuka|Frame Drum|Cajon|Woodblock|Guiro|Claves|Cowbells|Agogo Bells|Triangles|Slapstick|Vibraslap|Anvil|Brake Drum|Slit Drum)/", "Percussion", "vcsl"),
    (r"VCSL/.*/(Tom 1|Tom 2|Legacy Toms)/", "Tom", "vcsl"),
    (r"VCSL/.*/(Snare Drum[^/]*|Legacy Snares)/", "Snare", "vcsl"),
    (r"VCSL/.*/Timpani", "Orchestral Instruments", "vcsl"),
    (r"VCSL/.*/(Folk Harp|Concert Harp)/", "Orchestral Instruments", "vcsl"),
    (r"VCSL/.*/(Upright Piano|Grand Piano)[^/]*/", "Piano", "vcsl"),
    (r"VCSL/.*/Tambourine", "Tambourine", "vcsl"),
    (r"VCSL/.*/Claps/", "Clap", "vcsl"),
    (r"VCSL/.*/(Xylophone|Balafon|Tubular Glockenspiel|Tubular Bells[^/]*|Hand Chimes|Marimba|Vibraphone|Glockenspiel)/", "Mallet Instruments", "vcsl"),
    (r"VCSL/.*/Hi-Hat Cymbal/.*(Close|HitC)", "Closed Hi-Hat", "vcsl"),
    (r"VCSL/.*/Hi-Hat Cymbal/.*(Open|HitO)", "Open Hi-Hat", "vcsl"),
    (r"VCSL/.*/(Clash Cymbals[^/]*|Suspended Cymbal[^/]*)/", "Cymbal", "vcsl"),
    (r"VCSL/.*/Shaker", "Shaker", "vcsl"),
    # Kits de batterie Karoryfer (échantillons bruts rangés par pièce)
    (r"swirly-drums/Samples/(kick_buzz|marching_kick|cajon_kick)/", "Kick", "swirly"),
    (r"swirly-drums/Samples/(snare_dig|snare_main|snare_edge)/", "Snare", "swirly"),
    (r"swirly-drums/Samples/(hat_closed|hat_tight|hat_foot|hat_quarter)/", "Closed Hi-Hat", "swirly"),
    (r"swirly-drums/Samples/(hat_open|hat_sizzling)/", "Open Hi-Hat", "swirly"),
    (r"swirly-drums/Samples/ride/", "Ride", "swirly"),
    (r"swirly-drums/Samples/(crash|crash_broken|china)/", "Crash", "swirly"),
    (r"swirly-drums/Samples/(cowbell|darbouka|djembe|hbongo|lbongo)/", "Percussion", "swirly"),
    (r"big-rusty-drums/Samples/(crash|china)[^/]*/(cr|cn|bl)/", "Crash", "rusty"),
    (r"big-rusty-drums/Samples/ride[^/]*/", "Ride", "rusty"),
    (r"big-rusty-drums/Samples/hihat_14/(open|ho|qo)/", "Open Hi-Hat", "rusty"),
    (r"big-rusty-drums/Samples/hihat_14/(cl|tc|chik)/", "Closed Hi-Hat", "rusty"),
    (r"big-rusty-drums/Samples/kick_24[^/]*/(kick|tc)/", "Kick", "rusty"),
    (r"big-rusty-drums/Samples/tom_\d+/(center|tc)/", "Tom", "rusty"),
    (r"big-rusty-drums/Samples/snare_14/(center|tcenter)/", "Snare", "rusty"),
    (r"big-rusty-drums/Samples/snare_14/(rimshot|trimshot|sidestick)/", "Rimshot", "rusty"),
    (r"frankensnare/Samples/[^/]*_rimshot/", "Rimshot", "franken"),
    (r"frankensnare/Samples/[^/]*_basic/(top|oh)/", "Snare", "franken"),
    # Rendus de kits (une frappe par pièce) et instruments jouables
    (r"_Sonotheque/.*(Kick|KickL|KickR)[^/]*\.wav$", "Kick", "kits"),
    (r"_Sonotheque/.*(HihatClosed|Hat Closed|Hihat Closed)", "Closed Hi-Hat", "kits"),
    (r"_Sonotheque/.*(HihatOpen|Hat Open)", "Open Hi-Hat", "kits"),
    (r"_Sonotheque/.*Ride(L|R)?\.wav$", "Ride", "kits"),
    (r"_Sonotheque/.*Crash(L|R|\s?\d)?\.wav$", "Crash", "kits"),
    (r"_Sonotheque/.*Tom\s?\d", "Tom", "kits"),
    (r"_Sonotheque/.*Snare\.wav$", "Snare", "kits"),
    (r"(meatbass|fashionbass|growlybass|pastabass|swagbass|sneakybass|black-and-blue-basses)/", "Bass Guitar", "karoryfer-bass"),
    (r"(shinyguitar|emilyguitar|black-and-green-guitars|caveman-cosmonaut)/", "Guitar", "karoryfer-guitar"),
    (r"(bear-sax|weresax|mtg-solo-sax|ixox-flute)/", "Woodwinds", "sax-flute"),
    (r"(scarypiano|maestro-concert-grand|splendid-grand-piano|salamander|headroom)/", "Piano", "pianos"),
    (r"terkelsen-marimba/", "Mallet Instruments", "marimba"),
]

# Dossiers du pack synthétisé par l'application -> sous-catégorie.
GENERATED = {
    "Kicks": "Kick", "Claps": "Clap", "Cymbals": "Crash", "Hats": "Closed Hi-Hat", "Percussions": "Percussion",
    "Snares": "Snare", "Cinematique": "Cinematic FX", "Downlifters": "Downlifter", "Drones et textures": "Synth Texture",
    "Glitches": "Glitch", "Impacts": "Impact", "Lasers": "Sound Design FX", "Noise": "Noise FX", "Risers": "Riser",
    "Sweeps": "Sweep", "Transitions": "Transition", "Ambiances": "Texture FX", "808 Bass": "808", "Acid Bass": "Acid Bass",
    "FM Bass": "FM Bass", "Reese Bass": "Reese Bass", "Rolling Bass": "Synth Bass", "Sub Bass": "Sub Bass",
    "Wobble Bass": "Synth Bass", "Keys": "Synth Keys", "Leads": "Lead", "Pads": "Pad", "Plucks": "Pluck",
    "Stabs": "Synth Chord",
}


def scan(roots: list[Path]) -> dict[tuple[str, str], list[Path]]:
    rules = [(re.compile(p, re.I), sub, src) for p, sub, src in REFERENCES]
    found: dict[tuple[str, str], list[Path]] = defaultdict(list)
    for root in roots:
        for p in root.rglob("*"):
            if p.suffix.lower() not in AUDIO or "/.git/" in str(p):
                continue
            rel = str(p)
            for rx, sub, src in rules:
                if rx.search(rel):
                    found[(sub, src)].append(p)
                    break
    return found


def generated_waves(variants: int = 3):
    """Rejoue les recettes du pack synthétisé avec d'autres graines."""
    from sonotheque.library import synth_pack

    for snd in synth_pack.sounds():
        sub = None
        for part in reversed(snd.folder.split("/")):
            if part in GENERATED:
                sub = GENERATED[part]
                break
        if sub is None or "Tape" in snd.name:
            continue
        for k in range(variants):
            try:
                x = snd.render(np.random.default_rng(snd.seed + 7919 * (k + 1)))
            except Exception:
                continue
            yield sub, f"gen:{snd.folder}/{snd.name}#{k}", np.asarray(x, dtype=np.float32), synth_pack.SR


def main() -> None:
    logging.disable(logging.WARNING)
    model_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
    roots = [Path(r) for r in sys.argv[3:]]
    enc = ClapAudio(model_dir / "clap_audio.onnx", threads=4)
    rng = random.Random(7)
    found = scan(roots)
    per_sub: dict[str, list[tuple[str, Path]]] = defaultdict(list)
    for (sub, src), files in sorted(found.items()):
        rng.shuffle(files)
        per_sub[sub] += [(src, f) for f in files[:PER_SOURCE]]
    embs, feats, subs, srcs, names = [], [], [], [], []
    t0 = time.time()
    for sub, items in sorted(per_sub.items()):
        rng.shuffle(items)
        for src, f in items[:PER_SUB]:
            try:
                x, sr, _ = read_audio(str(f), 10.0)
            except Exception:
                continue
            m = x.mean(1) if x.ndim > 1 else x
            if len(m) < sr * 0.03 or np.max(np.abs(m)) < 1e-4:
                continue
            embs.append(enc.embed_file(str(f)))
            feats.append([-1.0 if v is None else v for v in measure(m, sr).as_dict().values()])
            subs.append(sub), srcs.append(src), names.append(str(f))
        print(f"{sub:24} {sum(1 for s in subs if s == sub):4}  {time.time() - t0:6.0f}s", flush=True)
    import soxr
    from sonotheque.analysis.clap import features as _unused  # noqa: F401
    for sub, name, x, sr in generated_waves():
        m = x.mean(1) if x.ndim > 1 else x
        m = m[: int(sr * 10)]
        if np.max(np.abs(m)) < 1e-4:
            continue
        w = soxr.resample(m, sr, 48000).astype(np.float32)
        embs.append(enc.embed_waveform(w))
        feats.append([-1.0 if v is None else v for v in measure(m, sr).as_dict().values()])
        subs.append(sub), srcs.append("generated"), names.append(name)
    print(f"generated done {time.time() - t0:.0f}s, total {len(subs)}")
    np.savez_compressed(out, emb=np.asarray(embs, np.float32), feat=np.asarray(feats, np.float32),
                        sub=np.asarray(subs), src=np.asarray(srcs), name=np.asarray(names))


if __name__ == "__main__":
    main()
