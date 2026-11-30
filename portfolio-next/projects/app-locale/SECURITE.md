# Sécurité de TraceSon

Ce document dit ce que TraceSon protège, et ce qu'il ne protège pas.

## Ce qui est en place

- **Comptes et rôles**, contrôlés par le serveur : administrateur, agent, lecteur (consultation seule). Un lecteur ne peut ni modifier une donnée, ni lancer une surveillance, ni voir les coordonnées d'un artiste.
- **Mots de passe** : jamais gardés en clair, dérivés avec PBKDF2 (150 000 itérations, sel aléatoire). Longueur minimale : 8 caractères. Un compte créé ou réinitialisé par l'administrateur doit changer son mot de passe à la première connexion.
- **Essais de connexion limités** : 5 échecs, puis 30 secondes d'attente, par adresse.
- **Sessions** : cookie `HttpOnly` et `SameSite=Strict` (et `Secure` derrière HTTPS), expiration après inactivité (2 h par défaut) et durée maximale. Désactiver un compte ferme ses sessions.
- **Journal d'audit** : connexions (réussies et refusées), comptes créés ou modifiés, mots de passe changés, suppressions, imports, sauvegardes, réglages. Les mots de passe n'y figurent jamais. Consultable par l'administrateur.
- **Coordonnées des artistes** (téléphone, numéro de pièce) : masquées pour les agents et les lecteurs. Chaque consultation par un administrateur est enregistrée.
- **Sauvegardes** vérifiées (contrôle d'intégrité), automatiques, 30 jours.
- **Base inaccessible par HTTP** : le dossier `donnees/`, les fichiers `.py` et `.db` ne sont jamais servis.
- **Relais des radios** : le serveur n'accepte que les radios de `radios.json`, refuse les adresses privées ou locales, bloque les redirections vers l'intérieur et épingle l'adresse vérifiée (protection contre le détournement du serveur vers le réseau interne).
- **En-têtes de sécurité** : politique de contenu (CSP), pas d'intégration dans une autre page, pas de cache, `nosniff`, accès caméra et géolocalisation refusés. Le micro reste autorisé pour la surveillance audio.

## Accès à distance

- `telephone.sh` ouvre un lien internet temporaire (tunnel Cloudflare) avec un code d'accès en plus du compte. Dans ce mode, TraceSon **coupe** les coordonnées des artistes et le téléchargement des sauvegardes. N'y mettez pas de vraies données sans avoir évalué le risque.
- Pour un accès durable, utilisez un reverse proxy HTTPS (`deploy/Caddyfile.exemple`) et un pare-feu. TraceSon n'a pas de HTTPS intégré : n'exposez jamais son port directement.

## Ce qui n'est pas fait

- Pas d'authentification à deux facteurs.
- Pas de chiffrement de la base sur le disque : protégez l'ordinateur (chiffrement du disque, accès physique).
- La politique de contenu garde `'unsafe-inline'` pour les scripts et les styles, car l'application tient dans une page qui contient son propre code. Elle limite les connexions et les sources externes, mais ne remplace pas une revue de sécurité avant un déploiement public.
- Pas de test d'intrusion indépendant à ce jour.
- Les sauvegardes sont sur le même ordinateur par défaut : copiez-les ailleurs.

## Recommandations avant un usage réel

1. Créez un compte par personne, avec le rôle le plus faible qui suffit.
2. Changez le mot de passe de l'administrateur et gardez-le en lieu sûr.
3. Activez le chiffrement du disque du serveur.
4. Copiez `donnees/sauvegardes/` sur un autre support, chaque semaine au moins.
5. Relisez le journal d'audit après chaque changement d'équipe.
6. Faites relire cette installation par une personne compétente avant de l'ouvrir hors du réseau de l'organisme.

## Signaler une faille

Écrivez à l'équipe du projet (Epitech Bénin) avant toute divulgation publique.
