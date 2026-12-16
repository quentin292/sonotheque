# Sonothèque — Étape 1 : recherche et faisabilité

_Version 1 — 16 décembre 2026_

Ce document répond à l'étape 1 du cahier des charges : quelles technologies, quels modèles IA et quelles sources de sons utiliser, avec leurs avantages, leurs limites, leurs coûts et leurs licences. Il distingue ce qui est faisable tout de suite, ce qui demande du travail, et ce qui est trop coûteux ou complexe.

Les licences indiquées ont été relevées sur les pages officielles ou des articles de presse spécialisée au moment de la rédaction. Elles changent : l'application conservera pour chaque fichier sa provenance et son statut, et affichera « droits non vérifiés » quand on ne sait pas.

---

## 1. Le principe qui rend le projet faisable

**L'application ne redistribue aucun son.** Elle est un moteur d'indexation et de recherche : tu télécharges (ou tu possèdes déjà) des banques, l'application les importe depuis tes disques, les analyse et les rend cherchables. Pour les sources disposant d'une API officielle (Freesound), elle interroge l'API et télécharge à ta demande, dans le respect des conditions.

Pourquoi c'est important :

- Beaucoup de banques gratuites interdisent la redistribution « en l'état » (exemple : les samples du Philharmonia Orchestra sont libres d'usage dans tes morceaux, mais ne peuvent pas être revendus ou redistribués comme samples). Une application qui les embarquerait serait en infraction ; une application qui les indexe sur ton disque ne l'est pas.
- Cela permet une bibliothèque immense sans gonfler l'installateur, et sans limite artificielle.
- Le catalogue des sources (nom, adresse, types de sons, formats, accès, licence, API, statut) est un fichier de données versionné dans le dépôt, enrichi au fil du temps sans modifier le code.

---

## 2. Technologies recommandées

### 2.1 Langage et interface : Python 3.12 + PySide6 (Qt 6)

| Option | Pour | Contre | Verdict |
|---|---|---|---|
| **Python + PySide6** | Développement rapide, Qt donne une interface native fluide et un vrai glisser-déposer Windows, accès direct à tout l'écosystème audio et IA (ONNX Runtime, librosa, NumPy). Licence LGPL, gratuite. | Python est plus lent que C++ : le chemin audio temps réel doit rester très court. | **Retenu** |
| C++ + Qt | Performances maximales | Développement 3 à 4 fois plus long, IA plus pénible à intégrer | Non, sauf pour un module ciblé si nécessaire |
| C++ + JUCE | Référence pour l'audio pro | Interface moins adaptée à une application de bibliothèque, licence commerciale au-delà d'un seuil de revenus | Non pour l'application ; idée gardée en réserve pour le moteur audio |
| Electron / web | Interfaces très riches | Consommation mémoire, audio et MIDI moins directs | Non (priorité RAM faible) |

**Le point clé :** dans l'architecture retenue, Python ne calcule jamais les échantillons audio note par note. Les instruments sont rendus par des bibliothèques C (FluidSynth, sfizz) et les samples sont lus depuis des tampons NumPy préchargés. Python ne fait qu'orchestrer, ce qui suffit pour une pré-écoute sans latence perceptible. Si un jour la latence pose problème, seul le moteur audio serait réécrit en C++, sans toucher au reste.

### 2.2 Moteur audio

| Brique | Rôle | Licence | Faisabilité |
|---|---|---|---|
| **sounddevice** (PortAudio) | Sortie audio, choix du périphérique, WASAPI sous Windows (latence ~10 ms en mode exclusif, ~20-30 ms en partagé) | MIT | Immédiate |
| **soundfile** (libsndfile) | Lecture/écriture WAV, FLAC, AIFF, OGG, MP3 | BSD / LGPL | Immédiate |
| **FluidSynth** (via pyfluidsynth) | Jeu des instruments SoundFont SF2/SF3 | LGPL 2.1 | Immédiate |
| **sfizz** (bibliothèque C, appelée via ctypes) | Jeu des instruments SFZ, le format libre le plus riche | BSD-2 | Travail supplémentaire : liaison Python à écrire (API C simple) |
| Mixeur maison (NumPy) | Pré-écoute des samples et FX, plusieurs voix, volume | — | Immédiate |
| Format DecentSampler (.dspreset) | Très utilisé par Pianobook et beaucoup de banques gratuites | Format XML ouvert | Travail supplémentaire : lecteur à écrire (format simple : zones de samples) |

