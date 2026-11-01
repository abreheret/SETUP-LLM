#!/bin/zsh
# Change le modele actif : met a jour le profil par defaut de models.conf puis redemarre le service
# (et repasse en mode LLM si le Mac est en mode diffusion, voir mode.sh).
# Usage : /Users/amaury/DEV/SETUP-LLM/switch.sh <flash|27b|27b-dspark>
set -euo pipefail

CONF=/Users/amaury/DEV/SETUP-LLM/models.conf
LABEL=fr.local.llm-server
source $CONF

if [[ $# -ne 1 ]] || ! (( ${PROFILES[(Ie)$1]} )); then
  echo "Usage : $0 <${(j:|:)PROFILES}>  (profil actuel : $DEFAULT_PROFILE)" >&2
  exit 1
fi

sed -i '' "s/^DEFAULT_PROFILE=.*/DEFAULT_PROFILE=$1/" $CONF
echo "Profil par defaut : $1"

# Mode diffusion (mode.sh) : choisir un profil LLM ramene le LLM, avec ce profil.
if [[ -f $MODE_FILE && $(<$MODE_FILE) == diffusion ]]; then
  echo "Mode diffusion actif : retour en mode LLM"
  exec $ROOT/mode.sh llm
fi

if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  launchctl kickstart -k "gui/$(id -u)/$LABEL"
  echo "Service $LABEL redemarre. Chargement du modele en cours (10 a 120 s), suivre avec status.sh."
else
  echo "Service $LABEL non charge : lancer start.sh a la main, ou charger le LaunchAgent."
fi
