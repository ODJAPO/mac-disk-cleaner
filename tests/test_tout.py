import http.client
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from macdiskcleaner import analyse as module_analyse  # noqa: E402
from macdiskcleaner import config as module_config  # noqa: E402
from macdiskcleaner import corbeille, doublons, historique, protections  # noqa: E402
from macdiskcleaner import macos  # noqa: E402
from macdiskcleaner import etat as module_etat  # noqa: E402
from macdiskcleaner.analyse import Analyse, mesurer  # noqa: E402
from macdiskcleaner.etat import Etat  # noqa: E402
from macdiskcleaner.serveur import Requete, Serveur  # noqa: E402

MO = 1_000_000


def ecrire(chemin, taille, motif=b"x"):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes((motif * (taille // len(motif) + 1))[:taille])
    with open(str(chemin), "rb") as f:
        os.fsync(f.fileno())
    return str(chemin)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dossier = Path(os.path.realpath(t.name))
        self.maison = self.dossier / "Users" / "flo"
        self.maison.mkdir(parents=True)
        (self.maison / ".Trash").mkdir()
        self.config = types.SimpleNamespace(
            lecture_seule=False, racine=str(self.dossier), donnees=self.dossier / "donnees", adresse="127.0.0.1",
            port=0, hotes=set(), https=False, cle="")
        self.config.dossier_donnees = lambda: (self.config.donnees.mkdir(exist_ok=True), self.config.donnees)[1]


class TestAnalyse(Base):
    def test_total_identique_a_du(self):
        ecrire(self.maison / "a" / "gros.bin", 60 * MO)
        ecrire(self.maison / "a" / "b" / "c" / "moyen.bin", 3 * MO)
        ecrire(self.maison / "petit" / "t.txt", 1000)
        a = Analyse(str(self.maison)).lancer()
        fichiers = sum(os.lstat(os.path.join(d, f)).st_blocks * 512 for d, _, fs in os.walk(str(self.maison)) for f in fs)
        self.assertEqual(a.arbre.taille, fichiers)
        self.assertEqual(a.arbre.fichiers, 3)
        self.assertEqual(a.arbre.petits, 2)  # « petit » et « .Trash »
        self.assertEqual([g["chemin"] for g in a.gros], [str(self.maison / "a" / "gros.bin")])
        self.assertEqual(a.trouver(str(self.maison / "a" / "b" / "c")).chemin(), str(self.maison / "a" / "b" / "c"))
        self.assertIsNone(a.trouver(str(self.maison) + "x"))

    def test_lien_physique_compte_une_fois_et_raccourci_ignore(self):
        f = ecrire(self.maison / "a.bin", 5 * MO)
        os.link(f, str(self.maison / "b.bin"))
        os.symlink(str(self.maison), str(self.maison / "boucle"))
        a = Analyse(str(self.maison)).lancer()
        self.assertEqual(a.arbre.taille, os.lstat(f).st_blocks * 512)

    def test_fichier_a_trous(self):
        with open(str(self.maison / "Docker.raw"), "wb") as f:
            f.truncate(500 * MO)
        self.assertLess(Analyse(str(self.maison)).lancer().arbre.taille, 5 * MO)

    def test_element_icloud_non_telecharge(self):
        chemin = ecrire(self.maison / "film.mov", 6 * MO)
        with mock.patch.object(module_analyse, "en_ligne", lambda st: True):
            a = Analyse(str(self.maison)).lancer()
        self.assertEqual(a.candidats, [])  # jamais lu, donc jamais téléchargé
        self.assertGreaterEqual(a.en_ligne, 1)
        self.assertTrue(os.path.exists(chemin))

    def test_tres_grande_profondeur(self):
        # Dossiers créés de proche en proche : le chemin complet dépasse la limite d'un seul appel.
        p = self.maison / "p"
        for _ in range(400):
            p = p / "d"
        try:
            p.mkdir(parents=True)
        except OSError:
            self.skipTest("système trop limité")
        ecrire(p / "f.bin", 2 * MO)
        self.assertGreaterEqual(Analyse(str(self.maison)).lancer().arbre.taille, 2 * MO)

    def test_retirer_met_les_totaux_a_jour(self):
        ecrire(self.maison / "a" / "x" / "1.bin", 60 * MO)
        ecrire(self.maison / "a" / "2.bin", 70 * MO)
        a = Analyse(str(self.maison)).lancer()
        a.retirer(str(self.maison / "a" / "x"), 0)
        a.retirer(str(self.maison / "a" / "2.bin"), mesurer(str(self.maison / "a" / "2.bin")))
        self.assertEqual((a.arbre.taille, a.arbre.fichiers, a.gros), (0, 0, []))

    def test_conseils(self):
        ecrire(self.maison / "projet" / "node_modules" / "m" / "node_modules" / "f.bin", 30 * MO)
        ecrire(self.maison / "Downloads" / "appli.dmg", 30 * MO)
        ecrire(self.maison / "Library" / "Caches" / "com.x" / "c.bin", 30 * MO)
        a = Analyse(str(self.dossier)).lancer()
        self.assertEqual(sorted(c["titre"] for c in a.conseils),
                         ["Cache d'application", "Dépendances Node", "Installeur"])


class TestProtections(Base):
    def permis(self, relatif):
        chemin = relatif if relatif.startswith("/") else str(self.maison / relatif)
        return protections.verifier(chemin, self.config, str(self.maison))[0]

    def test_bloque(self):
        for c in ["/", "/Users", "/System/Library", "/usr/bin/python3", "/Library/Fonts/x", "/Volumes/SSD/x", "/etc",
                  "/private/var/x", str(self.maison), "Desktop", "Documents", "documents", "Library",
                  "Library/Application Support/Google", "Library/Mail/V10", "Library/Messages/chat.db",
                  "library/mail/v10", "Library/Caches", "Library/Preferences/x.plist", "Library/Mobile Documents/x",
                  "Library/Caches/../Mail", ".ssh/id_ed25519", ".zshrc", ".config", ".Trash/x", ".npmrc",
                  "Pictures/Photos Library.photoslibrary", "Pictures/Photos Library.photoslibrary/originals/1",
                  "dev/projet/.git", "dev/projet/.git/objects", "/Applications", "/Applications/Utilities",
                  "/Applications/X.app/Contents/MacOS/x", "Applications/X.app/Contents", "relatif/../..", "a\0b"]:
            self.assertFalse(self.permis(c), c)

    def test_autorise(self):
        for c in ["Downloads/appli.dmg", "Documents/vieux", "Library/Caches/com.x", "library/caches/com.x",
                  "Library/Developer/Xcode/DerivedData/P-1", "Library/Application Support/MobileSync/Backup/abc",
                  "dev/projet/node_modules", ".npm", ".cache/pip", "Photos d'été", "/Applications/Vieux.app",
                  "/Applications/Adobe 2024/Photoshop.app", "Applications/Vieux.app"]:
            self.assertTrue(self.permis(c), c)

    def test_lien_vers_une_zone_protegee(self):
        ecrire(self.maison / "Library" / "Mail" / "m.txt", 10)
        os.symlink(str(self.maison / "Library" / "Mail"), str(self.maison / "innocent"))
        self.assertFalse(self.permis("innocent"))
        self.assertFalse(self.permis("innocent/m.txt"))

    def test_outil_lui_meme(self):
        code = str(self.maison / "Outils" / "mdc")
        for c in [code, code + "/web", str(self.maison / "Outils")]:
            self.assertFalse(protections.verifier(c, self.config, str(self.maison), code=code)[0])

    def test_lecture_seule(self):
        self.config.lecture_seule = True
        self.assertFalse(self.permis("Downloads/x"))


class TestCorbeille(Base):
    @staticmethod
    def finder_refuse(chemin):
        raise OSError("pas d'autorisation")

    def test_aller_retour(self):
        ecrire(self.maison / ".Trash" / "Photos d'été.zip", 5)  # homonyme déjà dans la Corbeille
        f = ecrire(self.maison / "Downloads" / "Photos d'été.zip", 10)
        e = corbeille.mettre(f, self.config, str(self.maison), self.finder_refuse)
        self.assertFalse(os.path.exists(f))
        self.assertTrue(e["corbeille"].endswith("Photos d'été 2.zip"))
        corbeille.remettre(e)
        self.assertEqual(os.path.getsize(f), 10)
        with self.assertRaises(corbeille.Refus):
            corbeille.remettre(e)

    def test_refus(self):
        f = ecrire(self.maison / "Library" / "Mail" / "m", 10)
        for chemin in (f, str(self.maison / "Downloads" / "absent")):
            with self.assertRaises(corbeille.Refus):
                corbeille.mettre(chemin, self.config, str(self.maison), self.finder_refuse)
        self.assertTrue(os.path.exists(f))

    def test_finder_qui_ne_fait_rien(self):
        f = ecrire(self.maison / "Downloads" / "x", 10)
        with self.assertRaises(corbeille.Refus):
            corbeille.mettre(f, self.config, str(self.maison), lambda c: "")

    @unittest.skipUnless(sys.platform == "darwin", "macOS seulement")
    def test_script_applescript_valide(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["osacompile", "-o", d + "/x.scpt", "-e", corbeille.SCRIPT], check=True)


class TestDoublonsEtHistorique(Base):
    def test_doublons(self):
        ecrire(self.maison / "a.bin", 6 * MO)
        ecrire(self.maison / "b" / "copie.bin", 6 * MO)
        ecrire(self.maison / "autre.bin", 6 * MO, b"y")
        presque = bytearray(b"x" * (6 * MO))
        presque[-1] = 0
        (self.maison / "presque.bin").write_bytes(bytes(presque))
        r = doublons.Recherche(Analyse(str(self.maison)).lancer().candidats, 5 * MO).lancer()
        self.assertEqual(len(r.groupes), 1)
        self.assertEqual({os.path.basename(f["chemin"]) for f in r.groupes[0]["fichiers"]}, {"a.bin", "copie.bin"})

    def test_evolution(self):
        ecrire(self.maison / "a" / "b" / "1.bin", 30 * MO)
        ecrire(self.maison / "part" / "2.bin", 40 * MO)
        a = Analyse(str(self.maison)).lancer()
        a.fin = 1000
        historique.enregistrer(self.config, a)
        ecrire(self.maison / "a" / "b" / "3.bin", 50 * MO)
        (self.maison / "part" / "2.bin").unlink()
        c = historique.comparer(self.config, Analyse(str(self.maison)).lancer(), 1000)
        ecarts = {os.path.basename(x["chemin"]): round((x["apres"] - x["avant"]) / MO) for x in c["lignes"]}
        self.assertEqual(ecarts, {"b": 50, "part": -40})  # « a » est expliqué par « b »

    def test_historique_limite_et_prive(self):
        a = Analyse(str(self.maison)).lancer()
        for i in range(historique.A_GARDER + 5):
            a.fin = 1000 + i
            historique.enregistrer(self.config, a)
        self.assertEqual(len(historique.lister(self.config, a.racine)), historique.A_GARDER)
        for f in self.config.donnees.rglob("*.gz"):
            self.assertEqual(f.stat().st_mode & 0o077, 0)


class TestServeur(Base):
    def setUp(self):
        super().setUp()
        self.etat = Etat(self.config)
        self.serveur = Serveur(self.config, self.etat, "cle-de-test-0123456789")
        self.port = self.serveur.server_address[1]
        threading.Thread(target=self.serveur.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        self.addCleanup(self.serveur.server_close)
        self.addCleanup(self.serveur.shutdown)
        r, _ = self.appel("GET", "/?cle=cle-de-test-0123456789")
        self.cookie = r.getheader("Set-Cookie").split(";")[0]

    def appel(self, methode, chemin, corps=None, cookie=True, **entetes):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {k.replace("_", "-"): v for k, v in entetes.items()}
        if cookie and hasattr(self, "cookie"):
            h["Cookie"] = self.cookie
        if corps is not None and "Content-Type" not in h:
            h["Content-Type"] = "application/json"
        c.request(methode, chemin, json.dumps(corps) if isinstance(corps, dict) else corps, h)
        r = c.getresponse()
        d = r.read()
        c.close()
        return r, d

    def attendre(self):
        for _ in range(500):
            if not (self.etat.en_cours or self.etat.recherche):
                return
            time.sleep(.01)
        self.fail("trop long")

    def test_acces_refuse_sans_cle(self):
        for m, c in [("GET", "/api/etat"), ("GET", "/app.js"), ("GET", "/export.csv"), ("POST", "/api/jeter")]:
            self.assertEqual(self.appel(m, c, {} if m == "POST" else None, cookie=False)[0].status, 401, c)
        r, d = self.appel("GET", "/", cookie=False)
        self.assertIn("Clé d'accès".encode(), d)
        self.assertIsNone(self.appel("GET", "/?cle=mauvaise", cookie=False)[0].getheader("Set-Cookie"))

    def test_site_tiers_refuse(self):
        f = ecrire(self.maison / "Downloads" / "x", 10)
        corps = {"chemins": [f]}
        for entetes in ({"Origin": "https://pirate.example"}, {"Origin": "null"}, {"Sec_Fetch_Site": "cross-site"},
                        {"Host": "pirate.example"}, {"Content_Type": "text/plain"}):
            self.assertIn(self.appel("POST", "/api/jeter", corps, **entetes)[0].status, (403, 415), entetes)
        self.assertEqual(self.appel("GET", "/api/etat", Host="pirate.example:%d" % self.port)[0].status, 403)
        self.assertTrue(os.path.exists(f))

    def test_essais_limites(self):
        for _ in range(8):
            self.appel("POST", "/connexion", "cle=non", cookie=False)
        r, _ = self.appel("POST", "/connexion", "cle=cle-de-test-0123456789", cookie=False)
        self.assertIsNone(r.getheader("Set-Cookie"))
        self.assertEqual(self.appel("GET", "/api/etat")[0].status, 200)  # la session ouverte continue

    def test_demandes_bizarres(self):
        for corps in ("[1]", "pas du json", ""):
            self.assertIn(self.appel("POST", "/api/dossier", corps)[0].status, (400,))
        self.assertEqual(self.appel("POST", "/api/jeter", {"chemins": "x"})[0].status, 400)
        self.assertEqual(self.appel("GET", "/../config.py")[0].status, 404)
        self.assertEqual(self.appel("POST", "/api/analyser", {"chemin": "/etc"})[0].status, 400)  # hors racine

    def test_parcours_complet(self):
        nom = "Photos d'été \"<b>\".zip"
        f = ecrire(self.maison / "Downloads" / nom, 60 * MO)
        ecrire(self.maison / "Library" / "Mail" / "m.bin", 60 * MO)
        self.assertEqual(self.appel("POST", "/api/analyser", {"chemin": str(self.maison)})[0].status, 200)
        self.attendre()
        d = json.loads(self.appel("POST", "/api/dossier", {"chemin": str(self.maison / "Downloads")})[1])
        self.assertEqual(d["elements"][0]["nom"], nom)
        self.assertEqual(len(json.loads(self.appel("GET", "/api/gros")[1])), 2)
        self.assertIn(b"Library/Mail", self.appel("GET", "/export.csv")[1])

        vrai_verifier, vrai_mettre, maison = protections.verifier, corbeille.mettre, str(self.maison)
        with mock.patch.object(module_etat, "verifier", lambda c, k: vrai_verifier(c, k, maison)), \
                mock.patch.object(corbeille, "mettre", lambda c, k: vrai_mettre(c, k, maison, TestCorbeille.finder_refuse)):
            r = json.loads(self.appel("POST", "/api/jeter",
                                      {"chemins": [f, str(self.maison / "Library" / "Mail")]})[1])
        self.assertEqual({x["chemin"]: x["ok"] for x in r}, {f: True, str(self.maison / "Library" / "Mail"): False})
        self.assertFalse(os.path.exists(f))
        self.assertEqual(len(json.loads(self.appel("GET", "/api/gros")[1])), 1)
        self.assertEqual(self.appel("POST", "/api/remettre", {"chemin": f})[0].status, 200)
        self.assertTrue(os.path.exists(f))

    def test_annuler(self):
        ecrire(self.maison / "a.bin", 6 * MO)
        self.etat.analyser(str(self.maison))
        self.attendre()
        gardee = self.etat.analyse
        lire = Analyse._lire

        def lentement(*a):
            time.sleep(.3)
            return lire(*a)
        with mock.patch.object(Analyse, "_lire", lentement):
            self.etat.analyser(str(self.maison))
            self.appel("POST", "/api/arreter", {})
            self.attendre()
        self.assertEqual(self.etat.erreur, "Analyse annulée")
        self.assertIs(self.etat.analyse, gardee)  # les résultats précédents restent affichés

        self.etat.applis_en_cours = "…"

        def lister(avancement):
            avancement("Une")
            self.etat.arreter()
            avancement("Deux")
        with mock.patch.object(module_etat.applications, "lister", lister):
            self.etat._lister_applis()
        self.assertEqual((self.etat.erreur, self.etat.applis_en_cours), ("Mesure annulée", ""))

    def test_icone_gardee_apres_suppression(self):
        appli = self.maison / "Applications" / "Vieille appli d'été.app"
        appli.mkdir(parents=True)
        q = "/api/icone?chemin=" + urllib.parse.quote(str(appli))
        with mock.patch.object(module_etat, "EST_MAC", True), \
                mock.patch.object(macos, "icone", lambda a: b"\x89PNG-essai"):
            self.assertEqual(self.appel("GET", q, cookie=False)[0].status, 401)
            self.assertEqual(self.appel("GET", q)[1], b"\x89PNG-essai")
            appli.rmdir()
            r, d = self.appel("GET", q)
            self.assertEqual((d, r.getheader("Content-Type")), (b"\x89PNG-essai", "image/png"))
            for autre in ("/etc/passwd", "/absente.app", "x.app", ""):
                self.assertEqual(self.appel("GET", "/api/icone?chemin=" + autre)[0].status, 404)

    def test_element_contenu_dans_un_autre(self):
        self.assertEqual(Requete._chemins({"chemins": ["/a/b/c", "/a/b", "/a/bc"]}), ["/a/b", "/a/bc"])


class TestMacos(Base):
    def test_sauvegarde_identifiee(self):
        zone = self.maison / "Library" / "Application Support" / "MobileSync" / "Backup"
        for nom in ("aaa", "bbb", "ccc"):
            ecrire(zone / nom / "00" / "f", 30 * MO)
        with open(str(zone / "aaa" / "Info.plist"), "wb") as f:
            plistlib.dump({"Device Name": "iPhone d'Alex", "Product Name": "iPhone 8", "Product Version": "13.1.2",
                           "Last Backup Date": datetime(2021, 8, 29, 12, 28, 40)}, f)
        (zone / "bbb" / "Info.plist").write_bytes(b"illisible")
        c = {os.path.basename(x["chemin"]): x["sauvegarde"] for x in Analyse(str(self.maison)).lancer().conseils}
        self.assertEqual(c, {"aaa": {"appareil": "iPhone d'Alex", "modele": "iPhone 8", "version": "13.1.2",
                                     "date": 1630240120.0}, "bbb": None, "ccc": None})

    def test_acces_complet(self):
        m = str(self.maison)
        self.assertIsNone(macos.acces_complet(m))
        ecrire(self.maison / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db", 10)
        self.assertTrue(macos.acces_complet(m))
        with mock.patch("builtins.open", side_effect=PermissionError):
            self.assertFalse(macos.acces_complet(m))

    def test_volumes_internes_du_bon_disque(self):
        def v(nom, role, taille):
            return {"DeviceIdentifier": nom, "Roles": [role] if role else [], "CapacityInUse": taille}
        liste = {"Containers": [{"Volumes": [v("disk9s1", "", 99)]}, {"Volumes": [
            v("disk3s1", "System", 10), v("disk3s5", "Data", 100), v("disk3s6", "VM", 3), v("disk3s2", "Preboot", 4)]}]}
        self.assertEqual(macos._somme_internes(liste, "disk3s5"), 7)
        self.assertIsNone(macos._somme_internes(liste, "disk7"))

    def test_non_compte(self):
        self.assertIsNone(macos.non_compte(100 * MO, 200 * MO))
        with mock.patch.object(macos, "EST_MAC", True), mock.patch.object(macos, "volumes_internes", lambda: 8000 * MO), \
                mock.patch.object(macos, "instantanes", lambda: 0):
            self.assertEqual(macos.non_compte(206000 * MO, 192000 * MO),
                             {"taille": 14000 * MO, "internes": 8000 * MO, "instantanes": 0})

    @unittest.skipUnless(sys.platform == "darwin", "macOS seulement")
    def test_vraies_icones(self):
        appli = next(str(a) for a in Path("/System/Applications").glob("*.app"))
        self.assertGreater(len(macos.icone(appli)), 500)
        with mock.patch.object(macos, "_fichier_icns", lambda a: None):  # par le Finder
            self.assertGreater(len(macos.icone(appli)), 500)

    @unittest.skipUnless(sys.platform == "darwin", "macOS seulement")
    def test_vraies_commandes_macos(self):
        self.assertGreater(macos.volumes_internes(), 0)
        self.assertGreaterEqual(macos.instantanes(), 0)


class TestDemarrage(Base):
    def lancer(self, **env):
        return subprocess.run([sys.executable, "-m", "macdiskcleaner"], capture_output=True, text=True, timeout=20,
                              cwd=str(Path(__file__).resolve().parent.parent),
                              env=dict(os.environ, MDC_DONNEES=str(self.dossier / "d"), **env))

    def test_cle_obligatoire_sur_le_reseau(self):
        self.assertIn("obligatoire", self.lancer(MDC_ADRESSE="0.0.0.0").stderr)
        self.assertIn("trop courte", self.lancer(MDC_CLE="court").stderr)

    def test_linux_toujours_en_lecture_seule(self):
        with mock.patch.object(module_config, "EST_MAC", False):
            self.assertTrue(module_config.Config().lecture_seule)


if __name__ == "__main__":
    unittest.main()
