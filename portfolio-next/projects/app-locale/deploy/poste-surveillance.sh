#!/usr/bin/env bash
# Poste de surveillance : ouvre TraceSon en plein écran dans un navigateur qui ne ralentit pas la page cachée.
# À lancer au démarrage de la session (voir DEPLOIEMENT.md). Le serveur doit déjà tourner.
URL="${1:-http://127.0.0.1:8765/index.html}"
NAV="$(command -v chromium || command -v chromium-browser || command -v google-chrome || true)"
if [ -z "$NAV" ]; then echo "Installez Chrome ou Chromium."; exit 1; fi
exec "$NAV" --kiosk --app="$URL" \
  --autoplay-policy=no-user-gesture-required \
  --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows \
  --no-first-run --noerrdialogs --disable-session-crashed-bubble
