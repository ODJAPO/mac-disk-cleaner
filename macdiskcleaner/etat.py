"""État de l'outil : une analyse, une liste d'applications, une recherche de doublons."""

import os
import shutil
import subprocess
import threading
import time

from . import applications, corbeille, doublons, historique, macos
from .analyse import Analyse, Annule, mesurer
from .config import EST_MAC, MAISON
from .protections import verifier


class Occupe(Exception):
    pass


class Demande(Exception):
    """Demande impossible : le message est affiché à l'utilisateur."""


class Etat:
    def __init__(self, config):
        self.config = config
        self.verrou = threading.RLock()
        self.analyse = None        # dernière analyse terminée
        self.en_cours = None
        self.erreur = ""
        self.version = 0           # change quand les résultats changent
        self.applis = None
        self.applis_en_cours = ""
        self.applis_stop = False
        self.recherche = None
        self.doublons = None
        self.jete = []
        self.icones = {}           # chemin -> PNG, gardé même une fois l'application à la Corbeille
        self._places_icones = threading.Semaphore(3)

    # --- analyse ---

    def _racine(self, chemin):
        chemin = os.path.realpath(os.path.expanduser((chemin or "").strip() or self.config.racine))
        base = self.config.racine
        if base != "/" and chemin != base and not chemin.startswith(base + "/"):
            raise Demande("Ce dossier est hors de la zone autorisée (%s)" % base)
        if not os.path.isdir(chemin):
            raise Demande("Ce dossier n'existe pas")
        return chemin

    def analyser(self, chemin):
        racine = self._racine(chemin)
        with self.verrou:
            if self.en_cours or self.recherche:
                raise Occupe("Une analyse est déjà en cours")
            self.en_cours = Analyse(racine)
            self.erreur = ""
            travail = self.en_cours
        threading.Thread(target=self._analyser, args=(travail,), daemon=True).start()

    def _analyser(self, travail):
        erreur = ""
        try:
            travail.lancer()
            self._completer(travail)
            try:
                historique.enregistrer(self.config, travail)
            except OSError as e:
                erreur = "Historique non enregistré : %s" % (e.strerror or e)
        except Annule:
            erreur, travail = "Analyse annulée", None
        except Exception as e:  # l'outil doit rester utilisable
            erreur, travail = "Analyse interrompue : %s" % e, None
        with self.verrou:
            self.en_cours = None
            self.erreur = erreur
            if travail:
                self.analyse = travail
                self.doublons = None
                self.version += 1

    @staticmethod
    def _completer(travail):
        if EST_MAC:
            travail.acces_complet = macos.acces_complet()
        if os.path.ismount(travail.racine):
            try:
                u = shutil.disk_usage(macos.DONNEES if EST_MAC and travail.racine == "/" else travail.racine)
            except OSError:
                return
            travail.non_compte = macos.non_compte(u.total - u.free, travail.arbre.taille)

    def arreter(self):
        with self.verrou:
            self.applis_stop = True
            for t in (self.en_cours, self.recherche):
                if t:
                    t.arreter()

    # --- applications ---

    def lister_applis(self):
        if not EST_MAC:
            raise Demande("Disponible seulement sur Mac")
        with self.verrou:
            if self.applis_en_cours:
                raise Occupe("Mesure déjà en cours")
            self.applis_en_cours = "…"
            self.applis_stop = False
            self.erreur = ""
        threading.Thread(target=self._lister_applis, daemon=True).start()

    def _avancer_applis(self, nom):
        if self.applis_stop:
            raise Annule()
        self.applis_en_cours = nom

    def _lister_applis(self):
        try:
            applis = applications.lister(self._avancer_applis)
        except Annule:
            applis, self.erreur = self.applis, "Mesure annulée"
        except Exception as e:
            applis, self.erreur = [], "Applications : %s" % e
        with self.verrou:
            self.applis, self.applis_en_cours = applis, ""
            self.version += 1

    # --- doublons ---

    def chercher_doublons(self, mini):
        with self.verrou:
            if not self.analyse:
                raise Demande("Lance d'abord une analyse")
            if self.en_cours or self.recherche:
                raise Occupe("Une analyse est déjà en cours")
            self.recherche = doublons.Recherche(self.analyse.candidats, max(5_000_000, mini))
            self.erreur = ""
            travail = self.recherche
        threading.Thread(target=self._chercher_doublons, args=(travail,), daemon=True).start()

    def _chercher_doublons(self, travail):
        erreur, groupes = "", None
        try:
            groupes = travail.lancer().groupes
        except Annule:
            erreur = "Recherche annulée"
        except Exception as e:
            erreur = "Recherche interrompue : %s" % e
        with self.verrou:
            self.recherche, self.erreur = None, erreur
            if groupes is not None:
                self.doublons = groupes
                self.version += 1

    # --- Corbeille ---

    def jeter(self, chemins):
        with self.verrou:
            if self.en_cours or self.recherche or self.applis_en_cours:
                raise Occupe("Attends la fin de l'analyse en cours")
            resultats = []
            for chemin in chemins:
                try:
                    permis, raison = verifier(chemin, self.config)
                    if not permis:
                        raise corbeille.Refus(raison)
                    taille = mesurer(chemin)
                    self.icone(chemin)
                    entree = corbeille.mettre(chemin, self.config)
                    entree["taille"] = taille
                    self.jete.append(entree)
                    self._oublier(chemin, taille)
                    resultats.append({"chemin": chemin, "ok": True, "taille": taille})
                except corbeille.Refus as e:
                    resultats.append({"chemin": chemin, "ok": False, "message": str(e)})
            self.version += 1
            return resultats

    def _oublier(self, chemin, taille):
        if self.analyse:
            self.analyse.retirer(chemin, taille)
        if self.applis:
            self.applis = [a for a in self.applis if a["chemin"] != chemin]
        if self.doublons:
            for g in self.doublons:
                g["fichiers"] = [f for f in g["fichiers"]
                                 if f["chemin"] != chemin and not f["chemin"].startswith(chemin + "/")]
            self.doublons = [g for g in self.doublons if len(g["fichiers"]) > 1]

    def remettre(self, chemin):
        with self.verrou:
            for entree in reversed(self.jete):
                if entree["chemin"] == chemin:
                    try:
                        corbeille.remettre(entree)
                    except corbeille.Refus as e:
                        raise Demande(str(e))
                    self.jete.remove(entree)
                    self.version += 1
                    return
        raise Demande("Élément inconnu")

    def icone(self, chemin):
        if not EST_MAC or not isinstance(chemin, str) or not chemin.startswith("/") or not chemin.endswith(".app"):
            return None
        if chemin not in self.icones:
            with self._places_icones:
                if chemin not in self.icones:
                    if not os.path.isdir(chemin):
                        return None
                    self.icones[chemin] = macos.icone(chemin)
        return self.icones[chemin]

    def montrer(self, chemin):
        if not EST_MAC:
            raise Demande("Disponible seulement sur Mac")
        if not isinstance(chemin, str) or not chemin.startswith("/") or not os.path.lexists(chemin):
            raise Demande("Cet élément n'existe plus")
        subprocess.run(["/usr/bin/open", "-R", chemin], timeout=15, capture_output=True)

    def ouvrir_corbeille(self):
        if not EST_MAC:
            raise Demande("Disponible seulement sur Mac")
        subprocess.run(["/usr/bin/open", os.path.join(MAISON, ".Trash")], timeout=15, capture_output=True)

    # --- lecture ---

    def resume(self):
        a, t, r = self.analyse, self.en_cours, self.recherche
        d = {
            "version": self.version, "erreur": self.erreur, "applis_en_cours": self.applis_en_cours,
            "disque": self.disque(), "analyse": None, "en_cours": None, "doublons_en_cours": None,
        }
        if t:
            d["en_cours"] = {"racine": t.racine, "courant": t.courant, "fichiers": t.fichiers, "taille": t.taille,
                             "duree": time.time() - t.debut, "attendu": self._attendu(t.racine)}
        if r:
            d["doublons_en_cours"] = {"lu": r.lu, "a_lire": r.a_lire}
        if a:
            d["analyse"] = {
                "racine": a.racine, "taille": a.arbre.taille, "fichiers": a.fichiers, "dossiers": a.dossiers,
                "fin": a.fin, "duree": a.fin - a.debut, "erreurs": a.nb_erreurs, "refus": a.refus,
                "en_ligne": a.en_ligne, "en_ligne_taille": a.en_ligne_taille, "disques_sautes": a.disques_sautes[:50],
                "non_compte": a.non_compte, "acces_complet": a.acces_complet,
            }
        return d

    def _attendu(self, racine):
        """Taille attendue, pour une barre de progression réelle. 0 = inconnue."""
        if self.analyse and self.analyse.racine == racine:
            return self.analyse.arbre.taille
        if os.path.ismount(racine):
            try:
                return shutil.disk_usage(racine).used
            except OSError:
                pass
        return 0

    def disque(self):
        cible = self.analyse.racine if self.analyse else self.config.racine
        if EST_MAC and cible == "/":
            cible = "/System/Volumes/Data"  # le volume qui contient réellement les données
        try:
            u = shutil.disk_usage(cible)
        except OSError:
            return None
        return {"total": u.total, "libre": u.free, "utilise": u.total - u.free}

    def _permis(self, chemin):
        permis, raison = verifier(chemin, self.config)
        return {"permis": permis, "raison": raison}

    def _exige_analyse(self):
        if not self.analyse:
            raise Demande("Lance d'abord une analyse")
        return self.analyse

    def dossier(self, chemin):
        with self.verrou:
            a = self._exige_analyse()
            noeud = a.trouver(chemin or a.racine)
            if noeud is None:
                raise Demande("Ce dossier n'est pas dans l'analyse (trop petit, ou déplacé)")
            chemin = noeud.chemin()
            elements = [dict(chemin=os.path.join(chemin, e.nom), nom=e.nom, taille=e.taille, fichiers=e.fichiers,
                             modifie=e.modifie, type="dossier", **self._permis(os.path.join(chemin, e.nom)))
                        for e in noeud.enfants.values()]
            petits, petits_taille, directs = noeud.petits, noeud.petits_taille, noeud.directs
            infos = {"chemin": chemin, "racine": a.racine, "taille": noeud.taille, "fichiers": noeud.fichiers}
        fichiers = []
        try:
            with os.scandir(chemin) as entrees:
                for e in entrees:
                    try:
                        if e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            fichiers.append((st.st_blocks * 512, e, st))
                    except OSError:
                        continue
        except OSError:
            pass
        fichiers.sort(key=lambda f: -f[0])
        montres = 0
        for place, e, st in fichiers[:300]:
            montres += place
            elements.append(dict(chemin=e.path, nom=e.name, taille=place, theorique=st.st_size, modifie=st.st_mtime,
                                 type="fichier", **self._permis(e.path)))
        elements.sort(key=lambda e: -e["taille"])
        infos.update(elements=elements, petits=petits, petits_taille=petits_taille,
                     autres_fichiers=max(0, len(fichiers) - 300),
                     autres_taille=max(0, directs - montres) if len(fichiers) > 300 else 0)
        return infos

    def gros(self):
        with self.verrou:
            return [dict(g, **self._permis(g["chemin"])) for g in self._exige_analyse().gros]

    def conseils(self):
        with self.verrou:
            return [dict(c, **self._permis(c["chemin"])) for c in self._exige_analyse().conseils]

    def liste_applis(self):
        with self.verrou:
            return None if self.applis is None else [dict(a, **self._permis(a["chemin"])) for a in self.applis]

    def liste_doublons(self):
        with self.verrou:
            if self.doublons is None:
                return None
            return [{"taille": g["taille"], "fichiers": [dict(f, **self._permis(f["chemin"])) for f in g["fichiers"]]}
                    for g in self.doublons[:300]]

    def evolution(self, quand):
        a = self._exige_analyse()
        dates = [d for d in historique.lister(self.config, a.racine) if d < int(a.fin)]
        if not dates:
            return {"dates": [], "lignes": []}
        choisie = int(quand) if quand and int(quand) in dates else dates[-1]
        with self.verrou:
            return dict(historique.comparer(self.config, a, choisie), dates=dates, choisie=choisie)

    def raccourcis(self):
        if not EST_MAC:
            base = self.config.racine
            noms = ["", "home", "srv", "opt", "var", "var/lib/docker"]
            chemins = [(("/" + n) if n else "Tout le disque", os.path.join(base, n) if n else base) for n in noms]
        else:
            chemins = [("Mon dossier", MAISON), ("Tout le Mac", "/")]
            chemins += [(t, os.path.join(MAISON, n)) for t, n in
                        (("Téléchargements", "Downloads"), ("Documents", "Documents"), ("Bureau", "Desktop"),
                         ("Images", "Pictures"), ("Bibliothèque", "Library"))]
            try:
                chemins += [(n, os.path.join("/Volumes", n)) for n in sorted(os.listdir("/Volumes"))
                            if os.path.ismount(os.path.join("/Volumes", n))
                            and not os.path.islink(os.path.join("/Volumes", n))]
            except OSError:
                pass
        vus, liste = set(), []
        for nom, chemin in chemins:
            if chemin in vus or not os.path.isdir(chemin):
                continue
            try:
                self._racine(chemin)
            except Demande:
                continue
            vus.add(chemin)
            liste.append({"nom": nom, "chemin": chemin})
        return liste
