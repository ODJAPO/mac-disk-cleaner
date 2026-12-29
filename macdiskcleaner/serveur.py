"""Serveur web local. Bibliothèque standard uniquement, aucune connexion sortante."""

import csv
import hmac
import io
import json
import secrets
import threading
import time
import urllib.parse
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .config import EST_MAC
from .etat import Demande, Occupe

WEB = Path(__file__).resolve().parent / "web"
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/icone.svg": ("icone.svg", "image/svg+xml"),
}
PUBLIQUES = {"/style.css", "/icone.svg"}
BOUCLE = {"127.0.0.1", "localhost", "::1"}
MAX_CORPS = 2_000_000
MAX_ECHECS = 8
PAUSE = 300

ENTETES = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self'; connect-src 'self'; form-action 'self'; "
                               "base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class Serveur(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config, etat, cle):
        self.config, self.etat, self.cle = config, etat, cle
        self.sessions = set()
        self.echecs = []
        self.verrou = threading.Lock()
        super().__init__((config.adresse, config.port), Requete)
        self.cookie = "mdc_%d" % self.server_address[1]

    def bloque(self):
        with self.verrou:
            limite = time.time() - PAUSE
            self.echecs = [t for t in self.echecs if t > limite]
            return len(self.echecs) >= MAX_ECHECS

    def essayer(self, cle):
        """Renvoie un jeton de session si la clé est bonne."""
        if self.bloque():
            return None
        if not hmac.compare_digest(cle.encode("utf-8", "replace"), self.cle.encode()):
            with self.verrou:
                self.echecs.append(time.time())
            return None
        jeton = secrets.token_urlsafe(32)
        with self.verrou:
            self.sessions.add(jeton)
        return jeton


