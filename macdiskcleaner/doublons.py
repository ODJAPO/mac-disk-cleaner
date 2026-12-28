"""Recherche de fichiers strictement identiques."""

import hashlib
import os
from collections import defaultdict

from .analyse import Annule, en_ligne, place_occupee

BLOC = 1024 * 1024


class Recherche:
    def __init__(self, candidats, mini):
        self.candidats = [c for c in candidats if c[0] >= mini]
        self.a_lire = 0
        self.lu = 0
        self.groupes = []
        self._stop = False

    def arreter(self):
        self._stop = True

    def _empreinte(self, chemin, limite=None):
        h = hashlib.sha256()
        lu = 0
        with open(chemin, "rb") as f:
            while True:
                if self._stop:
                    raise Annule()
                bloc = f.read(BLOC if limite is None else min(BLOC, limite - lu))
                if not bloc:
                    break
                h.update(bloc)
                lu += len(bloc)
                if limite is None:
                    self.lu += len(bloc)
        return h.hexdigest()

    def lancer(self):
        par_taille = defaultdict(list)
        for taille, chemin in self.candidats:
            par_taille[taille].append(chemin)

        # Premier tri rapide sur le début du fichier, puis lecture complète des seuls suspects.
        suspects = []
        for taille, chemins in par_taille.items():
            if len(chemins) < 2:
                continue
            par_debut = defaultdict(list)
            for c in chemins:
                try:
                    st = os.lstat(c)
                    if st.st_size != taille or en_ligne(st):
                        continue
                    par_debut[self._empreinte(c, 65536)].append(c)
                except OSError:
                    continue
            suspects += [(taille, g) for g in par_debut.values() if len(g) > 1]

        self.a_lire = sum(t * len(g) for t, g in suspects)
        for taille, chemins in sorted(suspects, key=lambda s: -s[0]):
            par_contenu = defaultdict(list)
            for c in chemins:
                try:
                    cle = self._empreinte(c)
                    st = os.lstat(c)
                except OSError:
                    continue
                par_contenu[cle].append({"chemin": c, "taille": place_occupee(st), "modifie": st.st_mtime})
            for g in par_contenu.values():
                if len(g) > 1:
                    g.sort(key=lambda f: f["modifie"])
                    self.groupes.append({"taille": g[0]["taille"], "fichiers": g})
        self.groupes.sort(key=lambda g: -g["taille"] * (len(g["fichiers"]) - 1))
        return self
