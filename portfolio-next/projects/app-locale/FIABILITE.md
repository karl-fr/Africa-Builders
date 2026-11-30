# Fiabilité de TraceSon : ce qui est mesuré, ce qui ne l'est pas

Ce document sépare les mesures réelles des estimations. Il ne contient aucun chiffre non mesuré présenté comme acquis.

## 1. Mesures de reconnaissance (banc d'essai)

Les résultats détaillés sont dans `benchmark/README.md` (mesures du 6 novembre 2026, 9 morceaux, dégradations simulées) :

- bon morceau retrouvé 536 fois sur 540 dans 10 conditions dégradées, aucun mauvais morceau ;
- 216 requêtes sur un morceau absent du catalogue : aucune fausse détection ;
- temps d'une requête stable (58 à 65 ms) de 9 à 63 morceaux dans l'index.

## 2. Écoute de vraies radios en continu (9 novembre 2026)

Essai avec Chrome piloté par script, sur 220 radios africaines réelles, catalogue de 9 morceaux, seuil automatique, 15 minutes (`soak2`).

| Mesure | Valeur |
| --- | --- |
| Passages d'écoute terminés | 321 |
| Radios écoutées au moins une fois | 197 sur 220 |
| Radios en erreur (flux mort, refus, délai) | 89 sur 220 à la fin de l'essai |
| Fenêtres analysées (8 s) | 4 638 |
| Détections acceptées | 0 |
| Plus haut score observé sur une fenêtre | 6 (seuil automatique : 8 ou plus) |

Répartition des meilleurs scores par fenêtre : 0 : 29, 1 : 561, 2 : 2 317, 3 : 1 576, 4 : 119, 5 : 26, 6 : 10.

Lecture honnête :

- Aucun morceau du catalogue n'était diffusé de façon connue pendant l'essai. Il mesure donc les **fausses détections**, pas les vraies. Le résultat (zéro) est cohérent, mais 4 638 fenêtres ne suffisent pas pour donner un taux par heure.
- Un premier essai plus court avait produit une détection faible de score 8. Le seuil automatique dépend maintenant de la taille du catalogue. La formule a été calibrée sur ces essais et sur le banc d'essai : c'est une extrapolation pour des catalogues plus grands, pas une mesure.
- Un troisième essai (`soak3`, parallélisme 48) s'est bloqué après 3 minutes (196 passages, 23 radios en erreur) et n'a pas été exploitable. Le débit de 45 écoutes par minute mesuré à 32 radios en parallèle vient d'un essai séparé et dépend de la machine et du réseau.

## 3. Ce qui n'est pas mesuré

1. **Vraies détections sur de vraies diffusions.** Aucune radio partenaire n'a fourni son journal de diffusion. C'est la mesure la plus importante qui manque.
2. **Catalogues de plus de 9 morceaux en écoute réelle.** Le banc d'essai monte à 63 morceaux (variantes des mêmes 9), la capacité annoncée est extrapolée.
3. **Flux HLS en écoute continue** : non pris en charge dans ce mode.
4. **Fonctionnement 24 h sur 24, plusieurs jours** : jamais testé.
5. **Autres navigateurs** que Chrome.
6. **Reprises, lives, remix refaits** : non reconnus (même enregistrement uniquement).
7. **Dégradations réelles** (micro, maquis) : seules des dégradations simulées sont testées.

## 4. Validation humaine

Chaque détection est enregistrée avec son score. L'agent peut la valider ou l'écarter, et les détections de score faible sont listées à part. Les rapports exportés indiquent que les données de démonstration sont des simulations.

## 5. Recommandation

Avant toute facturation, faire un pilote d'un à deux mois avec une radio partenaire : comparer le registre de TraceSon à son journal de diffusion officiel pour mesurer précision (détections justes) et rappel (diffusions manquées) sur des données réelles.
