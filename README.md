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
| 4. Développement par modules | Version 0.2 : import de dossiers, première analyse audio, recherche par critères, favoris, collections, recherches enregistrées, pré-écoute |

## Utilisation (version 0.2)

1. **Ajouter un dossier…** : importe tes sons (WAV, AIFF, FLAC, OGG, MP3). Le type (riser, basse, impact…), le genre et le tempo sont déduits du nom et des dossiers ; une première analyse audio estime la brillance, l'énergie, la puissance, l'agressivité et l'évolution (montée, descente, impact).
2. **Construire ma recherche** (à droite) : types de son, ambiances, curseurs de 1 à 10 (chacun « Neutre » tant que tu ne l'actives pas), genres, filtres techniques. Choisir un type FX fait apparaître les critères propres aux FX. Les résultats se mettent à jour à chaque clic.
3. **Critères actifs** : visibles au-dessus des résultats ; ✕ pour en retirer un. **Réinitialiser** remet tout à zéro.
4. **Enregistrer cette recherche** / **Mes recherches** : charger, remplacer, renommer, supprimer.
5. **Favoris** : étoile sur chaque résultat ; clic droit pour plusieurs sons à la fois. **Collections** : « ＋ » dans la colonne de gauche, clic droit sur un résultat pour l'y ajouter. Un son peut être dans plusieurs collections.
6. **Écouter** : clic sur ▶, double-clic ou barre d'espace. **Glisser** un résultat vers FL Studio pour l'utiliser.

## Pour les développeurs

```bash
python -m pip install -e ".[dev]"
python -m sonotheque        # lancer depuis les sources
python -m pytest            # tests
```

Publier une version : pousser un tag `vX.Y.Z`. GitHub Actions construit l'exécutable (PyInstaller), crée l'installateur et les paquets de mise à jour (Velopack) et les publie dans les Releases.
