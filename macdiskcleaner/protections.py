"""Ce qui peut aller à la Corbeille, et ce qui est bloqué.

Principe : tout est interdit, sauf ce qui est explicitement autorisé.
"""

import os
import plistlib
import re

from .config import MAISON

# Dossiers de base du compte : leur contenu peut être trié, pas le dossier lui-même.
DOSSIERS_DE_BASE = {
    "Applications", "Desktop", "Documents", "Downloads", "Library", "Movies", "Music", "Pictures",
    "Public", "Sites", "Dropbox", "Google Drive", "OneDrive", "iCloud Drive (Archive)",
}

# Seules parties de ~/Library où l'on peut trier. Le dossier cité reste, son contenu peut partir.
BIBLIOTHEQUE_AUTORISEE = (
    "Caches",
    "Logs",
    "Developer/Xcode/DerivedData",
    "Developer/Xcode/Archives",
    "Developer/Xcode/iOS DeviceSupport",
    "Developer/Xcode/watchOS DeviceSupport",
    "Application Support/MobileSync/Backup",
)

# Dossiers cachés du compte qui ne contiennent que des éléments re-téléchargeables.
CACHES_CACHES = (
    ".cache", ".npm", ".yarn", ".pnpm-store", ".bun/install/cache", ".gradle/caches", ".m2/repository",
    ".cargo/registry", ".pub-cache", ".cocoapods/repos", ".ollama/models", ".nuget/packages",
)

# Ces « fichiers » sont en réalité des dossiers : en retirer un morceau les abîme.
PAQUETS = (
    ".app", ".photoslibrary", ".photolibrary", ".musiclibrary", ".tvlibrary", ".imovielibrary", ".fcpbundle",
    ".logicx", ".band", ".sparsebundle", ".pvm", ".utm", ".vmwarevm", ".git",
)

APPLIS_INTOUCHABLES = {"com.apple.Safari"}


def chemin_reel(chemin):
    """Résout les liens du dossier parent, mais pas l'élément lui-même."""
    absolu = os.path.abspath(chemin)
    parent, nom = os.path.split(absolu)
    return os.path.join(os.path.realpath(parent), nom) if nom else absolu


def _dans(chemin, dossier):
    return chemin.startswith(dossier.rstrip("/") + "/")


def identifiant_appli(chemin):
    try:
        with open(os.path.join(chemin, "Contents", "Info.plist"), "rb") as f:
            valeur = plistlib.load(f).get("CFBundleIdentifier")
        return valeur if isinstance(valeur, str) else ""
    except Exception:
        return ""


def _appli_autorisee(chemin):
    if identifiant_appli(chemin) in APPLIS_INTOUCHABLES:
        return False, "Application indispensable à macOS"
    return True, ""


def verifier(chemin, config, maison=MAISON, code=None):
    """Renvoie (autorisé, raison du refus)."""
    if config.lecture_seule:
        return False, "Lecture seule"
    if not isinstance(chemin, str) or not chemin.startswith("/") or "\0" in chemin:
        return False, "Chemin invalide"
    p = chemin_reel(chemin)
    # Sur Mac, majuscules et minuscules désignent le même dossier : on compare sans en tenir compte.
    bas = p.lower()
    maison_bas = maison.lower()

    if os.path.islink(p):
        return False, "C'est un raccourci : il ne prend pas de place"
    if os.path.ismount(p):
        return False, "C'est un disque"

    code = code or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if bas == code.lower() or _dans(bas, code.lower()) or _dans(code.lower(), bas):
        return False, "Contient MacDiskCleaner"

    for morceau in bas.split("/")[1:-1]:
        if morceau.endswith(PAQUETS):
            return False, "Fait partie d'un ensemble (application, photothèque…) qui serait abîmé"
    nom = os.path.basename(bas)
    if nom.endswith((".photoslibrary", ".photolibrary")):
        return False, "Photothèque : à gérer depuis l'application Photos"
    if nom == ".git":
        return False, "Historique d'un projet de code"

    # Applications
    for dossier in ("/applications", maison_bas + "/applications"):
        if _dans(bas, dossier):
            reste = bas[len(dossier) + 1:]
            if reste.endswith(".app") and reste.count("/") <= 1:
                return _appli_autorisee(p)
            return False, "Dossier d'applications"

    if not _dans(bas, maison_bas):
        return False, "Zone système ou hors de ton dossier utilisateur"

    relatif = bas[len(maison_bas) + 1:]
    premier = relatif.split("/", 1)[0]

    if relatif in {d.lower() for d in DOSSIERS_DE_BASE}:
        return False, "Dossier de base : ouvre-le pour trier son contenu"
    if premier == "library":
        for permis in BIBLIOTHEQUE_AUTORISEE:
            if _dans(relatif, "library/" + permis.lower()):
                return True, ""
        if _dans(relatif + "/", "library/mobile documents"):
            return False, "iCloud Drive : à trier depuis le Finder"
        return False, "Données des applications et réglages"
    if premier.startswith("."):
        for permis in CACHES_CACHES:
            if relatif == permis or _dans(relatif, permis):
                return True, ""
        return False, "Réglages cachés du compte"
    return True, ""


# --- Conseils ------------------------------------------------------------------------------------

