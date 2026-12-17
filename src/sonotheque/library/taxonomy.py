"""Classement par type réel d'instrument ou de son (refonte de la bibliothèque).

Cinq grandes familles demandées (plus les voix), chacune découpée en
sous-catégories précises. Aucune catégorie subjective (« sombre »,
« agressif »…) : un son est un Kick, une 808, un Riser… ou il est mis
« À vérifier ».
"""

from __future__ import annotations

TAXONOMY: dict[str, tuple[str, ...]] = {
    "Drums & Percussions": (
        "Kick", "Snare", "Clap", "Closed Hi-Hat", "Open Hi-Hat", "Ride", "Crash", "Cymbal",
        "Percussion", "Tom", "Rimshot", "Shaker", "Tambourine", "Drum Fill",
    ),
    "Bass": ("808", "Sub Bass", "Synth Bass", "Analog Bass", "Reese Bass", "Acid Bass", "FM Bass", "Bass One-Shot"),
    "Synthesizers": (
        "Lead", "Pluck", "Pad", "Arpeggio", "Synth Keys", "Synth Chord", "Synth One-Shot", "Synth Texture",
    ),
    "Instruments": (
        "Piano", "Electric Piano", "Organ", "Strings", "Violin", "Cello", "Brass", "Woodwinds", "Guitar",
        "Bass Guitar", "Mallet Instruments", "Orchestral Instruments",
    ),
    "FX": (
        "Riser", "Downlifter", "Impact", "Sweep", "Whoosh", "Reverse", "Glitch", "Stutter", "Transition",
        "Noise FX", "Texture FX", "Industrial FX", "Cinematic FX", "Bass Drop", "Crash FX", "Sound Design FX",
    ),
    "Vocals": ("Vocal One-Shot", "Vocal Chop", "Spoken Word"),
}

UNCERTAIN = "À vérifier"

FAMILY_OF: dict[str, str] = {sub: fam for fam, subs in TAXONOMY.items() for sub in subs}
SUBCATEGORIES: tuple[str, ...] = tuple(FAMILY_OF)
FAMILIES: tuple[str, ...] = tuple(TAXONOMY)

# Sons joués à une hauteur précise (pré-écoute sur Do 5, détection de la tonalité).
MELODIC_FAMILIES = {"Bass", "Synthesizers", "Instruments", "Vocals"}
UNPITCHED = {"Bass Drop", "Noise FX", "Spoken Word"}

# Anciennes catégories (v0.3 à v0.8) -> nouvelles, pour garder les choix faits à la main.
LEGACY: dict[str, str] = {
    "Kicks": "Kick", "Snares": "Snare", "Claps": "Clap", "Hi-hats": "Closed Hi-Hat", "Cymbales": "Cymbal",
    "Toms": "Tom", "Rimshots": "Rimshot", "Shakers": "Shaker", "Percussions diverses": "Percussion",
    "Percussions": "Percussion", "808": "808", "Sub-basses": "Sub Bass", "Reese": "Reese Bass",
    "Acid": "Acid Bass", "Wobbles": "Synth Bass", "Basses": "Synth Bass", "Leads": "Lead", "Supersaws": "Lead",
    "Pads": "Pad", "Plucks": "Pluck", "Arpeggios": "Arpeggio", "Stabs": "Synth One-Shot", "Chords": "Synth Chord",
    "Synthés": "Synth One-Shot", "Keys": "Synth Keys", "Pianos": "Piano", "Pianos électriques": "Electric Piano",
    "Orgues": "Organ", "Guitares": "Guitar", "Cordes": "Strings", "Cuivres": "Brass", "Bois": "Woodwinds",
    "Instruments orchestraux": "Orchestral Instruments", "Chants": "Vocal One-Shot", "Vocal chops": "Vocal Chop",
    "Voix": "Vocal One-Shot", "Drones": "Synth Texture", "Textures": "Texture FX", "Bruits": "Noise FX",
    "Ambiances": "Texture FX", "Risers": "Riser", "Downlifters": "Downlifter", "Impacts": "Impact",
    "Sweeps": "Sweep", "Glitches": "Glitch", "Whooshes": "Whoosh", "Reverses": "Reverse",
    "Tape stops": "Transition", "Transitions": "Transition", "FX": "Sound Design FX",
}


def family(sub: str | None) -> str | None:
    return FAMILY_OF.get(sub or "")


def is_melodic(sub: str | None) -> bool:
    return FAMILY_OF.get(sub or "") in MELODIC_FAMILIES and sub not in UNPITCHED
