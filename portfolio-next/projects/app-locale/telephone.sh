#!/usr/bin/env bash
# Donne un lien https pour ouvrir TraceSon sur un téléphone, avec un tunnel Cloudflare
# « rapide » : aucun compte, aucune carte, aucune configuration. Le lien change à chaque lancement.
# Un code d'accès est demandé sur le téléphone (mot de passe, le nom d'utilisateur est libre).
#
# À savoir :
#  - Le lien est en https : le micro du téléphone fonctionne.
#  - Le catalogue et les comptes sont ceux du serveur de ce PC : le téléphone voit les vraies données.
#    Pour limiter le risque, TraceSon coupe dans ce mode les coordonnées des artistes et le
#    téléchargement des sauvegardes. Voir SECURITE.md avant d'y mettre de vraies données.
#  - Le lien est public tant que ce script tourne : toute personne qui le connaît ET connaît le code
#    d'accès ET un mot de passe de compte peut entrer. Ne le partagez pas.
#  - Chaque lancement donne une autre adresse. Ce PC doit rester allumé et connecté. Ctrl+C coupe le lien.
cd "$(dirname "$0")" || exit 1
PORT=8765
if [ "${1:-}" != "--oui" ]; then
  echo "Ce script ouvre TraceSon sur INTERNET avec un lien temporaire (voir SECURITE.md)."
  printf "Continuer ? Tapez oui pour confirmer : "; read -r REP
  [ "$REP" = "oui" ] || { echo "Annulé."; exit 1; }
fi
CF="$(command -v cloudflared || true)"
if [ -z "$CF" ] && [ -x "$HOME/.local/bin/cloudflared" ]; then CF="$HOME/.local/bin/cloudflared"; fi
if [ -z "$CF" ]; then
  ARCH="$(uname -m)"; case "$ARCH" in x86_64) A=amd64;; aarch64|arm64) A=arm64;; *) echo "Architecture $ARCH non gérée : installez cloudflared à la main."; exit 1;; esac
  mkdir -p "$HOME/.local/bin"
  echo "Téléchargement de cloudflared (outil officiel Cloudflare)..."
  curl -fL -o "$HOME/.local/bin/cloudflared" "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$A" || { echo "Téléchargement impossible."; exit 1; }
  chmod +x "$HOME/.local/bin/cloudflared"; CF="$HOME/.local/bin/cloudflared"
fi

# Un serveur TraceSon sans code ne doit jamais être exposé : on vérifie.
CODE_HTTP="$(curl -s -o /dev/null -m 2 -w '%{http_code}' -H 'Host: test.trycloudflare.com' -H 'Cf-Ray: 0' "http://127.0.0.1:$PORT/index.html" || true)"
PIDS=""
cleanup() { [ -n "$PIDS" ] && kill $PIDS 2>/dev/null; echo; echo "Lien coupé."; }
trap cleanup EXIT INT TERM
if [ "$CODE_HTTP" = "200" ]; then
  echo "Un serveur TraceSon SANS code d'accès tourne déjà sur le port $PORT."
  echo "Arrêtez-le (Ctrl+C dans son terminal, ou : fuser -k $PORT/tcp) puis relancez ce script."; PIDS=""; exit 1
fi
CODE="$(python3 -c 'import secrets;print("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8)))')"
if [ "$CODE_HTTP" = "401" ]; then
  echo "Un serveur TraceSon protégé tourne déjà. Son code a été choisi au lancement précédent : arrêtez-le"
  echo "(fuser -k $PORT/tcp) puis relancez ce script pour obtenir un nouveau code."; PIDS=""; exit 1
fi
TRACESON_CODE="$CODE" python3 serveur.py "$PORT" >/dev/null 2>&1 &
PIDS="$!"
sleep 1
LOG="$(mktemp)"
"$CF" tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" >"$LOG" 2>&1 &
PIDS="$PIDS $!"
URL=""
for _ in $(seq 1 45); do
  URL="$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" | head -1)"
  [ -n "$URL" ] && break
  sleep 1
done
if [ -z "$URL" ]; then
  echo "Le lien n'a pas pu être créé. Dernières lignes de cloudflared :"; tail -5 "$LOG"
  echo "Vérifiez la connexion internet (certains réseaux bloquent les tunnels)."; rm -f "$LOG"; exit 1
fi
sleep 3
echo
echo "=========================================================="
echo "  Ouvrez ce lien sur le téléphone :"
echo "     $URL/index.html"
echo "  Quand le téléphone demande un mot de passe :"
echo "     Nom d'utilisateur : n'importe lequel"
echo "     Mot de passe      : $CODE"
echo "=========================================================="
echo "Sur le téléphone : créez le compte administrateur, puis utilisez"
echo "« Charger la démonstration » pour avoir des morceaux et tester le micro."
echo "Ctrl+C ici coupe le lien. Un nouveau lancement donne un nouveau lien."
wait
