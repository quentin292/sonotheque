# Sonothèque — Étape 3 : architecture technique

_Version 1 — 16 décembre 2026. Les choix sont justifiés dans [01-recherche-faisabilite.md](01-recherche-faisabilite.md)._

## Vue d'ensemble

```
┌──────────────────────────── Interface (PySide6 / Qt 6) ────────────────────────────┐
│ Recherche · Filtres · Résultats · Détails · Lecteur FX · Clavier · Réglages        │
└──────────┬───────────────────┬──────────────────┬───────────────────┬──────────────┘
           │                   │                  │                   │
   ┌───────▼───────┐  ┌────────▼────────┐  ┌──────▼──────┐   ┌────────▼────────┐
   │ Moteur de     │  │ Bibliothèque    │  │ Moteur audio │   │ Entrées de jeu  │
   │ recherche     │  │ (import, index, │  │ (sounddevice,│   │ (clavier PC,    │
   │ (texte + IA + │  │  fichiers       │  │  FluidSynth, │   │  python-rtmidi) │
   │  filtres)     │  │  manquants)     │  │  sfizz)      │   └─────────────────┘
   └───────┬───────┘  └────────┬────────┘  └──────┬───────┘
           │                   │                  │
   ┌───────▼───────────────────▼──────┐   ┌───────▼───────┐
   │ Base SQLite (FTS5 + sqlite-vec)  │   │ Export WAV /  │
   └───────▲──────────────────────────┘   │ glisser-dépo. │
           │                              └───────────────┘
   ┌───────┴──────────────────────────┐
   │ Analyse en arrière-plan          │
   │ (descripteurs DSP + CLAP ONNX)   │
   └──────────────────────────────────┘
```

Chaque bloc est un module Python indépendant, testé séparément, qui communique avec les autres par des interfaces simples. L'interface n'appelle jamais directement la base ou l'audio : elle passe par des « services », ce qui permet de remplacer un bloc (par exemple le moteur audio en C++) sans toucher au reste.

## Composants

| Domaine | Choix | Raison principale |
|---|---|---|
| Langage | Python 3.12 | Rapidité de développement, écosystème audio et IA |
| Interface | PySide6 (Qt 6), thème sombre sobre | Native, fluide, glisser-déposer Windows réel, LGPL |
| Sortie audio | sounddevice (PortAudio, WASAPI) | Choix du périphérique, faible latence |
| Lecture de fichiers | soundfile (libsndfile) + décodage MP3 | WAV, AIFF, FLAC, OGG, MP3 |
| Instruments SF2 | FluidSynth | Moteur de référence, rendu en C |
| Instruments SFZ | sfizz (API C via ctypes) | Moteur SFZ libre le plus complet |
| Instruments DecentSampler | Lecteur maison | Format XML simple, très répandu en gratuit |
| MIDI | python-rtmidi | Claviers USB, vélocité, sustain |
| Base de données | SQLite + FTS5 + sqlite-vec | Un seul fichier, recherche instantanée, sauvegarde par simple copie |
| Analyse | NumPy, librosa | Descripteurs objectifs |
| IA | CLAP en ONNX Runtime (CPU) | Texte libre et similarité audio avec un seul modèle, local, gratuit |
| Empaquetage | PyInstaller | Exécutable Windows autonome |
| Installation et mises à jour | Velopack + GitHub Releases | Installateur en un clic, mises à jour différentielles automatiques |
| Construction | GitHub Actions (Windows) | Chaque tag `vX.Y.Z` publie une version |

## Moteur audio

- Un seul flux de sortie ouvert sur le périphérique choisi ; un mixeur combine les voix (samples, instruments, métronome éventuel).
- Les samples ne sont **jamais tous chargés en mémoire** : lecture en continu depuis le disque pour les fichiers longs, petit cache des derniers sons écoutés (taille plafonnée, par exemple 256 Mo).
- Les instruments (FluidSynth, sfizz) rendent leurs blocs audio en C ; Python ne fait que transmettre les notes.
- Enregistrement : tout ce qui sort du moteur peut être capturé et exporté en WAV 24 bits (note, phrase, séquence).