Kontakt (.nki) et les formats propriétaires ne sont **pas** lisibles légalement hors du lecteur de Native Instruments : ces banques seront référencées mais pas jouables. Alternative réaliste : si tu possèdes la banque, tu peux en exporter des notes en WAV depuis FL Studio et les importer.

### 2.3 MIDI et clavier d'ordinateur

- **python-rtmidi** (MIT) : détection des claviers USB, sélection du périphérique, notes, vélocité, pédale de sustain (CC64). Immédiat.
- **Clavier d'ordinateur** : géré directement par Qt (appui/relâchement des touches), avec la disposition AZERTY de FL Studio, changement d'octave, vélocité réglable, raccourcis configurables. Immédiat.

### 2.4 Base de données et recherche

- **SQLite** (fichier local unique, sauvegardable sur un autre disque en une copie) avec :
  - **FTS5** pour la recherche plein texte instantanée (noms, tags, synonymes, descriptions) ;
  - **sqlite-vec** (MIT/Apache) pour stocker les empreintes IA et trouver les sons proches en quelques millisecondes, même sur des centaines de milliers de fichiers.
- Les fichiers audio restent où ils sont, sur un ou plusieurs disques. La base stocke chemin + taille + empreinte du contenu, ce qui permet de **retrouver un fichier déplacé ou renommé** et de signaler les fichiers manquants (disque débranché).

### 2.5 Analyse audio et IA

| Technologie | Ce qu'elle apporte | Licence | Verdict |
|---|---|---|---|
| **CLAP (LAION, clap-htsat-unfused)** exécuté par **ONNX Runtime** | Le cœur de la recherche intelligente : transforme un son **et** une phrase (« basse techno sombre et agressive ») en vecteurs comparables. Permet la recherche en langage naturel et la recherche par similarité avec un même modèle. Une version ONNX prête à l'emploi existe déjà (512 dimensions, entrée 48 kHz). | BSD-3 | **Retenu**, faisable immédiatement, tourne sur CPU |
| **CLAP2 (LAION, novembre 2026)** | Nouvelle génération publiée récemment, nettement meilleure sur les bancs d'essai (53,6 % contre 35,2 % pour LAION-CLAP sur MAEB-30). | Licence non confirmée au moment de la rédaction | **À évaluer** : l'architecture permettra de changer de modèle sans refaire l'application |
| MS-CLAP (Microsoft), M2D-CLAP | Alternatives de qualité comparable | MIT / à vérifier | Plan B |
| **Descripteurs DSP** (librosa + NumPy) | Mesures objectives : durée, enveloppe (montée, descente, impact), brillance (centroïde spectral), répartition des fréquences (sub, grave, médium, aigu), tonal ou percussif, tempo, tonalité, largeur stéréo, bruit | ISC | **Retenu**, immédiat |
| Modèles Essentia (genres Discogs, humeurs) | Classement par genre et ambiance | Code AGPL, modèles en général non commerciaux | Possible pour un usage personnel, en option, plus tard |

**Comment les curseurs subjectifs de 1 à 10 seront estimés.** Chaque critère (agressivité, chaleur, tension, etc.) est calculé en combinant :

