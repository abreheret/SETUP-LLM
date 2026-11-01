#!/bin/zsh
# Lance la page de diffusion (Gradio, app.py) sur 0.0.0.0:$DIFFUSION_PORT, seulement en mode diffusion.
# Lance par le LaunchAgent fr.local.diffusion ; la bascule se fait avec mode.sh (voir README.md).
# Usage : /Users/amaury/DEV/SETUP-LLM/setup-diffusion/start.sh
set -euo pipefail

source /Users/amaury/DEV/SETUP-LLM/models.conf
DIR=$ROOT/setup-diffusion

mkdir -p $LOG_DIR
exec >>$LOG_DIR/diffusion.log 2>&1

# Mode LLM : la diffusion reste dechargee. Sortie en 0 : launchd ne relance pas le service
# (KeepAlive SuccessfulExit false), mode.sh le rechargera.
if [[ ! -f $MODE_FILE || $(<$MODE_FILE) != diffusion ]]; then
  echo "$(date '+%F %T') mode LLM actif : diffusion non demarree (mode.sh diffusion pour basculer)"
  exit 0
fi
if [[ ! -x $DIR/venv/bin/python ]]; then
  echo "$(date '+%F %T') environnement absent : $DIR/venv (voir install.sh, etape diffusion)"
  exit 1
fi
# Juste apres une bascule, tools/mode-server.py peut encore occuper le port quelques instants.
for i in {1..20}; do lsof -nP -iTCP:$DIFFUSION_PORT -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.5; done
echo "===== $(date '+%F %T') demarrage de la diffusion (port $DIFFUSION_PORT) ====="

export MODELS_DIR=$MODELS PASSWORD_FILE APP_PORT=$DIFFUSION_PORT LLM_PORT=$PORT OUT_DIR=$DIR/outputs
# Sorties Python sans tampon : les messages arrivent tout de suite dans logs/diffusion.log.
export PYTHONUNBUFFERED=1 GRADIO_ANALYTICS_ENABLED=False HF_HUB_DISABLE_TELEMETRY=1
# Modeles deja dans models/ (install.sh) : sans HF_HUB_OFFLINE, diffusers interroge le Hub a chaque
# chargement, et une coupure reseau a fait attendre la premiere image plus de 9 min.
export HF_HUB_OFFLINE=1
# Cache de Gradio (copies des images affichees et jointes) dans setup-diffusion/cache et non dans
# /var/folders : app.py l'efface au bout d'une heure, et avec le fichier quand on le supprime.
export GRADIO_TEMP_DIR=$DIR/cache
cd $DIR
# caffeinate -s : empeche la veille systeme sur secteur pendant les generations.
exec /usr/bin/caffeinate -s $DIR/venv/bin/python $DIR/app.py
