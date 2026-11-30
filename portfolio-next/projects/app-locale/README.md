# TraceSon

Relevé automatique des diffusions musicales : TraceSon écoute des radios en ligne d'Afrique, reconnaît les œuvres d'un catalogue par empreinte acoustique et tient le registre des diffusions (œuvre, artiste, station, date, durée), en PDF et en CSV.
Projet de l'équipe Epitech Bénin pour le Hackathon IA et Musique, SIMA 2026.

**Version 1.0** : surveillance continue de dizaines de radios en parallèle, tableau de bord, comptes avec rôles (administrateur, agent, lecteur), journal d'audit, sauvegardes, catalogue partagé entre les postes.
Reste à faire : les boîtiers installés chez les diffuseurs, les radios HLS en continu, et la validation avec de vraies diffusions (voir `FIABILITE.md`).

## Documents

- `GUIDE_UTILISATEUR.md` : utiliser TraceSon au quotidien.
- `DEPLOIEMENT.md` : installer, régler, sauvegarder, mettre un poste de surveillance en place.
- `SECURITE.md` : ce qui est protégé, ce qui ne l'est pas.
- `FIABILITE.md` : ce qui a été mesuré, avec ses limites.
- `RADIOS_SOURCES.md` : d'où vient l'annuaire des radios.
- `tests/` : `python3 tests/test_serveur.py`.

## Lancer (comme sur le poste d'origine)

Il faut Python 3 et un navigateur (Chrome ou Firefox). Aucune installation de paquet.

```
git clone <adresse du dépôt>
cd <dossier>
./lancer.sh
```

Le site s'ouvre sur http://127.0.0.1:8765. Au premier lancement, créez le premier compte (administrateur).

Le serveur ajoute des règles navigateur contre l'intégration dans une page tierce, les scripts et connexions externes, et l'usage de la caméra ou de la géolocalisation. Le micro reste autorisé pour la surveillance audio. L'interface comporte encore des scripts et styles intégrés pour fonctionner en un seul fichier : la politique les autorise, donc ces en-têtes ne remplacent pas une revue de sécurité avant déploiement public.

Le lecteur HLS utilise une copie locale de hls.js 1.7.3 (`lib/hls/`, licence MIT) et un relais signé des playlists et segments limité aux radios du catalogue. La surveillance HLS capture le son du lecteur dans le navigateur avant de le comparer au catalogue; elle dépend de la prise en charge de HLS, Web Audio et MediaRecorder par le navigateur. Cette lecture et cette analyse doivent encore être validées sur les navigateurs et les flux HLS ciblés avant une mise en vente.

- `./arreter.sh` arrête le serveur, `./relancer.sh` le relance.
- La liste de radios en ligne et l'écoute demandent une connexion internet.
- Les comptes et le catalogue partagé sont dans `donnees/traceson.db`, créé au premier lancement. Ce dossier n'est pas dans le dépôt.
- Le serveur conserve les échantillons audio décodés utilisés pour la reconnaissance dans `donnees/traceson.db` (le fichier MP3/AAC d'origine n'est pas conservé). La base grandit avec le catalogue. Il crée une sauvegarde SQLite vérifiée au démarrage, chaque jour et à l'arrêt propre ; ces opérations mettent à jour la même copie quotidienne et les 30 dernières dates sont conservées dans `donnees/sauvegardes/`. Une marge de 100 Mo est requise pour créer la copie. Copiez régulièrement ce dossier sur un autre support : les sauvegardes du même ordinateur ne protègent pas contre sa panne.
- L'annuaire radio se simule avec `python3 outils/synchroniser_radios.py --dry-run` et s'actualise avec `python3 outils/synchroniser_radios.py`. Redémarrez ensuite TraceSon pour recharger la liste. Voir `RADIOS_SOURCES.md` pour la couverture et les limites.
- Pour restaurer une copie, arrêtez TraceSon puis lancez `python3 outils/restaurer_base.py donnees/sauvegardes/NOM_DU_FICHIER.db`. Le script garde une copie de la base remplacée avant de restaurer.
- Si l'unique administrateur a oublié son mot de passe, arrêtez TraceSon puis lancez `python3 outils/recuperer_admin.py "Nom de l'administrateur"`. L'outil crée une sauvegarde de précaution et impose un nouveau mot de passe à la prochaine connexion. Ajoutez `--port 8766` si TraceSon utilise un autre port.
- Les appareils partagent le catalogue mais doivent recharger la page pour voir les changements d'un autre agent.
- Les morceaux d'exemple (`morceaux/`) ne sont pas dans le dépôt : voir `morceaux/LISEZMOI.txt`. Sans eux, le bouton de démonstration ne charge rien, mais le dépôt de vos propres morceaux marche.

Voir `LISEZMOI.txt` pour le détail des fonctions.