## Bibliothèque et fichiers

- **Sources de banques** : un ou plusieurs dossiers sur un ou plusieurs disques. L'import parcourt le dossier, détecte les formats (WAV, AIFF, FLAC, MP3, OGG, SF2, SFZ, dspreset) et lit les licences présentes (fichiers LICENSE, README, métadonnées).
- **Identité d'un fichier** : empreinte rapide du contenu (début + fin + taille). Un fichier déplacé ou renommé est retrouvé ; un disque débranché marque ses sons « hors ligne » sans les effacer.
- **Provenance** : chaque son est rattaché à une banque, elle-même rattachée à une source du catalogue (`sources/catalogue.yaml`) avec sa licence et son statut : _libre (CC0)_, _crédit obligatoire_, _non commercial_, _acheté_, _droits non vérifiés_.
- **Sauvegarde** : la base et les favoris sont copiés vers le disque de ton choix (manuel ou automatique), et restaurables.

## Moteur de recherche

Le score d'un son pour une requête combine plusieurs signaux :

1. **Texte** (FTS5) : nom, tags, catégorie, banque, synonymes français/anglais (« montée » = riser = uplifter).
2. **Sens** (CLAP) : proximité entre la phrase tapée et l'empreinte audio. La requête est découpée et traduite localement vers le vocabulaire anglais compris par CLAP.
3. **Filtres** : catégorie, genres, filtres techniques (durée, tonalité, tempo, fonction du FX) appliqués comme conditions.
4. **Curseurs subjectifs 1-10** : chaque curseur actif favorise les sons proches de la valeur demandée, pondéré par la confiance de l'estimation. Un curseur neutre n'a aucun effet.

L'indicateur de pertinence affiché est le score combiné, normalisé de 0 à 100 %.

La **recherche par similarité** utilise la même empreinte CLAP, complétée par les descripteurs DSP : on analyse le fichier importé et on cherche ses plus proches voisins dans sqlite-vec, puis on applique les filtres habituels.

## Analyse en arrière-plan

- File d'attente persistante : l'analyse reprend là où elle s'est arrêtée.
- Basse priorité, nombre de cœurs réglable, pause automatique pendant la lecture si besoin.
- Deux niveaux : _rapide_ (descripteurs, quelques millisecondes par fichier) puis _IA_ (CLAP), désactivable.
- Les résultats sont versionnés : changer de modèle IA (CLAP2 par exemple) relance seulement l'étape concernée.

## Organisation du dépôt

```
src/sonotheque/
  app.py            fenêtre principale
  updater.py        mises à jour automatiques (Velopack)
  paths.py          emplacements des données utilisateur
  library/          import, index, fichiers manquants, sauvegarde      (à venir)
  audio/            moteur audio, FluidSynth, sfizz, export           (à venir)
  midi/             clavier PC et MIDI USB                            (à venir)
  search/           texte, synonymes, filtres, score                  (à venir)
  analysis/         descripteurs DSP, CLAP, fonction des FX           (à venir)
  ui/               composants d'interface                            (à venir)
sources/catalogue.yaml   catalogue des sources de sons                (à venir)
docs/                    documentation
packaging/               fichiers de construction
.github/workflows/       tests et publication automatique
```

## Données de l'utilisateur

Stockées dans `%LOCALAPPDATA%\SonothequeData` : base `library.db`, favoris, réglages, cache, journaux. Rien n'est stocké dans le dossier d'installation, ce qui protège tout lors des mises à jour.

## Mises à jour automatiques

1. Je publie une version en poussant un tag `vX.Y.Z` sur GitHub.
2. GitHub Actions construit l'exécutable sur Windows, lance les tests, crée l'installateur `Sonotheque-win-Setup.exe`, le paquet complet et le paquet différentiel, et les publie dans les Releases.
3. Au démarrage, l'application vérifie en arrière-plan, télécharge la nouvelle version en silence, puis l'installe au démarrage suivant (ou tout de suite via « Redémarrer pour mettre à jour »).
4. En cas d'absence de connexion, l'application fonctionne normalement et réessaiera plus tard.
