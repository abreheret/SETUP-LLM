#!/bin/zsh
# Change le modele actif : met a jour le profil par defaut de models.conf, redemarre le service et
# attend que le nouveau modele reponde (5 min au plus). Repasse en mode LLM si le Mac est en mode
# diffusion (voir mode.sh).
# Usage : /Users/amaury/DEV/SETUP-LLM/switch.sh <flash|27b|27b-dspark>
# Aussi lance par tools/mode-server.py (liste "Profils du serveur" des pages web). Pendant le
# changement, le verrou de mode.sh (logs/mode.lock) refuse une autre bascule.
set -euo pipefail

CONF=/Users/amaury/DEV/SETUP-LLM/models.conf
LABEL=fr.local.llm-server
source $CONF

if [[ $# -ne 1 ]] || ! (( ${PROFILES[(Ie)$1]} )); then
  echo "Usage : $0 <${(j:|:)PROFILES}>  (profil actuel : $DEFAULT_PROFILE)" >&2
  exit 1
fi

mkdir -p $LOG_DIR
if ! mkdir $MODE_LOCK 2>/dev/null; then
  echo "Bascule deja en cours (verrou $MODE_LOCK, a supprimer s'il reste apres un arret brutal)" >&2
  exit 2
fi
trap 'rmdir $MODE_LOCK 2>/dev/null || true' EXIT

sed -i '' "s/^DEFAULT_PROFILE=.*/DEFAULT_PROFILE=$1/" $CONF
echo "$(date '+%F %T') profil par defaut : $1"

# Mode diffusion (mode.sh) : choisir un profil LLM ramene le LLM, avec ce profil. mode.sh prend
# lui-meme le verrou.
if [[ -f $MODE_FILE && $(<$MODE_FILE) == diffusion ]]; then
  echo "Mode diffusion actif : retour en mode LLM"
  rmdir $MODE_LOCK
  trap - EXIT
  exec $ROOT/mode.sh llm
fi

if ! launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "Service $LABEL non charge : lancer start.sh a la main, ou charger le LaunchAgent."
  exit 0
fi

# kickstart -k arrete l'ancien moteur et relance start.sh : on attend la fin de l'ancien processus,
# puis /health a "ok" (llama-server et mlx-dspark).
OLD=$(pgrep -f "(llama-server|mlx-dspark serve|dspark-front.py) .*--port ($PORT|$DSPARK_PORT|$UI_PORT)( |$)" || true)
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Service $LABEL redemarre, chargement du modele..."
for pid in ${=OLD}; do
  for i in {1..60}; do kill -0 $pid 2>/dev/null || break; sleep 1; done
done
for i in {1..150}; do
  if curl -s -m 3 http://127.0.0.1:$PORT/health 2>/dev/null | grep -q '"ok"'; then
    echo "$(date '+%F %T') profil $1 actif ($(( i * 2 )) s environ)"
    exit 0
  fi
  sleep 2
done
echo "Le modele ne repond pas apres 5 min : voir $LOG_DIR/llm-server.log" >&2
exit 1