1. les mesures objectives (ex. : énergie et distorsion pour l'agressivité, centroïde spectral pour la luminosité) ;
2. la proximité de l'empreinte CLAP avec des phrases de référence (« aggressive distorted sound » contre « soft gentle sound ») ;
3. les tags et le nom d'origine du fichier.

Chaque score est accompagné d'un **indice de confiance**. Un curseur réglé à 7 favorise les sons proches de 7 (pas « 7 ou plus »), un curseur neutre est ignoré, et un son dont l'estimation est incertaine est moins pénalisé qu'un son clairement hors cible. Ces valeurs sont affichées comme des estimations, et tu pourras les corriger : tes corrections serviront à recalibrer les estimations.

**Détection de la fonction d'un FX** (montée, descente, impact, texture, transition) : analyse de l'enveloppe d'énergie et de la trajectoire de la hauteur et de la brillance dans le temps, plus CLAP. Un riser a une énergie et une brillance qui montent ; un impact a une attaque brutale suivie d'une décroissance ; un downlifter fait l'inverse du riser. Faisable immédiatement avec une bonne fiabilité ; la fonction musicale (intro, build-up, drop…) en découle.

**Performance de l'analyse.** Sur un PC récent sans carte graphique dédiée, compter de l'ordre de 10 à 30 fichiers analysés par seconde pour les descripteurs et quelques fichiers par seconde pour CLAP (ordre de grandeur à mesurer). 100 000 sons = quelques heures d'indexation, **une seule fois**, en arrière-plan, à faible priorité, interruptible et reprise là où elle s'est arrêtée. Les fonctions IA pourront être désactivées.

### 2.6 Compatibilité FL Studio

- **Glisser-déposer vers FL Studio : faisable.** Qt exporte le fichier comme un fichier Windows classique ; FL Studio l'accepte dans la Playlist, le Channel Rack ou un sampler, comme depuis l'Explorateur.
- Pour les instruments joués : enregistrement de la note, de la phrase ou de la séquence en WAV 24 bits, puis glisser-déposer ou export dans un dossier d'export organisé (`Sonothèque/Exports/<catégorie>/`), qui peut être ajouté au navigateur de FL Studio.
- Aucun plugin, et FL Studio n'a pas besoin d'être ouvert.

### 2.7 Installation et mise à jour automatique

- **Empaquetage** : PyInstaller (ou Nuitka si le démarrage est trop lent) produit un exécutable Windows autonome : rien à installer côté Python.
- **Installateur + mise à jour : Velopack** (MIT, version Python 1.2 publiée en septembre 2026). Il crée un installateur `Setup.exe` en un clic, installe dans le profil utilisateur sans droits administrateur, et vérifie au démarrage la présence d'une nouvelle version sur les **Releases GitHub**. Les mises à jour sont des **deltas** (seule la différence est téléchargée) et s'appliquent au redémarrage. Tu n'auras plus jamais à retourner sur GitHub.
- **Construction automatique** : à chaque nouvelle version, GitHub Actions construit l'application sur une machine Windows, crée l'installateur et la mise à jour, et les publie.
- **Contrainte** : un dépôt privé ne sert ses fichiers qu'avec un jeton d'accès. Pour une mise à jour sans jeton caché dans l'application, il faut soit un dépôt public, soit un second dépôt public ne contenant que les versions (question posée séparément).
- Ta base de données, tes favoris et tes réglages sont stockés hors du dossier de l'application et ne sont jamais touchés par une mise à jour.

---

## 3. Sources de sons : premier inventaire

Légende de l'intégration :
- **Auto** : téléchargement ou import automatisable légalement (API officielle ou archive librement téléchargeable).
- **Assisté** : téléchargement manuel par toi (inscription, achat, page de téléchargement), puis l'application importe le dossier automatiquement et conserve la référence.
- **Référence** : la ressource est cataloguée (lien, contenu, conditions) mais n'est pas importable ou n'a pas d'intérêt à l'être.

Les licences marquées « à vérifier » n'ont pas été confirmées sur la page officielle pendant cette étape.

### 3.1 Bases et moteurs avec API

| Source | Contenu | Volume | Accès / licence | API | Intégration |
|---|---|---|---|---|---|
| **Freesound** (freesound.org, Université Pompeu Fabra) | Tout : FX, textures, field recordings, instruments, boucles | Plus de 600 000 sons | Gratuit avec compte. Chaque son a sa licence : CC0, CC-BY (crédit obligatoire), CC-BY-NC (pas d'usage commercial). API gratuite pour usage **non commercial**, limites de débit, crédit obligatoire. | Oui (APIv2 : recherche, pré-écoutes MP3 sans OAuth, téléchargement original avec OAuth2) | **Auto**, avec filtre par licence (CC0 et CC-BY par défaut) |
| **Internet Archive** (archive.org) | Collections audio publiques, enregistrements historiques, packs déposés | Très vaste, qualité variable | Licence au cas par cas, souvent inconnue | Oui (recherche et métadonnées) | **Assisté** ; statut « droits à vérifier » par défaut |
| **Wikimedia Commons** | Instruments, enregistrements, domaine public | Dizaines de milliers de fichiers audio | Licences libres indiquées fichier par fichier | Oui | **Auto** pour les licences libres |
| **Openverse** (WordPress) | Moteur agrégeant des contenus sous licences libres, dont Freesound et Jamendo | Variable | Licence par contenu | Oui | Plan B / complément |
| **BBC Sound Effects** | Archives de bruitages de la BBC | Plus de 33 000 fichiers | Licence RemArc : usage personnel, éducatif, recherche uniquement ; **pas d'usage dans de la musique commercialisée** ; licence commerciale payante | Non officielle | **Assisté**, marqué « non commercial » |

### 3.2 Grands packs gratuits de FX et sound design

| Source | Contenu | Volume | Licence | Intégration |
|---|---|---|---|---|
| **Sonniss GameAudioGDC Bundle** (sonniss.com, chaque année depuis 2015) | FX professionnels : impacts, whooshes, ambiances, mécanique, sci-fi | Plus de 7 Go en 2026, plusieurs centaines de Go cumulés sur toutes les éditions | Libre de droits, usage commercial autorisé, sans crédit | **Assisté** (téléchargement direct) |
| **99Sounds** | FX, textures, drones, cinématique | Des dizaines de packs | Libre de droits (à vérifier pack par pack) | Assisté |
| **Bedroom Producers Blog** | Annuaire de packs gratuits (un des plus complets) | Des centaines de packs référencés | Variable | Référence + veille |
| **Cymatics, Black Octopus, Ghosthack, Production Music Live** (packs gratuits) | Packs orientés EDM, techno, FX de transition | Variable | Libres de droits contre adresse e-mail (à vérifier) | Assisté |
| **Looperman** | Boucles et acapellas communautaires | Plus de 200 000 boucles | Gratuit, usage autorisé avec conditions propres au site (à vérifier) | Assisté |
| **Samplephonics, Loopmasters, Splice, ADSR Sounds** (gratuits ponctuels) | Packs de démonstration | Variable | Selon pack | Assisté |
| **Echo Sound Works, Zapsplat, Pixabay Sound Effects** | FX génériques | Dizaines de milliers | Licences propres, souvent gratuites avec conditions (à vérifier) | Assisté |

### 3.3 Instruments jouables (SF2, SFZ, DecentSampler)

| Source | Contenu | Format | Licence | Intégration |
|---|---|---|---|---|
| **Versilian Studios — VSCO 2 CE, VCSL** | Orchestre de chambre, percussions, instruments variés | SFZ, WAV | CC0 (domaine public) | **Auto** (dépôts GitHub publics) |
| **Sonatina Symphonic Orchestra** | Orchestre complet | SFZ | CC Sampling Plus (à vérifier) | Auto |
| **Salamander Grand Piano** | Piano Yamaha C5 multi-vélocités | SFZ | CC-BY 3.0 | Auto |
| **sfzinstruments.github.io** (SFZTools) | Pianos, batteries, guitares, instruments divers | SFZ | Licences libres, par instrument | **Auto** |
| **Musical Artifacts** (musical-artifacts.com) | Base communautaire de SoundFonts et SFZ | SF2, SFZ | Licence indiquée par fichier | Auto/assisté |
| **Philharmonia Orchestra Sound Samples** | Notes isolées de tout l'orchestre, guitares, percussions | MP3/WAV | Gratuit, commercial autorisé dans une œuvre, **interdit de redistribuer en l'état** | Assisté |
| **University of Iowa Electronic Music Studios (MIS)** | Instruments d'orchestre, notes isolées, enregistrements de référence | AIFF/WAV | Libre, sans restriction (à vérifier) | Assisté |
| **Pianobook** (Christian Henson) | Des milliers d'instruments originaux, souvent atypiques | DecentSampler, Kontakt, SFZ | Gratuit, licence propre (à vérifier) | Assisté (DecentSampler lisible après développement) |
| **Spitfire LABS** | Instruments de grande qualité | Lecteur LABS propriétaire | Gratuit, **non lisible hors de leur lecteur** | Référence |
| **FluidR3, GeneralUser GS, MuseScore General** | SoundFonts General MIDI complètes | SF2/SF3 | MIT / libres | **Auto** |
| **Polyphone (soundfonts)** | Annuaire de SoundFonts | SF2 | Variable | Référence |
| **awesome-soundfonts (GitHub)** | Liste communautaire de SoundFonts | SF2 | Variable | Référence + veille |

### 3.4 Synthétiseurs, machines et électronique

| Source | Contenu | Licence | Intégration |
|---|---|---|---|
| **Samples from Mars** (offres gratuites ponctuelles) | Machines analogiques classiques échantillonnées | Libres de droits (à vérifier) | Assisté |
| **Goldbaby** (packs gratuits) | Boîtes à rythmes, synthés vintage | Libres de droits (à vérifier) | Assisté |
| **SampleSwap** | Batteries, synthés, boucles | Gratuit, licence communautaire | Assisté |
| **Synthèse intégrée** | Basses acid, reese, sub drops, risers, bruits : générés par l'application quand c'est réellement utile (paramètres sauvegardés, rendu WAV) | Propriété de l'utilisateur | Plus tard |

### 3.5 Ressources payantes et commerciales (référencées)

Splice (abonnement, plus d'un million de sons), Loopmasters/Loopcloud, ADSR Sounds, Native Instruments, Spitfire Audio, Black Octopus, Production Master, Industrial Strength (hard techno), Riemann Kollektion (techno), Toolroom, Function Loops, Boom Library (FX cinématiques), Soundiron, Heavyocity. Aucune ne propose d'API publique d'import. Elles seront cataloguées (contenu, prix, lien), et tout pack que tu achètes s'importe comme une banque personnelle, licence « achetée — usage commercial selon contrat ».

### 3.6 Prochaines étapes de recherche

Ce premier inventaire couvre environ cinquante sources représentatives. La recherche continue pendant le développement et alimente un catalogue structuré (`sources/catalogue.yaml`) que l'application lit directement, avec pour chaque source : nom, adresse, types de sons, volume, formats, accès, pré-écoute, API, limites, licence et date de vérification. Pistes en cours : archives universitaires (CCRMA Stanford, IRCAM Forum, MTG), collections de musées d'instruments, communautés KVR et Gearspace, dépôts GitHub de banques libres, packs de genre (hard techno, industrial, psytrance).

---

## 4. Synthèse : ce qui est faisable

| Fonctionnalité | Faisabilité | Commentaire |
|---|---|---|
| Interface, bibliothèque, import de dossiers, base SQLite | Immédiate | |
| Lecture et comparaison de samples et FX, forme d'onde | Immédiate | |
| Clavier d'ordinateur et MIDI USB | Immédiate | |
| Instruments SF2 | Immédiate | FluidSynth |
| Instruments SFZ | Travail supplémentaire | Liaison sfizz à écrire |
| Instruments DecentSampler | Travail supplémentaire | Lecteur à écrire |
| Recherche texte, synonymes, français et anglais | Immédiate | Dictionnaire de synonymes à constituer |
| Recherche en langage naturel | Immédiate | CLAP en local ; les requêtes en français seront traduites localement vers les termes anglais compris par CLAP |
| Curseurs subjectifs 1-10 avec incertitude | Travail supplémentaire | Calibrage à affiner avec tes retours |
| Détection de la fonction des FX | Immédiate à moyenne | Fiable pour risers, impacts, downlifters ; plus difficile pour les transitions complexes |
| Recherche par similarité (import d'un WAV/MP3) | Immédiate une fois CLAP en place | Prévue dès la conception |
| Glisser-déposer vers FL Studio, export WAV | Immédiate | |
| Installateur et mise à jour automatique | Immédiate | Velopack + GitHub Actions |
| Instruments Kontakt, Spitfire LABS, formats propriétaires | Trop complexe / interdit | Référencés uniquement ; export WAV depuis FL Studio comme alternative |
| Aspiration de sites sans API ni autorisation | Exclu | Contraire aux conditions des sites |
| Modèle IA « maison » entraîné sur ta bibliothèque | Coûteux | Remplacé par le recalibrage à partir de tes corrections |

**Coût total : 0 €.** Toutes les briques retenues sont gratuites et open source. Seuls les packs commerciaux que tu choisirais d'acheter auraient un coût.

---

## Sources consultées

- Freesound, conditions d'utilisation de l'API : https://freesound.org/docs/api/terms_of_use.html
- Velopack (Python) : https://pypi.org/project/velopack/ et https://docs.velopack.io/reference/py/UpdateManager
- Modèle CLAP au format ONNX : https://huggingface.co/ConceptualMachines/magda-sample-tagger
- LAION-Audio-XL / CLAP2 : https://arxiv.org/pdf/2611.11592
- M2D-CLAP : https://arxiv.org/html/2503.22104v2
- sfizz : https://github.com/sfztools/sfizz ; lecteurs SFZ : https://sfzformat.com/software/players
- pyfluidsynth : https://github.com/nwhitehead/pyfluidsynth
- Versilian Studios : https://versilian-studios.com/
- Philharmonia : https://philharmonia.co.uk/audio-sound-samples/
- Sonniss GDC 2026 : https://bedroomproducersblog.com/2026/03/16/sonniss-gdc-2026-bundle/
- BBC Sound Effects : https://mixmag.net/read/bbc-sound-effect-archive-free-audio-samples-news
- Modèles Essentia : https://essentia.upf.edu/models.html
- awesome-soundfonts : https://github.com/adius/awesome-soundfonts
