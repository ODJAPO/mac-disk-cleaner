"""Parcours du disque et mesure de la place réellement occupée."""

import heapq
import itertools
import os
import stat
import time

from .config import EST_MAC
from .macos import sauvegarde
from .protections import SAUVEGARDE, conseil_dossier, conseil_fichier

FICHIER_EN_LIGNE = 0x40000000  # SF_DATALESS : élément iCloud qui n'est pas sur le disque
DETAIL_MINI = 1_000_000        # en dessous, un dossier est compté mais pas détaillé
GROS_FICHIER = 50_000_000
DOUBLON_MINI = 5_000_000
CONSEIL_MINI = 20_000_000
MAX_GROS = 1000
MAX_CANDIDATS = 200_000
MAX_ERREURS = 500

# Dossiers virtuels, ou déjà comptés ailleurs.
A_SAUTER = {"/dev", "/proc", "/sys", "/run", "/net", "/home/.snapshots"}
if EST_MAC:
    A_SAUTER = {"/dev", "/net", "/home", "/System/Volumes", "/Volumes", "/.vol", "/private/var/vm"}


class Annule(Exception):
    pass


class Dossier:
    __slots__ = ("nom", "parent", "taille", "fichiers", "enfants", "petits", "petits_taille", "directs", "modifie")

    def __init__(self, nom, parent=None):
        self.nom = nom
        self.parent = parent
        self.taille = 0          # place occupée, sous-dossiers compris
        self.fichiers = 0
        self.enfants = {}
        self.petits = 0          # sous-dossiers trop petits pour être détaillés
        self.petits_taille = 0
        self.directs = 0         # place des fichiers posés directement ici
        self.modifie = 0

    def chemin(self):
        noms, n = [], self
        while n.parent is not None:
            noms.append(n.nom)
            n = n.parent
        return os.path.join(n.nom, *reversed(noms))


def place_occupee(st):
    """Place sur le disque, et non taille théorique (fichiers à trous, iCloud, compression)."""
    return st.st_blocks * 512


def en_ligne(st):
    return bool(getattr(st, "st_flags", 0) & FICHIER_EN_LIGNE)


