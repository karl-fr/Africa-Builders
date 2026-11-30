# Déployer TraceSon

TraceSon est un serveur Python sans dépendance (bibliothèque standard seulement) et une application web. Il convient à un poste de travail, à un serveur de l'organisme, ou à un petit boîtier.

## Ce qu'il faut

- Python 3.10 ou plus récent (testé avec 3.14).
- Un navigateur récent (Chrome, Chromium, Edge ou Firefox) sur chaque poste.
- Une connexion internet, seulement pour écouter les radios en ligne.
- De la place sur le disque : environ 6 Mo par minute de musique du catalogue (l'audio décodé est gardé dans la base) et de quoi stocker 30 jours de sauvegardes.

## Premier lancement

```
git clone git@github.com:karl-fr/traceson.git
cd traceson
./lancer.sh
```

Ouvrez http://127.0.0.1:8765 et créez le premier compte : c'est l'administrateur. Les autres comptes se créent dans **Administration, Comptes**.

## Réglages (variables d'environnement)

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `TRACESON_DONNEES` | Dossier de la base et des sauvegardes | `donnees/` à côté du serveur |
| `TRACESON_HOTE` | Adresse d'écoute. À garder sur `127.0.0.1` derrière un proxy HTTPS | `127.0.0.1` |
| `TRACESON_INACTIVITE` | Déconnexion après inactivité, en secondes | 7200 (2 h) |
| `TRACESON_SESSION_MAX_H` | Durée maximale d'une session, en heures | 12 |
| `TRACESON_RADIOS_SIMULTANEES` | Radios lues en même temps par le serveur (3 à 128) | 48 |
| `TRACESON_PROXY` | `1` derrière un proxy de confiance : lit la vraie adresse du client | désactivé |
| `TRACESON_CODE` | Code d'accès exigé pour toute visite non locale (utilisé par `telephone.sh`) | aucun |

## Sur un serveur (Linux)

1. Copiez le dossier dans `/opt/traceson` et créez un utilisateur `traceson`.
2. Copiez `deploy/traceson.service` dans `/etc/systemd/system/`, puis `sudo systemctl enable --now traceson`.
3. Pour ouvrir l'application à d'autres postes, mettez TraceSon derrière HTTPS : voir `deploy/Caddyfile.exemple`. **N'exposez jamais le port 8765 directement sur internet.** TraceSon ne gère pas HTTPS lui-même.
4. Activez `TRACESON_PROXY=1` dans le service quand le proxy est en place.

## Poste de surveillance

Un poste de surveillance est un ordinateur dont le navigateur reste ouvert sur la page **Surveillance, Surveillance continue**. C'est lui qui écoute les radios et enregistre les diffusions reconnues.

- Lancez `deploy/poste-surveillance.sh` : il ouvre TraceSon en plein écran avec les options qui empêchent le navigateur de ralentir la page.
- Dans les réglages du poste, cochez « Reprendre automatiquement quand ce poste s'ouvre ».
- Pour qu'il tourne jour et nuit, réglez `TRACESON_SESSION_MAX_H=720` : la session reste ouverte tant que la surveillance est active. Après un redémarrage de l'ordinateur, il faut se reconnecter une fois.
- Au bout de 15 minutes sans toucher l'écran, l'affichage se verrouille (mot de passe demandé) mais la surveillance continue.
- Le nombre de radios écoutées en même temps (jusqu'à 64) et la durée d'écoute se règlent sur l'écran. L'estimation de la fréquence de passage s'affiche avant de démarrer.

Capacité : chaque écoute dure quelques secondes de temps réel (20 secondes par défaut). Avec 32 radios en parallèle, environ 45 radios sont écoutées par minute. Plus il y a de radios dans la liste, plus le passage de chacune est espacé. Plusieurs postes peuvent se partager la liste.

Limites : les radios en HLS (playlist .m3u8) ne sont pas écoutées en continu. Ce n'est pas une écoute sans interruption de chaque radio, mais un échantillonnage tournant.

## Sauvegardes

- Une copie vérifiée de la base est créée au démarrage, chaque jour et à l'arrêt, dans `donnees/sauvegardes/` (30 dernières conservées).
- L'administrateur peut en créer une et la télécharger dans **Administration, Sauvegardes**.
- **Copiez ce dossier sur un autre support** (disque externe, autre machine) : une copie sur le même ordinateur ne protège pas d'une panne de cet ordinateur.
- Restauration, serveur arrêté : `python3 outils/restaurer_base.py donnees/sauvegardes/NOM.db`. L'outil garde une copie de la base remplacée.
- Mot de passe administrateur perdu : `python3 outils/recuperer_admin.py "Nom"`, serveur arrêté.

## Mise à jour

```
./arreter.sh
git pull
./lancer.sh
```

Une sauvegarde est faite à l'arrêt et au démarrage. Les tests : `python3 tests/test_serveur.py`.

## Annuaire des radios

`radios.json` contient près de 2 000 radios d'Afrique issues d'annuaires publics. Pour l'actualiser : `python3 outils/synchroniser_radios.py --dry-run`, puis sans `--dry-run`, puis redémarrez. Voir `RADIOS_SOURCES.md` pour les sources et les limites.
