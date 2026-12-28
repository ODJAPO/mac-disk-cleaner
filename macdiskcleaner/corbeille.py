"""Mise à la Corbeille de macOS et retour en arrière. Aucune suppression définitive, nulle part."""

import os
import subprocess
import time

from .config import MAISON
from .protections import chemin_reel, verifier

# Le chemin est passé en argument, jamais collé dans le script : un nom de fichier ne peut rien exécuter.
SCRIPT = """on run argv
  tell application "Finder"
    set element to delete (POSIX file (item 1 of argv) as alias)
    try
      return POSIX path of (element as alias)
    end try
  end tell
  return ""
end run"""


class Refus(Exception):
    pass


def _par_le_finder(chemin):
    r = subprocess.run(["/usr/bin/osascript", "-e", SCRIPT, chemin], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise OSError(r.stderr.strip() or "Le Finder a refusé")
    return r.stdout.rstrip("\n").rstrip("/")


def _par_deplacement(chemin, maison):
    corbeille = os.path.join(maison, ".Trash")
    if os.lstat(chemin).st_dev != os.stat(corbeille).st_dev:
        raise OSError("élément sur un autre disque")
    base, ext = os.path.splitext(os.path.basename(chemin))
    cible = os.path.join(corbeille, base + ext)
    n = 2
    while os.path.lexists(cible):
        cible = os.path.join(corbeille, "%s %d%s" % (base, n, ext))
        n += 1
    os.rename(chemin, cible)
    return cible


def mettre(chemin, config, maison=MAISON, finder=_par_le_finder):
    permis, raison = verifier(chemin, config, maison)
    if not permis:
        raise Refus(raison)
    p = chemin_reel(chemin)
    if not os.path.lexists(p):
        raise Refus("N'existe plus")
    try:
        cible = finder(p)
    except (OSError, subprocess.SubprocessError) as e:
        if not os.path.lexists(p):  # le Finder a fini après le délai d'attente
            cible = ""
        else:
            try:
                cible = _par_deplacement(p, maison)
            except OSError as e2:
                raise Refus("Impossible : %s (%s)" % (e2.strerror or e2, e))
    if os.path.lexists(p):
        raise Refus("Le Finder n'a pas déplacé l'élément")
    return {"chemin": p, "corbeille": cible, "quand": time.time()}


def remettre(entree):
    if not entree["corbeille"] or not os.path.lexists(entree["corbeille"]):
        raise Refus("Introuvable. Dans la Corbeille du Finder : clic droit > Remettre")
    if os.path.lexists(entree["chemin"]):
        raise Refus("Un élément du même nom existe déjà à cet endroit")
    if not os.path.isdir(os.path.dirname(entree["chemin"])):
        raise Refus("Le dossier d'origine n'existe plus")
    try:
        os.rename(entree["corbeille"], entree["chemin"])
    except OSError as e:
        raise Refus("Impossible (%s). Dans la Corbeille du Finder : clic droit > Remettre" % (e.strerror or e))
