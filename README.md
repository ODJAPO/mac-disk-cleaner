# MacDiskCleaner

Montre ce qui prend de la place sur un Mac, et aide à faire le tri sans risque. Fonctionne aussi sur un serveur Linux, en lecture seule.

Tout se passe sur la machine : aucune connexion sortante, aucune dépendance à installer en dehors de Python 3.8 ou plus récent.

## Installer sur un Mac

Dans le Terminal, coller cette ligne :

```bash
curl -fsSL https://raw.githubusercontent.com/ODJAPO/mac-disk-cleaner/main/installer.sh | bash
```

Ensuite, ouvrir **MacDiskCleaner** avec Spotlight. L'installeur indique où il l'a placé : `~/Applications`, ou `/Applications` si ce dossier n'est pas accessible. Une fenêtre du Terminal s'ouvre, puis la page dans le navigateur. Pour arrêter : bouton « Quitter » de la page.

La même ligne sert à mettre à jour. Pour désinstaller, mettre à la Corbeille `MacDiskCleaner` et `MacDiskCleaner.app` dans ce même dossier, ainsi que `~/Library/Application Support/MacDiskCleaner` (historique des tailles).

Sans installer : télécharger le code, puis `bash MacDiskCleaner.command`.

### Autorisations macOS

- **Accès aux dossiers** (Bureau, Documents…) : macOS les demande au premier passage.
- **Contrôler le Finder** : demandé à la première mise à la Corbeille.
- **Accès complet au disque** (facultatif) : sans lui, Mail, Messages ou la Corbeille ne sont pas comptés. Réglages Système > Confidentialité et sécurité > Accès complet au disque > Terminal.

## Ce qu'on y trouve

| Onglet | Contenu |
| --- | --- |
| Explorer | Carte et liste des dossiers, à parcourir jusqu'au fichier |
| Ménage conseillé | Caches, projets de code, sauvegardes d'iPhone (appareil et date), installeurs, Docker… avec le niveau de risque |
| Gros fichiers | Plus de 50 Mo, par taille ou par ancienneté |
| Applications | Logo, taille, données associées et dernière ouverture |
| Doublons | Fichiers au contenu strictement identique |
| Évolution | Ce qui a grossi depuis une analyse précédente du même dossier |
| Corbeille | Ce qui vient d'être retiré, avec retour en arrière |

Les tailles sont celles réellement occupées sur le disque : un fichier resté dans iCloud ne compte pas, un fichier à plusieurs noms compte une fois. L'analyse de tout le Mac indique aussi la place non comptée et ses causes. Les unités sont celles du Finder (1 Go = 1 milliard d'octets).

## Sécurité

- **Jamais de suppression définitive** : tout passe par la Corbeille.
- **Tout est bloqué sauf exception** : le système, les réglages, la photothèque, les données des applications et les dossiers de base (Bureau, Documents…) ne peuvent pas être retirés. Les règles sont dans [`protections.py`](macdiskcleaner/protections.py).
- **La page n'est accessible qu'avec une clé** créée à chaque lancement, et refuse les demandes venant d'un autre site.

## Sur un serveur

Voir [docs/SERVEUR.md](docs/SERVEUR.md). L'outil analyse alors le disque **du serveur**, pas celui du Mac.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Licence

[MIT](LICENSE)
