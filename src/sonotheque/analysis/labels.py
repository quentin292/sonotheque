"""Descriptions (en anglais, la langue d'entraînement de CLAP) utilisées pour classer les sons.

Chaque catégorie, ambiance et caractéristique est décrite par quelques
phrases simples. Leurs vecteurs CLAP sont calculés une fois pour toutes
(`tools/build_prompts.py`) et livrés avec l'application dans `prompts.npz`.
"""

CATEGORY_PROMPTS: dict[str, tuple[str, ...]] = {
    "808": ("an 808 bass", "a booming 808 sub bass note", "a trap 808 bass hit"),
    "Sub-basses": ("a deep sub bass", "a low sine sub bass note"),
    "Reese": ("a reese bass", "a detuned growling reese bass"),
    "Acid": ("an acid 303 bassline", "a squelchy resonant acid bass"),
    "Wobbles": ("a wobble bass", "a dubstep wobble bass"),
    "Basses": ("a synth bass", "an electronic bass sound", "a bass guitar"),
    "Supersaws": ("a supersaw lead", "a big trance supersaw chord"),
    "Leads": ("a synth lead melody", "a lead synthesizer"),
    "Pads": ("a synth pad", "a soft evolving pad", "a warm sustained pad chord"),
    "Plucks": ("a synth pluck", "a short plucked synth note"),
    "Pianos": ("a piano", "an acoustic piano note"),
    "Pianos électriques": ("an electric piano", "a rhodes electric piano"),
    "Orgues": ("an organ", "a church organ chord"),
    "Keys": ("a keyboard instrument", "keys"),
    "Arpeggios": ("a synth arpeggio", "an arpeggiated sequence"),
    "Stabs": ("a synth stab", "a short chord stab"),
    "Chords": ("a synth chord", "a chord progression"),
    "Synthés": ("a synthesizer sound", "an analog synth"),
    "Kicks": ("a kick drum", "a techno kick drum", "a bass drum hit"),
    "Snares": ("a snare drum", "a snare hit"),
    "Claps": ("a hand clap", "an electronic clap"),
    "Hi-hats": ("a hi-hat", "a closed hi-hat", "an open hi-hat"),
    "Cymbales": ("a crash cymbal", "a ride cymbal"),
    "Toms": ("a tom drum", "a tom hit"),
    "Rimshots": ("a rimshot", "a rim click"),
    "Shakers": ("a shaker", "a tambourine"),
    "Percussions diverses": ("a percussion hit", "a conga", "a bongo", "a cowbell"),
    "Percussions": ("a drum hit", "a percussion sound"),
    "Boucles de batterie": ("a drum loop", "a drum beat", "a techno drum groove"),
    "Boucles mélodiques": ("a melodic loop", "a music loop with melody"),
    "Boucles": ("a loop", "a repeating musical loop"),
    "Chants": ("a singing voice", "a vocal melody", "a female vocal"),
    "Vocal chops": ("a vocal chop", "a short vocal sample", "a spoken word"),
    "Voix": ("a human voice", "vocals"),
    "Guitares": ("an electric guitar", "an acoustic guitar"),
    "Cordes": ("strings", "a violin", "a cello", "an orchestral string section"),
    "Cuivres": ("brass", "a trumpet", "a horn section"),
    "Bois": ("a flute", "a clarinet", "woodwinds"),
    "Instruments orchestraux": ("an orchestra", "an orchestral instrument"),
    "Drones": ("a drone", "a dark sustained drone"),
    "Bruits": ("white noise", "static noise"),
    "Textures": ("a sound texture", "a granular texture"),
    "Ambiances": ("an ambient atmosphere", "a field recording", "an ambience soundscape"),
    "Risers": ("a riser", "a rising build up sound effect", "an uplifter"),
    "Downlifters": ("a downlifter", "a falling sound effect"),
    "Impacts": ("an impact", "a cinematic boom hit", "a heavy impact sound effect"),
    "Sweeps": ("a noise sweep", "a filter sweep"),
    "Glitches": ("a glitch", "a stutter effect", "digital glitch noise"),
    "Whooshes": ("a whoosh", "a swoosh sound effect"),
    "Reverses": ("a reversed sound", "a reverse cymbal"),
    "Tape stops": ("a tape stop effect", "a slowing down tape effect"),
    "Transitions": ("a transition sound effect", "a sweep transition"),
    "FX": ("a sound effect", "an electronic sound effect"),
}

# Ambiance : description positive comparée à un son « neutre ».
MOOD_PROMPTS: dict[str, tuple[str, ...]] = {
    "Sombre": ("a dark sound", "a dark ominous sound"),
    "Lumineux": ("a bright sound", "a bright shiny sound"),
    "Aérien": ("an airy sound", "a light airy floating sound"),
    "Agressif": ("an aggressive sound", "an aggressive distorted sound"),
    "Puissant": ("a powerful sound", "a huge powerful sound"),
    "Mélodique": ("a melodic sound", "a sound with a melody"),
    "Atmosphérique": ("an atmospheric sound", "an ambient atmospheric sound"),
    "Industriel": ("an industrial sound", "a metallic industrial sound"),
    "Futuriste": ("a futuristic sound", "a sci-fi sound"),
    "Organique": ("an organic natural sound", "an acoustic organic sound"),
    "Expérimental": ("an experimental sound", "a strange experimental sound"),
    "Vintage": ("a vintage sound", "a retro lo-fi sound"),
    "Minimaliste": ("a minimal sound", "a simple minimal sound"),
    "Spatial": ("a spacey sound", "a cosmic space sound"),
    "Percutant": ("a punchy sound", "a punchy hard hitting sound"),
    "Mystérieux": ("a mysterious sound", "an eerie mysterious sound"),
}
NEUTRAL_PROMPTS: tuple[str, ...] = ("a sound", "an audio recording")

# Caractéristique : description du pôle « 10 » contre le pôle « 1 ».
TRAIT_PROMPTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "Créativité": (("a creative unusual sound",), ("a plain generic sound",)),
    "Agressivité": (("an aggressive harsh distorted sound",), ("a gentle soft calm sound",)),
    "Énergie": (("an energetic intense sound",), ("a calm quiet sound",)),
    "Profondeur": (("a deep sound with depth",), ("a thin shallow sound",)),
    "Luminosité": (("a bright crisp sound",), ("a dark muffled sound",)),
    "Originalité": (("an original unique sound",), ("a common ordinary sound",)),
    "Complexité": (("a complex layered evolving sound",), ("a simple plain sound",)),
    "Caractère électronique": (("an electronic synthesized sound",), ("an acoustic natural sound",)),
    "Caractère organique": (("an organic acoustic sound",), ("a synthetic digital sound",)),
    "Puissance": (("a powerful huge sound",), ("a weak small sound",)),
    "Chaleur": (("a warm analog sound",), ("a cold sterile sound",)),
    "Spatialisation": (("a wide spacious reverberant sound",), ("a dry narrow sound",)),
    "Texture": (("a textured gritty grainy sound",), ("a smooth clean sound",)),
    "Tension": (("a tense suspenseful sound",), ("a relaxed peaceful sound",)),
}


def all_prompts() -> list[str]:
    out: list[str] = []
    for group in CATEGORY_PROMPTS.values():
        out += group
    for group in MOOD_PROMPTS.values():
        out += group
    out += NEUTRAL_PROMPTS
    for pos, neg in TRAIT_PROMPTS.values():
        out += pos + neg
    return sorted(set(out))
