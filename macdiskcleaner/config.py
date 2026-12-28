"""Réglages, lus une seule fois au démarrage (variables d'environnement MDC_*)."""

import os
import sys
from pathlib import Path

EST_MAC = sys.platform == "darwin"
MAISON = os.path.realpath(str(Path.home()))


def _oui(nom):
    return os.environ.get(nom, "").strip().lower() in ("1", "oui", "true", "yes")


class Config:
    def __init__(self):
        self.adresse = os.environ.get("MDC_ADRESSE", "127.0.0.1")
        self.port = int(os.environ.get("MDC_PORT", "8765"))
        # Noms acceptés en plus de localhost (serveur derrière un nom de domaine local).
        self.hotes = {h.strip().lower() for h in os.environ.get("MDC_HOTES", "").split(",") if h.strip()}
        self.cle = os.environ.get("MDC_CLE", "").strip()
        self.https = _oui("MDC_HTTPS")
        # L'analyse ne sort jamais de ce dossier.
        self.racine = os.path.realpath(os.environ.get("MDC_RACINE", "/"))
        # Hors macOS, l'outil n'efface jamais rien.
        self.lecture_seule = not EST_MAC or _oui("MDC_LECTURE_SEULE")
        self.donnees = Path(os.environ.get("MDC_DONNEES") or self._donnees_par_defaut())

    @staticmethod
    def _donnees_par_defaut():
        if EST_MAC:
            return Path(MAISON) / "Library" / "Application Support" / "MacDiskCleaner"
        return Path(os.environ.get("XDG_STATE_HOME", os.path.join(MAISON, ".local", "state"))) / "macdiskcleaner"

    def dossier_donnees(self):
        """Dossier privé : l'historique contient des noms de dossiers personnels."""
        self.donnees.mkdir(parents=True, exist_ok=True, mode=0o700)
        return self.donnees