SUR = "sur"            # se recrée tout seul
VERIFIER = "verifier"  # à regarder avant
SAUVEGARDE = "Sauvegarde d'iPhone ou d'iPad"
INFO = "info"          # à traiter avec un autre outil

# (motif sur le chemin relatif au compte, titre, explication, niveau)
_R = re.compile
REGLES_COMPTE = [
    (_R(r"Library/Caches/[^/]+$"), "Cache d'application",
     "Se recrée tout seul. Ferme l'application concernée avant.", SUR),
    (_R(r"Library/Logs$"), "Journaux", "Historique technique des applications. Ouvre le dossier pour trier son contenu.", VERIFIER),
    (_R(r"Library/Developer/Xcode/DerivedData$"), "Fichiers de compilation Xcode",
     "Recréés à la prochaine compilation. Ouvre le dossier pour trier son contenu.", SUR),
    (_R(r"Library/Developer/Xcode/(iOS|watchOS) DeviceSupport$"), "Fichiers Xcode par version d'iOS",
     "Les anciennes versions ne servent plus. Recréés en rebranchant l'appareil.", SUR),
    (_R(r"Library/Developer/Xcode/Archives$"), "Archives Xcode",
     "Versions publiées de tes applis : garde celles qui sont encore en ligne.", VERIFIER),
    (_R(r"Library/Developer/CoreSimulator$"), "Simulateurs iPhone",
     "Dans le Terminal, simulateurs périmés : xcrun simctl delete unavailable. Tous : xcrun simctl delete all", INFO),
    (_R(r"Library/Application Support/MobileSync/Backup/[^/]+$"), SAUVEGARDE,
     "Peut contenir des photos ou des messages qui n'existent plus ailleurs : vérifie avant de la retirer.", VERIFIER),
    (_R(r"Library/Containers/com\.docker\.docker$"), "Docker",
     "À nettoyer depuis Docker Desktop, ou dans le Terminal : docker system prune", INFO),
    (_R(r"\.ollama/models$"), "Modèles d'IA (Ollama)", "Re-téléchargeables. Plus propre avec : ollama rm", VERIFIER),
    (_R(r"\.cache/huggingface$"), "Modèles d'IA (Hugging Face)", "Re-téléchargeables, mais souvent très gros.", VERIFIER),
    (_R(r"(\.npm|\.yarn|\.pnpm-store|\.gradle/caches|\.m2/repository|\.cargo/registry|\.pub-cache|\.cocoapods/repos"
        r"|\.nuget/packages|\.bun/install/cache|\.cache/[^/]+)$"), "Cache de développement",
     "Re-téléchargé quand un projet en a besoin.", SUR),
    (_R(r"\.Trash$"), "Corbeille", "La place n'est libérée qu'une fois la Corbeille vidée, depuis le Finder.", INFO),
    (_R(r"Library/Mobile Documents$"), "iCloud Drive (copie locale)",
     "Dans le Finder, clic droit sur un dossier > Supprimer le téléchargement.", INFO),
    (_R(r"Library/Messages$"), "Messages et pièces jointes",
     "Réglages > Général > Stockage permet de trier les pièces jointes.", INFO),
]
REGLES_SYSTEME = [
    (_R(r"/var/lib/docker$"), "Docker", "Détail avec : docker system df. Nettoyage avec : docker system prune", INFO),
    (_R(r"/var/cache/apt$"), "Paquets Debian téléchargés", "Nettoyage avec : sudo apt clean", INFO),
    (_R(r"/var/log/journal$"), "Journaux du système", "Réduction avec : sudo journalctl --vacuum-size=200M", INFO),
    (_R(r"/opt/homebrew$|/usr/local/Homebrew$"), "Homebrew", "Nettoyage avec : brew cleanup", INFO),
]
REGLES_NOM = {
    "node_modules": ("Dépendances Node", "Recréées avec npm install. À retirer si le projet dort.", SUR),
    ".venv": ("Environnement Python", "Recréé depuis la liste des dépendances du projet.", VERIFIER),
    "venv": ("Environnement Python", "Recréé depuis la liste des dépendances du projet.", VERIFIER),
}
INSTALLEURS = (".dmg", ".pkg", ".xip", ".iso", ".ipsw", ".mpkg")

_COMPTE = re.compile(r"^(?:/.*?)?/(?:Users|home)/[^/]+/(.+)$")


def conseil_dossier(chemin, maison=MAISON):
    if _dans(chemin, maison):
        relatif = chemin[len(maison) + 1:]
    else:
        m = _COMPTE.match(chemin)
        relatif = m.group(1) if m else None
    if relatif:
        for motif, titre, texte, niveau in REGLES_COMPTE:
            if motif.match(relatif):
                return titre, texte, niveau
    nom = chemin.rsplit("/", 1)[-1]
    if nom in REGLES_NOM:
        return REGLES_NOM[nom]
    for motif, titre, texte, niveau in REGLES_SYSTEME:
        if motif.search(chemin):
            return titre, texte, niveau
    return None


def conseil_fichier(nom):
    if nom.lower().endswith(INSTALLEURS):
        return "Installeur", "Ne sert plus une fois l'application installée.", VERIFIER
    return None
