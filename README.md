# Sonothèque

Application Windows autonome de recherche intelligente de sons, d'instruments et de FX, pensée pour FL Studio (sans plugin, FL Studio n'a pas besoin d'être ouvert).

## Installation

Télécharge et lance **[Sonotheque-win-Setup.exe](https://github.com/quentin292/sonotheque/releases/latest/download/Sonotheque-win-Setup.exe)**. L'installation se fait en un clic, sans droits administrateur.

## Mises à jour automatiques

Une fois installée, l'application vérifie seule, à chaque démarrage, si une nouvelle version existe. Elle la télécharge en arrière-plan (seule la différence est téléchargée) et l'installe au démarrage suivant, ou immédiatement avec le bouton « Redémarrer pour mettre à jour ». Il n'y a plus besoin de revenir sur GitHub.

Tes données (bibliothèque, favoris, réglages) sont stockées dans `%LOCALAPPDATA%\SonothequeData` et ne sont jamais touchées par une mise à jour.

## État du projet

| Étape | État |
|---|---|
| 1. Recherche et faisabilité | Terminée : [docs/01-recherche-faisabilite.md](docs/01-recherche-faisabilite.md) |
| 2. Trois concepts d'interface | Concept C « Atelier » choisi, constructeur de recherche à droite |
| 3. Architecture | [docs/03-architecture.md](docs/03-architecture.md) |
| 4. Développement par modules | Version 0.2 : import de dossiers, première analyse audio, recherche par critères, favoris, collections, recherches enregistrées, pré-écoute. Version 0.3 : banques de sons intégrées. Version 0.4 : reconnaissance automatique des sons (IA), 15 familles et 50 sous-catégories, clavier PC, retrait des sons. Version 0.5 : instruments SF2/SFZ, export, sons similaires, catégories modifiables, clavier MIDI, forme d'onde |

## Utilisation (version 0.5)

1. **Ajouter un dossier…** : importe tes sons (WAV, AIFF, FLAC, OGG, MP3). Le type (riser, basse, impact…), le genre et le tempo sont déduits du nom et des dossiers ; une première analyse audio estime la brillance, l'énergie, la puissance, l'agressivité et l'évolution (montée, descente, impact).
2. **Construire ma recherche** (à droite) : types de son, ambiances, curseurs de 1 à 10 (chacun « Neutre » tant que tu ne l'actives pas), genres, filtres techniques. Choisir un type FX fait apparaître les critères propres aux FX. Les résultats se mettent à jour à chaque clic.
3. **Critères actifs** : visibles au-dessus des résultats ; ✕ pour en retirer un. **Réinitialiser** remet tout à zéro.
4. **Enregistrer cette recherche** / **Mes recherches** : charger, remplacer, renommer, supprimer.
5. **Favoris** : étoile sur chaque résultat ; clic droit pour plusieurs sons à la fois. **Collections** : « ＋ » dans la colonne de gauche, clic droit sur un résultat pour l'y ajouter. Un son peut être dans plusieurs collections.
6. **Écouter** : clic sur ▶, double-clic ou barre d'espace. **Glisser** un résultat vers FL Studio pour l'utiliser.
7. **Catégories** : 15 familles (Basses, Percussions, FX…) et 50 sous-catégories (808, Sub-basses, Kicks, Hi-hats, Risers…). Un son peut appartenir à plusieurs catégories. Elles viennent d'abord du nom du fichier et du dossier, puis de la **reconnaissance automatique** (modèle d'IA CLAP de LAION, licence BSD, environ 110 Mo téléchargés une seule fois, analyse en arrière-plan). L'inspecteur indique l'origine de chaque catégorie et le taux de confiance de l'IA. Désactivable dans Outils.
8. **Clavier PC** (en bas) : active « ⌨ Clavier PC » et le son sélectionné devient un instrument. Comme dans FL Studio : A Z E R T Y U = Do Ré Mi Fa Sol La Si, É " ( - È = dièses, W X C V B N = octave du dessous, Page précédente / suivante = changer d'octave. La note d'origine du son est détectée pour qu'il joue juste.
9. **Retirer un son** : la croix ✕ au bout de chaque ligne (ou clic droit) le retire de la bibliothèque. Il reste dans « Sons retirés » d'où ↺ le restaure, et il n'est pas réimporté. « Supprimer le fichier » l'envoie à la Corbeille de Windows.
10. **Instruments SF2 et SFZ** : importés comme les sons (un SFZ apparaît une seule fois, pas ses centaines d'échantillons). Au clavier PC ou MIDI, chaque note joue le bon échantillon. Pour une SoundFont qui contient plusieurs sons, une liste permet de choisir. L'écoute ▶ joue une note de l'instrument.
11. **Exporter l'instrument…** (inspecteur ou clic droit) : copie le son, la SoundFont, ou le SFZ avec tous ses échantillons dans le dossier de ton choix, prêt pour FL Studio (Sampler, Fruity SoundFont Player, DirectWave). Aucun fichier existant n'est remplacé.
12. **≈ Sons similaires** : affiche les sons qui ressemblent à celui sélectionné, du plus proche au moins proche (d'après l'écoute de l'IA, ou les caractéristiques si l'analyse n'est pas finie). Les critères actifs filtrent aussi cette liste.
13. **Modifier les catégories…** : coche les bonnes catégories ; ton choix l'emporte sur le nom du fichier et sur l'IA. « Classement automatique » annule ton choix.
14. **Clavier MIDI USB** : choisis-le dans la liste « MIDI » en bas. Il est libéré dès que tu passes sur FL Studio et repris quand tu reviens.
15. **Forme d'onde** dans l'inspecteur, avec la tête de lecture ; un clic dessus lance l'écoute.

## Banques de sons intégrées

Au premier lancement, l'application télécharge seule, en arrière-plan, une grande bibliothèque de sons, puis la trie, l'analyse et l'ajoute à la recherche. Tu peux utiliser l'application pendant ce temps : chaque banque apparaît dès qu'elle est prête. Si la connexion coupe, le téléchargement reprend là où il s'était arrêté. **Fichier › Banques de sons…** montre l'état de chaque banque, permet d'en activer, d'en désactiver ou d'en supprimer, de saisir ta clé Freesound et d'ouvrir leur dossier (`%LOCALAPPDATA%\SonothequeData\banques`).

**Tri** : une banque d'instrument contient chaque note, à plusieurs nuances, avec plusieurs prises et plusieurs micros. Ces fichiers restent sur le disque (ils servent à jouer l'instrument), mais la bibliothèque ne montre qu'**un son par instrument et par articulation** (note centrale, nuance moyenne-forte, première prise), l'instrument SF2/SFZ lui-même, et pour les batteries multi-micros un son par élément du kit où les micros sont mélangés. Les boucles, phrases et bruits de relâchement sont écartés. Par exemple, VS Chamber Orchestra passe de 3 174 fichiers à moins de 300 sons, et le piano Salamander de 641 à 1. Pour les batteries SFZ (Frankensnare, Big Rusty Drums, Swirly Drums…), chaque élément du kit (kick, caisse claire, toms, cymbales) est rendu en un WAV prêt à glisser dans FL Studio.

**Qualité** : moins de sons, mais de meilleurs. Chaque son passe un contrôle (souffle, saturation, son étouffé ou sans aigus, silence au début, niveau trop faible, format pauvre : 8 bits, moins de 22 kHz, MP3) : les défauts graves l'écartent, les autres baissent sa note. Ensuite, dans chaque thème (FX, percussions, basses, synthés, claviers, orchestre, guitares, voix, ambiances), on garde au plus 150 sons : les mieux notés d'abord, sans doublon (un son trop proche d'un autre déjà gardé est retiré), en variant les banques. Les banques jugées trop faibles (Splendid Grand Piano, GeneralUser GS, Ethan Winer Collection) ont été retirées du catalogue et sont supprimées de ton disque à la mise à jour.

Chaque banque est téléchargée depuis sa source d'origine (elle n'est pas rehébergée) et chaque son garde sa provenance et sa licence. Les banques libres (CC0, CC BY, domaine public) sont activées d'office. Les banques **« usage perso »** (Sonniss GDC) sont téléchargées directement sur ton PC depuis sonniss.com : tu peux utiliser leurs sons dans tes projets, mais pas les redistribuer. Les années 2026 et 2024 sont activées d'office, les autres (environ 180 Go) s'activent dans la fenêtre des banques. **Freesound** demande une clé gratuite liée à ton compte (le bouton « Clé Freesound… » ouvre la page et explique les étapes) ; seuls les sons CC0, sans boucles, sont pris.

| Banque | Contenu | Licence | Taille | Activée d'office |
|---|---|---|---|---|
| Sonothèque FX & Techno | 235 sons créés par l'application, tous différents et de moins de 10 s, notes mélodiques sur Do : risers, downlifters, impacts, sub drops, reverse cymbals, whooshes, sweeps, lasers, glitches, tape stops, drones, braams, ambiances, kicks techno et hard techno, claps, hats, percussions, basses (acid, reese, 808, sub, wobble, FM), leads, plucks, stabs, pads, claviers. | CC0 1.0 (domaine public) | 180 Mo | oui |
| Versilian Community Sample Library (VCSL) | Grande collection d'instruments : percussions du monde, claviers, cordes, vents, bruitages, instruments rares. | CC0 1.0 (domaine public) | 4.0 Go | oui |
| VS Chamber Orchestra 2 CE | Orchestre de chambre : cordes, bois, cuivres, percussions et claviers, plusieurs articulations. | CC0 1.0 (domaine public) | 2.3 Go | oui |
| Salamander Grand Piano | Piano à queue Yamaha C5, 16 couches de vélocité. | CC BY 3.0 | 400 Mo | oui |
| Headroom Piano | Piano droit intimiste. | CC BY 4.0 | 156 Mo | oui |
| Greg Sullivan E-Pianos | Pianos électriques (Rhodes, Wurlitzer). | CC BY 3.0 | 22 Mo | oui |
| DRS Kit (DrumGizmo) | Batterie acoustique complète, multi-micros. | CC BY 4.0 | 754 Mo | oui |
| Muldjord Kit (DrumGizmo) | Batterie acoustique, multi-micros. | CC BY 4.0 | 347 Mo | oui |
| Sam's Sonor | Batterie Sonor. | CC BY-SA 4.0 | 200 Mo | oui |
| Dim Cabasa | Cabasa (percussion). | CC BY 4.0 | 12 Mo | oui |
| Ixox Flute | Flûte. | CC BY 4.0 | 11 Mo | oui |
| MTG Solo Sax | Saxophone solo (Music Technology Group, Barcelone). | CC BY 4.0 | 110 Mo | oui |
| G-Town Church Sampling Project | Orgue d'église, cloches, percussions et instruments enregistrés dans une église. | CC Sampling Plus 1.0 | 750 Mo | oui |
| Kay 5-String Banjo | Banjo 5 cordes. | GPL 3.0 ou ultérieure | 425 Mo | oui |
| Fashionbass | Basse électrique type Jazz Bass. | CC0 1.0 (domaine public) | 302 Mo | oui |
| Growlybass | Basse Squier Jazz Bass au son grognant. | CC0 1.0 (domaine public) | 160 Mo | oui |
| Black And Blue Basses | Deux basses 5 cordes. | CC0 1.0 (domaine public) | 962 Mo | oui |
| Pastabass | Squier Bass VI. | CC0 1.0 (domaine public) | 301 Mo | oui |
| Swagbass | Basse électrique. | CC0 1.0 (domaine public) | 138 Mo | oui |
| Sneakybass | Contrebasse jouée doucement. | CC0 1.0 (domaine public) | 325 Mo | oui |
| War Tuba | Tuba (cuivre grave). | CC0 1.0 (domaine public) | 104 Mo | oui |
| Gogodze Phu Vol II | Percussions et objets frappés. | CC0 1.0 (domaine public) | 133 Mo | oui |
| Horse Pulse | Instrument folk percussif et texturé. | CC0 1.0 (domaine public) | 141 Mo | oui |
| Black And Green Guitars | Deux guitares électriques. | CC0 1.0 (domaine public) | 460 Mo | oui |
| ganjo | Banjo-guitare. | CC0 1.0 (domaine public) | 23 Mo | oui |
| Caveman Cosmonaut | Synthé analogique construit à partir d'un orgue à transistors Unitra. | CC0 1.0 (domaine public) | 110 Mo | oui |
| Emilyguitar | Guitare électrique. | CC0 1.0 (domaine public) | 125 Mo | oui |
| Shinyguitar | Guitares acoustique et électrique. | CC0 1.0 (domaine public) | 450 Mo | oui |
| Bear Sax | Saxophone ténor, solo et effets. | CC0 1.0 (domaine public) | 300 Mo | oui |
| Weresax | Saxophone alto. | CC0 1.0 (domaine public) | 195 Mo | oui |
| Squidpipes | Cornemuse. | CC0 1.0 (domaine public) | 55 Mo | oui |
| Meatbass | Contrebasse, à l'archet et pizzicato. | CC0 1.0 (domaine public) | 290 Mo | oui |
| String Cyborgs | Violons et alto électriques. | CC0 1.0 (domaine public) | 75 Mo | oui |
| Scarypiano | Piano droit au caractère marqué. | CC0 1.0 (domaine public) | 560 Mo | oui |
| Frankensnare | Une trentaine de caisses claires, de la petite à l'énorme. | CC0 1.0 (domaine public) | 460 Mo | oui |
| Big Rusty Drums | Énorme batterie polonaise des années 1980. | CC0 1.0 (domaine public) | 770 Mo | oui |
| Swirly Drums | Batterie punk/indie aux balais et percussions (cajón, djembé, bongos, darbouka). | CC0 1.0 (domaine public) | 1.8 Go | oui |
| Maestro Concert Grand | Piano de concert Yamaha CF-3, cinq nuances. | Usage perso — Gratuite, usage personnel (© Mats Helgesson) | 270 Mo | oui |
| Terkelsen's Marimba | Marimba multi-nuances. | Usage perso — Gratuite (offerte par l'auteur) | 50 Mo | oui |
| Sonniss GDC 2026 | Bundle GDC 2026 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 7.5 Go | oui |
| Sonniss GDC 2024 | Bundle GDC 2024 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 23.5 Go | oui |
| Sonniss GDC 2021-2023 | Bundle GDC 2021-2023 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 38.7 Go | à activer |
| Sonniss GDC 2020 | Bundle GDC 2020 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 48.2 Go | à activer |
| Sonniss GDC 2019 | Bundle GDC 2019 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 26.2 Go | à activer |
| Sonniss GDC 2018 | Bundle GDC 2018 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 29.3 Go | à activer |
| Sonniss GDC 2017 | Bundle GDC 2017 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 19.2 Go | à activer |
| Sonniss GDC 2016 | Bundle GDC 2016 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 12.9 Go | à activer |
| Sonniss GDC 2015 | Bundle GDC 2015 de Sonniss : FX professionnels (impacts, whooshes, ambiances, mécanique, science-fiction, foley…). Téléchargé directement depuis sonniss.com. | Usage perso — Licence Sonniss GDC : libre de droits dans tes propres projets, redistribution des sons interdite | 9.0 Go | à activer |
| Freesound CC0 | Sélection de sons CC0 de Freesound (FX, percussions, synthés, instruments), sans boucles. Demande ta clé Freesound gratuite. Extraits compressés (MP3) : désactivée par défaut, la qualité est en dessous des autres banques. | CC0 1.0 (domaine public) | 150 Mo | avec une clé |

## Pour les développeurs

```bash
python -m pip install -e ".[dev]"
python -m sonotheque        # lancer depuis les sources
python -m pytest            # tests
```

Publier une version : pousser un tag `vX.Y.Z`. GitHub Actions construit l'exécutable (PyInstaller), crée l'installateur et les paquets de mise à jour (Velopack) et les publie dans les Releases.
