"""Point d'entrée de l'application.

Velopack doit s'exécuter avant toute autre chose : il gère les étapes
d'installation, de désinstallation et l'application des mises à jour
téléchargées au démarrage.
"""

import sys


def main() -> int:
    try:
        import velopack

        velopack.App().run()
    except ImportError:
        pass  # Exécution depuis les sources sans Velopack installé.

    from sonotheque.app import run

    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
