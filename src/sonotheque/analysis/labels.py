"""Descriptions (en anglais, la langue d'entraînement de CLAP) utilisées pour classer les sons.

Chaque sous-catégorie (Kick, 808, Riser…) est décrite par quelques phrases simples. Leurs vecteurs
CLAP sont calculés une fois pour toutes (`tools/build_prompts.py`) et livrés dans `prompts.npz`.

"""

TYPE_PROMPTS: dict[str, tuple[str, ...]] = {
    "Kick": ("a kick drum one shot", "a single electronic kick drum hit", "a bass drum hit"),
    "Snare": ("a snare drum hit", "a single snare drum one shot"),
    "Clap": ("a hand clap", "a single electronic clap one shot"),
    "Closed Hi-Hat": ("a closed hi-hat hit", "a short tight hi-hat tick"),
    "Open Hi-Hat": ("an open hi-hat", "a sizzling open hi-hat hit"),
    "Ride": ("a ride cymbal hit", "a ride cymbal bell ping"),
    "Crash": ("a crash cymbal hit", "a loud crash cymbal"),
    "Cymbal": ("a cymbal hit", "a china cymbal", "a splash cymbal"),
    "Percussion": ("a percussion hit", "a conga hit", "a bongo hit", "a cowbell", "a woodblock hit"),
    "Tom": ("a tom drum hit", "a floor tom hit"),
    "Rimshot": ("a rimshot", "a rim click", "a sidestick hit"),
    "Shaker": ("a shaker", "a single shaker shake"),
    "Tambourine": ("a tambourine hit", "a tambourine jingle"),
    "Drum Fill": ("a drum fill", "a short drum roll"),
    "808": ("an 808 bass", "a booming 808 sub bass note", "a trap 808 bass hit with long decay"),
    "Sub Bass": ("a deep sine sub bass note", "a pure low sub bass tone"),
    "Synth Bass": ("a synth bass note", "an electronic bass synthesizer note"),
    "Analog Bass": ("an analog synth bass", "a moog bass note"),
    "Reese Bass": ("a reese bass", "a detuned growling reese bass"),
    "Acid Bass": ("an acid 303 bass note", "a squelchy resonant acid bass"),
    "FM Bass": ("an fm bass", "a metallic fm synthesis bass"),
    "Bass One-Shot": ("a bass one shot", "a short bass stab"),
    "Lead": ("a synth lead note", "a lead synthesizer", "a supersaw lead"),
    "Pluck": ("a synth pluck", "a short plucked synth note"),
    "Pad": ("a synth pad", "a soft sustained pad chord", "an evolving pad"),
    "Arpeggio": ("a synth arpeggio", "an arpeggiated synth sequence"),
    "Synth Keys": ("a synth keys sound", "an electronic keyboard sound"),
    "Synth Chord": ("a synth chord stab", "a chord played on a synthesizer"),
    "Synth One-Shot": ("a synth stab", "a synth one shot"),
    "Synth Texture": ("a synth drone", "a sustained synth texture"),
    "Piano": ("a piano note", "an acoustic grand piano"),
    "Electric Piano": ("an electric piano note", "a rhodes electric piano", "a wurlitzer"),
    "Organ": ("an organ note", "a church organ", "a hammond organ"),
    "Strings": ("an orchestral string section", "strings ensemble"),
    "Violin": ("a violin note", "a solo violin"),
    "Cello": ("a cello note", "a double bass bowed note"),
    "Brass": ("a trumpet note", "a brass section", "a trombone", "a tuba", "a french horn"),
    "Woodwinds": ("a flute note", "a clarinet note", "a saxophone note", "an oboe", "a bassoon"),
    "Guitar": ("an electric guitar note", "an acoustic guitar note", "a banjo", "a guitar chord"),
    "Bass Guitar": ("an electric bass guitar note", "a fingered bass guitar", "a slap bass"),
    "Mallet Instruments": ("a marimba note", "a xylophone", "a vibraphone", "a glockenspiel", "a bell"),
    "Orchestral Instruments": ("an orchestral instrument", "a harp note", "timpani"),
    "Riser": ("a riser", "a rising build up sound effect", "an uplifter"),
    "Downlifter": ("a downlifter", "a falling sound effect"),
    "Impact": ("an impact", "a cinematic boom hit", "a heavy impact sound effect"),
    "Sweep": ("a noise sweep", "a filter sweep"),
    "Whoosh": ("a whoosh", "a swoosh pass by sound effect"),
    "Reverse": ("a reversed sound", "a reverse cymbal swell"),
    "Glitch": ("a digital glitch", "glitchy digital noise"),
    "Stutter": ("a stutter effect", "a repeated stuttering sound"),
    "Transition": ("a transition sound effect", "a tape stop effect"),
    "Noise FX": ("white noise", "static noise burst"),
    "Texture FX": ("a sound texture", "a granular texture"),
    "Industrial FX": ("a metallic industrial hit", "machine noise", "metal clang"),
    "Cinematic FX": ("a cinematic sound effect", "a movie trailer braam"),
    "Bass Drop": ("a sub drop", "a bass drop sound effect"),
    "Crash FX": ("a crash sound effect", "glass shattering", "a big crash and debris"),
    "Sound Design FX": ("a sound effect", "a sci-fi sound effect", "a laser zap"),
    "Vocal One-Shot": ("a sung vocal note", "a female vocal one shot", "a male vocal note"),
    "Vocal Chop": ("a vocal chop", "a chopped vocal sample"),
    "Spoken Word": ("a spoken word phrase", "a person talking"),
}

# Ce qui n'a pas sa place dans la bibliothèque (boucles, morceaux, prises longues).
REJECT_PROMPTS: dict[str, tuple[str, ...]] = {
    "drum loop": ("a drum loop", "a drum beat", "a techno drum groove"),
    "music loop": ("a melodic loop", "a music loop with melody", "a song"),
    "ambience": ("an ambient atmosphere field recording", "room tone", "city ambience"),
}


def all_prompts() -> list[str]:
    out: list[str] = []
    for group in (*TYPE_PROMPTS.values(), *REJECT_PROMPTS.values()):
        out += [p for p in group if p not in out]
    return out
