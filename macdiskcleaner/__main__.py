"""Démarrage : python3 -m macdiskcleaner"""

import errno
import json
import os
import secrets
import signal
import sys
import threading
import urllib.request
import webbrowser

from . import __version__
from .config import Config
from .etat import Etat
from .serveur import BOUCLE, Serveur


def _deja_lance(fichier):
    """Adresse de l'outil s'il tourne déjà, pour rouvrir la page au lieu d'en lancer un second."""
    try:
        d = json.loads(fichier.read_text())
        ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = "http://127.0.0.1:%d" % d["port"]
        with ouvreur.open(base + "/sante", timeout=2) as r:
            if r.read() == b"ok" and r.headers.get("Server", "").startswith("MacDiskCleaner"):
                return "%s/?cle=%s" % (base, d["cle"])
    except Exception:
        pass
    return None


def main():
    config = Config()
    local = config.adresse in BOUCLE
    if config.cle and len(config.cle) < 16:
        sys.exit("MDC_CLE est trop courte : 16 caractères au minimum.")
    if not local and not config.cle:
        sys.exit("MDC_CLE est obligatoire quand l'outil est accessible depuis le réseau.\n"
                 "Pour en créer une : python3 -c \"import secrets; print(secrets.token_urlsafe(24))\"")

    navigateur = local and not config.cle
    fichier = config.dossier_donnees() / "en-cours.json"
    if navigateur:
        url = _deja_lance(fichier)
        if url:
            print("MacDiskCleaner tourne déjà : je rouvre la page.")
            webbrowser.open(url)
            return

    cle = config.cle or secrets.token_urlsafe(24)
    etat = Etat(config)
    premier = config.port
    while True:
        try:
            serveur = Serveur(config, etat, cle)
            break
        except OSError as e:
            if e.errno != errno.EADDRINUSE or not navigateur or config.port >= premier + 20:
                sys.exit("Impossible d'ouvrir le port %d : %s" % (config.port, e.strerror))
            config.port += 1  # port pris par un autre logiciel : on essaie le suivant

    port = serveur.server_address[1]
    print("MacDiskCleaner %s — http://%s:%d" % (__version__, config.adresse, port), flush=True)
    if navigateur:
        fd = os.open(str(fichier), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"port": port, "cle": cle}, f)
        url = "http://127.0.0.1:%d/?cle=%s" % (port, cle)
        print("Tout reste sur ce Mac. Si la page ne s'ouvre pas, copie cette adresse :\n%s" % url)
        print("Pour quitter : bouton « Quitter » dans la page, ou ferme cette fenêtre.", flush=True)
        if os.environ.get("MDC_SANS_NAVIGATEUR") != "1":
            threading.Timer(0.5, webbrowser.open, [url]).start()

    def fin(*_):
        threading.Thread(target=serveur.shutdown).start()

    signal.signal(signal.SIGTERM, fin)
    signal.signal(signal.SIGINT, fin)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, fin)
    try:
        serveur.serve_forever(poll_interval=0.2)
    finally:
        serveur.server_close()
        if navigateur:
            try:
                fichier.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
