"""Renseignements propres à macOS : sauvegardes d'appareils, autorisations, place prise hors des dossiers."""

import os
import plistlib
import subprocess
import tempfile
from datetime import datetime, timezone

from .config import EST_MAC, MAISON

DONNEES = "/System/Volumes/Data"
ROLES_VISIBLES = {"System", "Data"}  # déjà comptés dans l'analyse


def sauvegarde(dossier):
    """Appareil, modèle, version et date d'une sauvegarde d'iPhone ou d'iPad. None si illisible."""
    try:
        with open(os.path.join(dossier, "Info.plist"), "rb") as f:
            infos = plistlib.load(f)
    except Exception:  # absent, protégé ou abîmé
        return None
    if not isinstance(infos, dict):
        return None

    def texte(*cles):
        return next((infos[c] for c in cles if isinstance(infos.get(c), str) and infos[c]), "")
    quand = infos.get("Last Backup Date")
    return {
        "appareil": texte("Device Name", "Display Name"),
        "modele": texte("Product Name", "Product Type"),
        "version": texte("Product Version"),
        # Les dates d'un fichier plist sont en temps universel, sans l'indiquer.
        "date": quand.replace(tzinfo=timezone.utc).timestamp() if isinstance(quand, datetime) else None,
    }


def acces_complet(maison=MAISON):
    """L'« Accès complet au disque » est-il accordé ? None si on ne peut pas le savoir."""
    try:
        with open(os.path.join(maison, "Library", "Application Support", "com.apple.TCC", "TCC.db"), "rb") as f:
            f.read(1)
        return True
    except PermissionError:
        return False
    except OSError:
        return None


def _commande(*args):
    try:
        r = subprocess.run(args, capture_output=True, timeout=30)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def instantanes():
    """Nombre d'instantanés locaux (Time Machine, mises à jour). None si inconnu."""
    sortie = _commande("/usr/bin/tmutil", "listlocalsnapshots", DONNEES)
    if sortie is None:
        return None
    return sum(1 for ligne in sortie.decode("utf-8", "replace").splitlines() if ligne.startswith("com.apple."))


def _somme_internes(liste, appareil):
    for conteneur in liste.get("Containers", []):
        volumes = conteneur.get("Volumes", [])
        if any(v.get("DeviceIdentifier") == appareil for v in volumes):
            return sum(int(v.get("CapacityInUse", 0)) for v in volumes
                       if not ROLES_VISIBLES & set(v.get("Roles", [])))
    return None


def volumes_internes():
    """Place des volumes que macOS garde pour lui : démarrage, mémoire virtuelle, secours. None si inconnue."""
    infos = _commande("/usr/sbin/diskutil", "info", "-plist", DONNEES)
    liste = _commande("/usr/sbin/diskutil", "apfs", "list", "-plist")
    if not infos or not liste:
        return None
    try:
        return _somme_internes(plistlib.loads(liste), plistlib.loads(infos).get("DeviceIdentifier"))
    except Exception:
        return None


def non_compte(utilise, compte):
    """Écart entre la place utilisée sur le disque et celle trouvée dans les dossiers."""
    ecart = utilise - compte
    if ecart < 1_000_000_000:
        return None
    internes = volumes_internes() if EST_MAC else None
    return {"taille": ecart, "internes": min(internes, ecart) if internes is not None else None,
            "instantanes": instantanes() if EST_MAC else None}


# Icône telle que le Finder la montre, pour les applications sans fichier .icns.
SCRIPT_ICONE = """function run(argv) {
  ObjC.import("AppKit");
  $.NSWorkspace.sharedWorkspace.iconForFile(argv[0]).TIFFRepresentation.writeToFileAtomically(argv[1], true);
}"""


def _fichier_icns(appli):
    try:
        with open(os.path.join(appli, "Contents", "Info.plist"), "rb") as f:
            nom = plistlib.load(f).get("CFBundleIconFile")
    except Exception:
        return None
    if not isinstance(nom, str) or not nom:
        return None
    nom = os.path.basename(nom)  # jamais en dehors de l'application
    chemin = os.path.join(appli, "Contents", "Resources", nom if nom.endswith(".icns") else nom + ".icns")
    return chemin if os.path.isfile(chemin) else None


def _en_png(source, dossier):
    sortie = os.path.join(dossier, "icone.png")
    if _commande("/usr/bin/sips", "-s", "format", "png", "-Z", "96", source, "--out", sortie) is None:
        return None
    try:
        with open(sortie, "rb") as f:
            png = f.read()
    except OSError:
        return None
    return png if png.startswith(b"\x89PNG") else None


def icone(appli):
    """Logo d'une application, en PNG. None si introuvable."""
    with tempfile.TemporaryDirectory() as dossier:
        icns = _fichier_icns(appli)
        png = _en_png(icns, dossier) if icns else None
        if png:
            return png
        tiff = os.path.join(dossier, "icone.tiff")
        _commande("/usr/bin/osascript", "-l", "JavaScript", "-e", SCRIPT_ICONE, appli, tiff)
        return _en_png(tiff, dossier) if os.path.isfile(tiff) else None
