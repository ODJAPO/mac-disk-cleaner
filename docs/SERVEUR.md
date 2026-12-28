# MacDiskCleaner sur un serveur Linux

L'outil montre la place occupée **sur le serveur**. Il n'efface rien : le mode Corbeille n'existe que sur Mac, et le disque est monté en lecture seule. L'onglet « Ménage conseillé » donne les commandes de nettoyage.

## Démarrer avec Docker

```bash
cp .env.exemple .env
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # à coller dans .env, après MDC_CLE=
chmod 600 .env
docker compose up -d --build
```

La page n'est ouverte que sur le serveur lui-même (`127.0.0.1:8765`) : aucun port à ouvrir dans le pare-feu. Pour y accéder depuis un autre ordinateur :

```bash
ssh -N -L 8765:127.0.0.1:8765 utilisateur@serveur
```

puis ouvrir <http://localhost:8765> et saisir la clé. Si MacDiskCleaner tourne déjà sur cet ordinateur, utiliser un autre port : `-L 9765:127.0.0.1:8765`, puis <http://localhost:9765>.

Pour arrêter et tout retirer : `docker compose down -v`.

### Serveur sans accès à Docker Hub pendant la construction

Télécharger l'image de base à part, lui donner un nom local, puis :

```bash
docker build --pull=false --build-arg IMAGE_PYTHON=<nom-local> -t mac-disk-cleaner:4.0.0 .
docker compose up -d --no-build
```

## Ce que le conteneur peut voir

`/:/hote:ro` et `DAC_READ_SEARCH` lui permettent de lire tout le disque, fichiers confidentiels compris. L'outil n'affiche que des noms et des tailles, mais la recherche de doublons lit le contenu des fichiers. Pour limiter, remplacer cette ligne de `compose.yaml` par les seuls dossiers utiles :

```yaml
      - /home:/hote/home:ro
      - /srv:/hote/srv:ro
```

Chaque partition ou disque monté est ignoré par défaut quand on analyse le dossier qui le contient : l'analyser en saisissant son propre chemin, par exemple `/hote/home`.

## Derrière un serveur web

Ne pas exposer l'outil sur Internet. Pour un accès par un nom local avec certificat, placer un serveur web (Caddy, nginx) devant, en gardant l'en-tête `Host`, et ajouter dans `.env` :

```bash
MDC_HOTES=disque.exemple.lan
MDC_HTTPS=1
```

## Réglages

| Variable | Rôle | Par défaut |
| --- | --- | --- |
| `MDC_CLE` | Clé d'accès, 16 caractères au minimum. Obligatoire hors de `127.0.0.1` | aléatoire |
| `MDC_ADRESSE`, `MDC_PORT` | Adresse et port d'écoute | `127.0.0.1`, `8765` |
| `MDC_HOTES` | Noms acceptés dans la barre d'adresse, en plus de `localhost` | aucun |
| `MDC_HTTPS` | `1` si la page est servie en HTTPS | `0` |
| `MDC_RACINE` | L'analyse ne sort jamais de ce dossier | `/` |
| `MDC_DONNEES` | Où garder l'historique des tailles | dossier de l'utilisateur |
| `MDC_LECTURE_SEULE` | `1` pour désactiver la Corbeille sur Mac | `0` |