class Requete(BaseHTTPRequestHandler):
    server_version = "MacDiskCleaner"
    sys_version = ""
    timeout = 30

    def log_message(self, *args):
        pass

    # --- réponses ---

    def _repondre(self, code, type_, corps, entetes=()):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        for nom, valeur in list(dict(ENTETES, **dict(entetes)).items()):
            self.send_header(nom, valeur)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def _json(self, donnees, code=200):
        self._repondre(code, "application/json; charset=utf-8", json.dumps(donnees).encode("ascii"))

    def _refus(self, code, message):
        self._json({"erreur": message}, code)

    def _aller(self, ou, jeton=None):
        entetes = [("Location", ou)]
        if jeton:
            entetes.append(("Set-Cookie", "%s=%s; Path=/; HttpOnly; SameSite=Strict%s" % (
                self.server.cookie, jeton, "; Secure" if self.server.config.https else "")))
        self._repondre(303, "text/plain; charset=utf-8", b"", entetes)

    # --- contrôles ---

    def _hote_accepte(self):
        """Un site extérieur ne peut pas se faire passer pour cette page (attaque par DNS)."""
        hote = self.headers.get("Host", "")
        try:
            nom = urllib.parse.urlsplit("//" + hote).hostname or ""
        except ValueError:
            return False
        return nom.lower() in BOUCLE or nom.lower() in self.server.config.hotes

    def _meme_page(self):
        """Une action ne peut venir que de la page de l'outil, jamais d'un autre site."""
        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return False
        origine = self.headers.get("Origin")
        return origine is None or urllib.parse.urlsplit(origine).netloc == self.headers.get("Host")

    def _connecte(self):
        try:
            morceau = SimpleCookie(self.headers.get("Cookie", "")).get(self.server.cookie)
        except CookieError:
            return False
        return bool(morceau) and morceau.value in self.server.sessions

    def _connexion(self, query):
        message = ""
        if self.server.bloque():
            message = "Trop d'essais. Réessaie dans 5 minutes."
        elif query == "refus=1":
            message = "Clé refusée."
        page = (WEB / "connexion.html").read_text(encoding="utf-8").replace("<!--MESSAGE-->", message)
        self._repondre(200, "text/html; charset=utf-8", page.encode("utf-8"))

    # --- requêtes ---

    def do_GET(self):
        if not self._hote_accepte():
            return self._refus(403, "Adresse refusée")
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/sante":
            return self._repondre(200, "text/plain", b"ok")
        cle = urllib.parse.parse_qs(url.query).get("cle", [""])[0]
        if url.path == "/" and cle:
            return self._aller("/", self.server.essayer(cle))
        if url.path not in PUBLIQUES and not self._connecte():
            if url.path == "/":
                return self._connexion(url.query)
            return self._refus(401, "Connexion expirée : relance l'outil")
        if url.path in PAGES:
            nom, type_ = PAGES[url.path]
            return self._repondre(200, type_, (WEB / nom).read_bytes())
        if url.path == "/export.csv":
            return self._executer(self._export)
        if url.path == "/api/icone":
            return self._executer(lambda: self._icone(urllib.parse.parse_qs(url.query).get("chemin", [""])[0]))
        lecture = {
            "/api/etat": self.server.etat.resume,
            "/api/infos": self._infos,
            "/api/gros": self.server.etat.gros,
            "/api/conseils": self.server.etat.conseils,
            "/api/applis": self.server.etat.liste_applis,
            "/api/doublons": self.server.etat.liste_doublons,
            "/api/erreurs": lambda: self.server.etat._exige_analyse().erreurs,
            "/api/corbeille": lambda: list(reversed(self.server.etat.jete)),
        }.get(url.path)
        if not lecture:
            return self._refus(404, "Introuvable")
        self._executer(lambda: self._json(lecture()))

    do_HEAD = do_GET

    def do_POST(self):
        if not self._hote_accepte() or not self._meme_page():
            self.close_connection = True
            return self._refus(403, "Demande refusée : elle ne vient pas de cette page")
        try:
            longueur = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            longueur = -1
        if not 0 <= longueur <= MAX_CORPS:
            self.close_connection = True
            return self._refus(413, "Demande trop grande")
        corps = self.rfile.read(longueur)
        type_ = self.headers.get("Content-Type", "").split(";")[0].strip().lower()

        if self.path == "/connexion":
            cle = urllib.parse.parse_qs(corps.decode("utf-8", "replace")).get("cle", [""])[0]
            jeton = self.server.essayer(cle.strip())
            return self._aller("/" if jeton else "/?refus=1", jeton)
        if not self._connecte():
            return self._refus(401, "Connexion expirée : relance l'outil")
        if type_ != "application/json":
            return self._refus(415, "Format refusé")
        try:
            d = json.loads(corps or b"{}")
            assert isinstance(d, dict)
        except (ValueError, AssertionError):
            return self._refus(400, "Demande illisible")

        etat = self.server.etat
        actions = {
            "/api/analyser": lambda: etat.analyser(d.get("chemin")),
            "/api/arreter": etat.arreter,
            "/api/dossier": lambda: etat.dossier(d.get("chemin")),
            "/api/evolution": lambda: etat.evolution(d.get("quand")),
            "/api/applis": etat.lister_applis,
            "/api/doublons": lambda: etat.chercher_doublons(int(d.get("mini") or 0)),
            "/api/jeter": lambda: etat.jeter(self._chemins(d)),
            "/api/remettre": lambda: etat.remettre(d.get("chemin")),
            "/api/montrer": lambda: etat.montrer(d.get("chemin")),
            "/api/ouvrir-corbeille": etat.ouvrir_corbeille,
            "/api/quitter": self._quitter,
        }
        action = actions.get(self.path)
        if not action:
            return self._refus(404, "Introuvable")
        self._executer(lambda: self._json(action() or {"ok": True}))

    def _executer(self, f):
        try:
            f()
        except Occupe as e:
            self._refus(409, str(e))
        except Demande as e:
            self._refus(400, str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self._refus(500, "Erreur : %s" % e)

    @staticmethod
    def _chemins(d):
        chemins = d.get("chemins")
        if not isinstance(chemins, list) or not chemins or not all(isinstance(c, str) for c in chemins):
            raise Demande("Rien à mettre à la Corbeille")
        if len(chemins) > 500:
            raise Demande("500 éléments au maximum à la fois")
        # Un élément contenu dans un autre partira avec lui.
        gardes = []
        for c in sorted(set(chemins)):
            if not any(c.startswith(g + "/") for g in gardes):
                gardes.append(c)
        return gardes

    def _icone(self, chemin):
        png = self.server.etat.icone(chemin)
        if png is None:
            return self._refus(404, "Pas d'icône")
        self._repondre(200, "image/png", png, [("Cache-Control", "private, max-age=3600")])

    def _infos(self):
        c = self.server.config
        return {"version": __version__, "mac": EST_MAC, "lecture_seule": c.lecture_seule,
                "raccourcis": self.server.etat.raccourcis(), "local": c.adresse in BOUCLE and EST_MAC}

    def _quitter(self):
        if not self._infos()["local"]:
            raise Demande("Impossible ici")
        self.server.etat.arreter()
        threading.Timer(0.3, self.server.shutdown).start()

    def _export(self):
        a = self.server.etat._exige_analyse()
        sortie = io.StringIO()
        w = csv.writer(sortie, delimiter=";")
        w.writerow(["Type", "Taille (octets)", "Chemin"])
        lignes, pile = [], [a.arbre]
        with self.server.etat.verrou:
            while pile:
                n = pile.pop()
                lignes.append(("Dossier", n.taille, n.chemin()))
                pile.extend(n.enfants.values())
            lignes += [("Fichier", g["taille"], g["chemin"]) for g in a.gros]
        lignes.sort(key=lambda x: -x[1])
        for type_, taille, chemin in lignes[:20000]:
            # Un nom commençant par = + - @ serait pris pour une formule ; ici tout commence par « / ».
            w.writerow([type_, taille, chemin])
        self._repondre(200, "text/csv; charset=utf-8",
                       b"\xef\xbb\xbf" + sortie.getvalue().encode("utf-8", "replace"),
                       [("Content-Disposition", 'attachment; filename="place-disque.csv"')])