class Analyse:
    def __init__(self, racine):
        self.racine = racine
        self.arbre = Dossier(racine)
        self.debut = time.time()
        self.fin = None
        self.courant = racine
        self.fichiers = 0
        self.dossiers = 0
        self.taille = 0
        self.en_ligne = 0
        self.en_ligne_taille = 0
        self.erreurs = []
        self.nb_erreurs = 0
        self.refus = 0
        self.disques_sautes = []
        self.conseils = []
        self.candidats = []
        self._gros = []
        self._ordre = itertools.count()
        self._liens = set()
        self.non_compte = None
        self.acces_complet = None
        self._stop = False

    def arreter(self):
        self._stop = True

    def _erreur(self, chemin, e):
        self.nb_erreurs += 1
        if isinstance(e, PermissionError):
            self.refus += 1
        if len(self.erreurs) < MAX_ERREURS:
            self.erreurs.append({"chemin": chemin, "erreur": e.strerror or str(e)})

    def _volumes(self):
        volumes = {os.stat(self.racine).st_dev}
        if EST_MAC:
            # macOS coupe le disque interne en deux volumes (système et données), vus comme un seul.
            try:
                if os.stat("/").st_dev in volumes:
                    volumes.add(os.stat("/System/Volumes/Data").st_dev)
            except OSError:
                pass
        return volumes

    def _lire(self, noeud, chemin, volumes, couvert):
        """Compte les fichiers d'un dossier et renvoie ses sous-dossiers."""
        self.courant = chemin
        self.dossiers += 1
        sous = []
        try:
            entrees = os.scandir(chemin)
        except OSError as e:
            self._erreur(chemin, e)
            return sous
        with entrees:
            while True:
                try:
                    entree = next(entrees)
                except StopIteration:
                    break
                except OSError as e:
                    self._erreur(chemin, e)
                    break
                if self._stop:
                    raise Annule()
                try:
                    st = entree.stat(follow_symlinks=False)
                except OSError as e:
                    self._erreur(entree.path, e)
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if entree.path in A_SAUTER:
                        continue
                    if st.st_dev not in volumes:
                        self.disques_sautes.append(entree.path)
                        continue
                    if en_ligne(st):  # l'ouvrir le ferait télécharger depuis iCloud
                        self.en_ligne += 1
                        continue
                    sous.append((entree.name, st.st_mtime))
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                self._fichier(noeud, entree, st, couvert)
        return sous

    def _fichier(self, noeud, entree, st, couvert):
        self.fichiers += 1
        noeud.fichiers += 1
        if en_ligne(st):
            self.en_ligne += 1
            self.en_ligne_taille += st.st_size
        if st.st_nlink > 1:  # même fichier sous plusieurs noms : compté une seule fois
            cle = (st.st_dev, st.st_ino)
            if cle in self._liens:
                return
            self._liens.add(cle)
        place = place_occupee(st)
        noeud.directs += place
        self.taille += place
        if place < DOUBLON_MINI:
            return
        if not en_ligne(st) and len(self.candidats) < MAX_CANDIDATS:
            self.candidats.append((st.st_size, entree.path))
        if place >= CONSEIL_MINI and not couvert:
            c = conseil_fichier(entree.name)
            if c:
                self.conseils.append({"chemin": entree.path, "taille": place, "titre": c[0], "texte": c[1],
                                      "niveau": c[2], "type": "fichier"})
        if place >= GROS_FICHIER:
            element = (place, next(self._ordre), {
                "chemin": entree.path, "taille": place, "theorique": st.st_size, "modifie": st.st_mtime})
            if len(self._gros) < MAX_GROS:
                heapq.heappush(self._gros, element)
            else:
                heapq.heappushpop(self._gros, element)

    def lancer(self):
        volumes = self._volumes()
        racine = self.arbre
        # Pile explicite : pas de limite de profondeur. (noeud, chemin, sous-dossiers à faire, déjà conseillé ?)
        pile = [(racine, self.racine, self._lire(racine, self.racine, volumes, False), False)]
        while pile:
            noeud, chemin, reste, couvert = pile[-1]
            if reste:
                nom, modifie = reste.pop()
                enfant = Dossier(nom, noeud)
                enfant.modifie = modifie
                sous_chemin = os.path.join(chemin, nom)
                conseil = None if couvert else conseil_dossier(sous_chemin)
                sous_couvert = couvert or conseil is not None
                if conseil:
                    self.conseils.append({"noeud": enfant, "titre": conseil[0], "texte": conseil[1],
                                          "niveau": conseil[2], "type": "dossier"})
                pile.append((enfant, sous_chemin,
                             self._lire(enfant, sous_chemin, volumes, sous_couvert), sous_couvert))
                continue
            pile.pop()
            noeud.taille += noeud.directs
            parent = noeud.parent
            if parent is not None:
                parent.taille += noeud.taille
                parent.fichiers += noeud.fichiers
                if noeud.taille >= DETAIL_MINI:
                    parent.enfants[noeud.nom] = noeud
                else:
                    parent.petits += 1
                    parent.petits_taille += noeud.taille
        self._conclure()
        return self

    def _conclure(self):
        finals = []
        for c in self.conseils:
            noeud = c.pop("noeud", None)
            if noeud is not None:
                c["chemin"], c["taille"] = noeud.chemin(), noeud.taille
            if c["taille"] >= CONSEIL_MINI:
                if c["titre"] == SAUVEGARDE:
                    c["sauvegarde"] = sauvegarde(c["chemin"])
                finals.append(c)
        self.conseils = sorted(finals, key=lambda c: -c["taille"])
        self.gros = [e[2] for e in sorted(self._gros, key=lambda e: -e[0])]
        self._gros = []
        self._liens = set()
        self.courant = ""
        self.fin = time.time()

    # --- après l'analyse ---

    def trouver(self, chemin):
        if chemin == self.racine:
            return self.arbre
        base = self.racine.rstrip("/") + "/"
        if not chemin.startswith(base):
            return None
        noeud = self.arbre
        for nom in chemin[len(base):].split("/"):
            noeud = noeud.enfants.get(nom)
            if noeud is None:
                return None
        return noeud

    def retirer(self, chemin, taille):
        """Met les résultats à jour après un départ à la Corbeille, sans refaire l'analyse."""
        noeud = self.trouver(chemin)
        if noeud is not None and noeud.parent is not None:
            taille, nb, parent = noeud.taille, noeud.fichiers, noeud.parent
            del parent.enfants[noeud.nom]
        else:
            nb, parent = 1, self.trouver(os.path.dirname(chemin))
            if parent is not None:
                parent.directs = max(0, parent.directs - taille)
        while parent is not None:
            parent.taille = max(0, parent.taille - taille)
            parent.fichiers = max(0, parent.fichiers - nb)
            parent = parent.parent
        self.taille = max(0, self.taille - taille)

        def reste(c):
            return c != chemin and not c.startswith(chemin + "/")
        self.gros = [g for g in self.gros if reste(g["chemin"])]
        self.conseils = [c for c in self.conseils if reste(c["chemin"])]
        self.candidats = [c for c in self.candidats if reste(c[1])]


def mesurer(chemin):
    """Place occupée par un fichier ou un dossier."""
    try:
        st = os.lstat(chemin)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return place_occupee(st)
    total, vus = 0, set()
    for dossier, _, fichiers in os.walk(chemin):
        for f in fichiers:
            try:
                s = os.lstat(os.path.join(dossier, f))
            except OSError:
                continue
            if s.st_nlink > 1:
                if (s.st_dev, s.st_ino) in vus:
                    continue
                vus.add((s.st_dev, s.st_ino))
            total += place_occupee(s)
    return total
