# Guide d'utilisation de TraceSon

TraceSon relève ce qui passe à la radio : il écoute des radios en ligne, reconnaît les œuvres de votre catalogue et tient le registre des diffusions.

## 1. Se connecter

Ouvrez l'adresse de TraceSon. Au tout premier lancement, créez le compte administrateur. Les autres personnes reçoivent un compte et un mot de passe temporaire de l'administrateur, et choisissent leur mot de passe à la première connexion. L'écran se verrouille après 15 minutes sans activité.

Trois rôles existent : **administrateur** (tout), **agent** (ajouter des œuvres, surveiller, consulter), **lecteur** (consultation seule).

## 2. Ajouter des œuvres au catalogue

**Ajouter des œuvres** (menu de gauche) : choisissez ou créez l'artiste, puis déposez les fichiers audio (MP3, WAV, M4A, OGG, jusqu'à 25 minutes chacun). TraceSon compare chaque œuvre à tout le catalogue : un enregistrement déjà présent ou très ressemblant est signalé, et vous décidez quoi faire.

Un seul enregistrement par œuvre suffit. Plus le fichier est proche de ce qui passe à la radio (version radio, pas un remix), mieux la reconnaissance fonctionne.

## 3. Surveiller des radios

**Surveillance, Surveillance continue** :

1. Choisissez les radios : filtrez par pays, cherchez par nom, cochez, ou utilisez « Tout choisir (liste affichée) ». Les radios marquées HLS ne sont pas prises en charge en continu.
2. Réglez le poste si besoin : durée d'une écoute (20 secondes par défaut), nombre de radios en même temps, pause entre deux passages. Une phrase indique la fréquence de passage de chaque radio.
3. Cliquez sur **Démarrer la surveillance**. Gardez la fenêtre ouverte sur le poste.

Chaque œuvre reconnue apparaît dans « Dernières détections » et est ajoutée à la traçabilité, avec la station, la date et l'heure. « Verrouiller l'affichage » masque l'écran sans arrêter la surveillance.

Autres onglets : **Enregistrements** (analyser un fichier de radio, de télévision ou de lieu public, ou le micro) et **Écouter une radio** (entendre une radio de l'annuaire et tester son flux).

## 4. Consulter la traçabilité

**Traçabilité** : un document par mois, avec un tableau (musique, artiste, station, date, durée, statut). Cherchez, filtrez par station ou artiste, triez en cliquant sur un titre de colonne, exportez la vue en CSV, téléchargez le PDF. **Clôturer ce mois** (administrateur) garde le PDF et ouvre un nouveau document.

Une même musique jouée plusieurs fois par la même station tient sur une ligne : sa durée est cumulée.

Statuts : **Reconnue** (détection automatique, retenue d'office), **Contrôlée** (un agent a écouté le passage et l'a validé). Un agent peut écarter une détection fausse : elle n'est plus comptée. Pour cela, dans « Enregistrements », chaque détection a une coche et une croix.

## 5. Le tableau de bord

Diffusions des dernières 24 heures et des 7 derniers jours, graphique par jour, œuvres et radios les plus actives, et les alertes : aucune surveillance en cours, ressemblances à examiner, sauvegarde ancienne.

## 6. Administration (administrateurs)

- **Comptes** : créer, changer le rôle, désactiver, donner un nouveau mot de passe temporaire.
- **Journal** : qui a fait quoi, et quand.
- **Sauvegardes** : en créer une, télécharger les copies.
- **État du système** : version, espace disque, taille de la base, nombre de sessions.
- **Réglages** : nom de l'organisme, mode démonstration, liste de radios partagée entre les postes.

## 7. Ce que TraceSon ne fait pas

- Il reconnaît l'enregistrement lui-même : une reprise réenregistrée, un remix ou un live ne sont pas reconnus tant qu'ils ne sont pas dans le catalogue. Il ne juge pas une mélodie.
- Chaque radio est écoutée quelques secondes à tour de rôle : ce n'est pas une écoute sans interruption.
- L'annuaire des radios vient de sources publiques : il n'est pas exhaustif, et un flux peut être coupé.
- Les droits d'écoute des flux sont à confirmer avec chaque diffuseur avant un usage commercial.

## 8. En cas de problème

- « Serveur injoignable » en bas du menu : le serveur ne répond pas. Relancez `./lancer.sh`.
- Une radio reste « Erreur » ou « Hors service » : son flux est coupé ou refuse la connexion. Elle est retentée avec un délai croissant.
- Mot de passe administrateur perdu : voir `DEPLOIEMENT.md`.
