#!/usr/bin/env bash
# Lance TraceSon en local. Aucune connexion internet n'est nécessaire.
# Ouvre http://127.0.0.1:8765 : à cette adresse, le micro du navigateur est autorisé.
cd "$(dirname "$0")" || exit 1
PORT=8765
URL="http://127.0.0.1:$PORT/index.html"
# Déjà lancé (par exemple dans un autre terminal) : on ouvre simplement la page.
if python3 - "$PORT" <<'PY'
import socket, sys
s = socket.socket(); s.settimeout(0.5)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
then
  echo "TraceSon tourne déjà sur http://127.0.0.1:$PORT : ouverture de la page."
  xdg-open "$URL" >/dev/null 2>&1 || true
  exit 0
fi
echo "TraceSon : http://127.0.0.1:$PORT  (Ctrl+C pour arrêter)"
( sleep 1; xdg-open "$URL" >/dev/null 2>&1 || true ) &
exec python3 serveur.py "$PORT"
