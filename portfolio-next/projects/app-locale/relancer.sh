#!/usr/bin/env bash
# Arrête le serveur TraceSon s'il tourne déjà, puis le relance. Utile après une mise à jour.
cd "$(dirname "$0")" || exit 1
./arreter.sh "${1:-8765}" || exit 1
exec ./lancer.sh
