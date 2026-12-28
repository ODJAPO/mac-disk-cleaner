"""Garde la taille des dossiers à chaque analyse, pour montrer ce qui a grossi."""

import gzip
import hashlib
import json
import os
import re

MINI = 10_000_000
MAX_DOSSIERS = 20_000
A_GARDER = 12
ECART_MINI = 20_000_000


def _dossier(config, racine):
    d = config.dossier_donnees() / "historique" / hashlib.sha256(os.fsencode(racine)).hexdigest()[:16]
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def _releve(arbre):
    tailles, pile = {}, [(arbre, arbre.nom)]
    while pile:
        n, chemin = pile.pop()
        tailles[chemin] = n.taille
        pile += [(e, os.path.join(chemin, e.nom)) for e in n.enfants.values() if e.taille >= MINI]
    if len(tailles) > MAX_DOSSIERS:
        tailles = dict(sorted(tailles.items(), key=lambda t: -t[1])[:MAX_DOSSIERS])
    return tailles


def lister(config, racine):
    return sorted(int(m.group(1)) for m in
                  (re.fullmatch(r"(\d+)\.json\.gz", f.name) for f in _dossier(config, racine).iterdir()) if m)


def enregistrer(config, analyse):
    d = _dossier(config, analyse.racine)
    fichier = d / ("%d.json.gz" % int(analyse.fin))
    provisoire = d / "provisoire"
    fd = os.open(str(provisoire), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as brut, gzip.open(brut, "wt", encoding="ascii") as f:
        json.dump(_releve(analyse.arbre), f)
    os.replace(str(provisoire), str(fichier))
    for vieux in lister(config, analyse.racine)[:-A_GARDER]:
        (d / ("%d.json.gz" % vieux)).unlink()


def comparer(config, analyse, quand):
    with gzip.open(str(_dossier(config, analyse.racine) / ("%d.json.gz" % int(quand))), "rt", encoding="ascii") as f:
        avant = json.load(f)
    apres = _releve(analyse.arbre)
    ecarts = {}
    for chemin in set(avant) | set(apres):
        if chemin in avant and chemin in apres:
            a, b = avant[chemin], apres[chemin]
        elif chemin in apres:
            a, b = 0, apres[chemin]
        else:
            noeud = analyse.trouver(chemin)
            a, b = avant[chemin], noeud.taille if noeud else 0
        if abs(b - a) >= ECART_MINI:
            ecarts[chemin] = (a, b)
    # On garde le dossier le plus précis : inutile d'afficher un parent si un seul enfant explique son écart.
    expliques = set()
    for chemin, (a, b) in ecarts.items():
        parent = os.path.dirname(chemin)
        if parent in ecarts and parent != chemin:
            pa, pb = ecarts[parent]
            if (pb - pa) * (b - a) > 0 and abs(b - a) >= 0.9 * abs(pb - pa):
                expliques.add(parent)
    lignes = [{"chemin": c, "avant": a, "apres": b} for c, (a, b) in ecarts.items() if c not in expliques]
    lignes.sort(key=lambda e: -abs(e["apres"] - e["avant"]))
    return {"avant": avant.get(analyse.racine, 0), "apres": analyse.arbre.taille, "lignes": lignes[:300]}
