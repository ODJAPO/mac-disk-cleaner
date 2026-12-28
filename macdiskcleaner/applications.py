"""Applications installées : taille, dernière ouverture, données associées (macOS)."""

import os
import subprocess
from datetime import datetime, timezone

from .analyse import mesurer
from .config import MAISON
from .protections import identifiant_appli

DOSSIERS = ("/Applications", os.path.join(MAISON, "Applications"))
DONNEES = ("Application Support", "Caches", "Containers", "Logs", "HTTPStorages", "WebKit")


def _applis():
    for dossier in DOSSIERS:
        try:
            noms = sorted(os.listdir(dossier))
        except OSError:
            continue
        for nom in noms:
            chemin = os.path.join(dossier, nom)
            if os.path.islink(chemin):
                continue
            if nom.endswith(".app"):
                yield chemin
            elif os.path.isdir(chemin):  # « Adobe Photoshop 2026/… », « Utilitaires/… »
                try:
                    for sous in sorted(os.listdir(chemin)):
                        p = os.path.join(chemin, sous)
                        if sous.endswith(".app") and not os.path.islink(p):
                            yield p
                except OSError:
                    continue


def derniere_ouverture(chemin):
    try:
        r = subprocess.run(["/usr/bin/mdls", "-raw", "-name", "kMDItemLastUsedDate", chemin],
                           capture_output=True, text=True, timeout=10)
        d = datetime.strptime(r.stdout.strip(), "%Y-%m-%d %H:%M:%S %z")
        return d.astimezone(timezone.utc).timestamp()
    except Exception:
        return None


def donnees_associees(chemin, identifiant, maison=MAISON):
    """Dossiers laissés dans la bibliothèque. Affichés pour information, jamais supprimés par l'outil."""
    nom = os.path.basename(chemin)[:-4]
    trouves = []
    for zone in DONNEES:
        for candidat in dict.fromkeys(n for n in (identifiant, nom) if n):
            p = os.path.join(maison, "Library", zone, candidat)
            if os.path.isdir(p) and not os.path.islink(p):
                taille = mesurer(p)
                if taille > 1_000_000:
                    trouves.append({"chemin": p, "taille": taille})
    return trouves


def lister(avancement=lambda nom: None):
    resultat = []
    for chemin in _applis():
        avancement(os.path.basename(chemin))
        ident = identifiant_appli(chemin)
        donnees = donnees_associees(chemin, ident)
        resultat.append({
            "chemin": chemin, "nom": os.path.basename(chemin)[:-4], "taille": mesurer(chemin),
            "ouverte": derniere_ouverture(chemin), "apple": ident.startswith("com.apple."),
            "donnees": donnees, "donnees_taille": sum(d["taille"] for d in donnees),
        })
    resultat.sort(key=lambda a: -(a["taille"] + a["donnees_taille"]))
    return resultat
