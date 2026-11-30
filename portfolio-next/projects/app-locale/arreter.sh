#!/usr/bin/env bash
# Arrête le serveur TraceSon s'il tourne déjà (par exemple resté ouvert dans un autre terminal).
# Usage : ./arreter.sh          (port 8765, celui de lancer.sh)
#         ./arreter.sh 8790     (un autre port)
# Ne coupe que les programmes "serveur.py" de TraceSon, jamais un autre programme qui
# utiliserait le même port. Les données (donnees/) ne sont pas touchées ; les personnes
# connectées devront se reconnecter au prochain lancement.
PORT="${1:-8765}"
case "$PORT" in ''|*[!0-9]*) echo "Port incorrect : $PORT"; exit 2;; esac

pids_du_port() {
  if command -v ss >/dev/null 2>&1; then
    ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u
  elif command -v fuser >/dev/null 2>&1; then
    fuser -n tcp "$PORT" 2>/dev/null | tr -s ' ' '\n' | grep -E '^[0-9]+$'
  elif command -v lsof >/dev/null 2>&1; then
    lsof -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | sort -u
  fi
}

TROUVES=""; AUTRE=0
for p in $(pids_du_port); do
  cmd="$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null)"
  case "$cmd" in
    *serveur.py*) TROUVES="$TROUVES $p"; echo "Serveur TraceSon trouvé sur le port $PORT (processus $p).";;
    *) echo "Le port $PORT est utilisé par un autre programme (processus $p : ${cmd:-inconnu}). Je n'y touche pas."; AUTRE=1;;
  esac
done

# Un lien téléphone (cloudflared) resté ouvert vers ce port est coupé aussi.
for p in $(pgrep -x cloudflared 2>/dev/null); do
  cmd="$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null)"
  case "$cmd" in
    *"127.0.0.1:$PORT"*|*"localhost:$PORT"*) TROUVES="$TROUVES $p"; echo "Lien téléphone (cloudflared) trouvé, processus $p.";;
  esac
done

if [ -z "$TROUVES" ]; then
  echo "Aucun serveur TraceSon ne tourne sur le port $PORT."
  [ "$AUTRE" = 1 ] && exit 1
  exit 0
fi

kill $TROUVES 2>/dev/null
for i in $(seq 1 120); do
  RESTE=""
  for p in $TROUVES; do kill -0 "$p" 2>/dev/null && RESTE="$RESTE $p"; done
  [ -z "$RESTE" ] && break
  sleep 0.5
done
if [ -n "$RESTE" ]; then
  echo "Arrêt forcé :$RESTE"
  kill -9 $RESTE 2>/dev/null
  sleep 0.5
fi
if [ -n "$(pids_du_port)" ]; then echo "Le port $PORT est encore occupé."; exit 1; fi
echo "Serveur arrêté. Pour le relancer : ./lancer.sh"
