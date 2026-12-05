#!/bin/zsh
# Bascule entre le serveur LLM (llama-server, port 8080) et la diffusion (page Gradio de
# setup-diffusion/, port 7860) : un seul moteur en memoire a la fois.
# Usage : /Users/amaury/DEV/SETUP-LLM/mode.sh [llm|diffusion]
#   sans argument : affiche le mode actif
#   llm / diffusion : decharge le moteur actif (attend la fin du processus, donc la memoire liberee),
#                     enregistre le mode dans le fichier mode (garde au redemarrage du Mac), charge
#                     l'autre moteur et attend qu'il reponde (5 min au plus).
# Aussi lance par tools/mode-server.py (boutons des pages web). Pendant la bascule, un verrou
# (logs/mode.lock) refuse une seconde bascule.
set -euo pipefail

source /Users/amaury/DEV/SETUP-LLM/models.conf
GUI=gui/$(id -u)
AGENTS=$HOME/Library/LaunchAgents
CURRENT=llm
[[ -f $MODE_FILE ]] && CURRENT=$(<$MODE_FILE)

if (( $# == 0 )); then
  echo "Mode : $CURRENT"
  [[ -d $MODE_LOCK ]] && echo "Bascule en cours (verrou $MODE_LOCK)"
  exit 0
fi
TARGET=$1
if [[ $TARGET != (llm|diffusion) ]]; then
  echo "Usage : $0 [llm|diffusion]  (mode actuel : $CURRENT)" >&2
  exit 1
fi

if [[ $TARGET == llm ]]; then
  STOP=fr.local.diffusion START=fr.local.llm-server
  HEALTH=http://127.0.0.1:$PORT/health
else
  STOP=fr.local.llm-server START=fr.local.diffusion
  HEALTH=http://127.0.0.1:$DIFFUSION_PORT/
fi

# Moteur pret : il repond lui-meme, et non tools/mode-server.py (en-tete X-Setup-Llm-Mode).
ready() {
  local headers
  headers=$(curl -s -m 3 -D - -o /dev/null $HEALTH 2>/dev/null) || return 1
  [[ $headers != *[Xx]-[Ss]etup-[Ll]lm-[Mm]ode* ]] || return 1
  if [[ $TARGET == llm ]]; then
    curl -s -m 3 $HEALTH | grep -q '"ok"'
  else
    [[ $headers == HTTP/*\ (200|302|401)* ]]
  fi
}

mkdir -p $LOG_DIR
if ! mkdir $MODE_LOCK 2>/dev/null; then
  echo "Bascule deja en cours (verrou $MODE_LOCK, a supprimer s'il reste apres un arret brutal)" >&2
  exit 2
fi
trap 'rmdir $MODE_LOCK 2>/dev/null || true' EXIT

if [[ $CURRENT == $TARGET ]] && ready; then
  echo "Deja en mode $TARGET"
  exit 0
fi

echo "$(date '+%F %T') bascule $CURRENT -> $TARGET"
print -r -- $TARGET > $MODE_FILE

# Dechargement : bootout arrete le processus quel que soit KeepAlive ; on attend qu'il ait disparu.
if launchctl print $GUI/$STOP >/dev/null 2>&1; then
  echo "  dechargement de $STOP..."
  launchctl bootout $GUI/$STOP 2>/dev/null || true
  for i in {1..60}; do launchctl print $GUI/$STOP >/dev/null 2>&1 || break; sleep 1; done
fi
if [[ $STOP == fr.local.llm-server ]]; then
  for i in {1..60}; do pgrep -qf "(llama-server|mlx-dspark serve|dspark-front.py) .*--port ($PORT|$DSPARK_PORT|$UI_PORT)( |$)" || break; sleep 1; done
else
  for i in {1..60}; do pgrep -qf "setup-diffusion/app.py" || break; sleep 1; done
fi

# Chargement : bootstrap si le service n'est pas charge, sinon kickstart (start.sh sorti en 0).
echo "  chargement de $START..."
if launchctl print $GUI/$START >/dev/null 2>&1; then
  launchctl kickstart -k $GUI/$START
else
  [[ -f $AGENTS/$START.plist ]] || { echo "LaunchAgent absent : $AGENTS/$START.plist (voir install.sh)" >&2; exit 1; }
  for i in {1..5}; do launchctl bootstrap $GUI $AGENTS/$START.plist 2>/dev/null && break; sleep 2; done
fi

for i in {1..150}; do
  if ready; then
    echo "$(date '+%F %T') mode $TARGET actif ($(( i * 2 )) s environ)"
    exit 0
  fi
  sleep 2
done
echo "$TARGET ne repond pas apres 5 min : voir $LOG_DIR/$([[ $TARGET == llm ]] && echo llm-server || echo diffusion).log" >&2
exit 1
