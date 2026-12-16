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
| 2. Trois concepts d'interface | En attente du choix |
| 3. Architecture | [docs/03-architecture.md](docs/03-architecture.md) |
| 4. Développement par modules | Socle + mise à jour automatique en place |

## Pour les développeurs

```bash
python -m pip install -e ".[dev]"
python -m sonotheque        # lancer depuis les sources
python -m pytest            # tests
```

Publier une version : pousser un tag `vX.Y.Z`. GitHub Actions construit l'exécutable (PyInstaller), crée l'installateur et les paquets de mise à jour (Velopack) et les publie dans les Releases.
