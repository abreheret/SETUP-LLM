#!/bin/zsh
# Lance le serveur LLM sur 0.0.0.0:8080 avec le profil demande (ou le profil par defaut de models.conf).
# Usage : /Users/amaury/DEV/SETUP-LLM/start.sh [flash|27b|27b-dspark|qwen4|qwen4-q8|qwen4-bf16|inkling|duo]
set -euo pipefail

source /Users/amaury/DEV/SETUP-LLM/models.conf

PROFILE=${1:-$DEFAULT_PROFILE}
if ! (( ${PROFILES[(Ie)$PROFILE]} )); then
  echo "Profil inconnu : $PROFILE (choix : ${PROFILES[*]})" >&2
  exit 1
fi
profile_$PROFILE

if [[ ! -s $PASSWORD_FILE ]]; then
  echo "Fichier mot de passe absent ou vide : $PASSWORD_FILE (voir set-password.sh)" >&2
  exit 1
fi

mkdir -p $LOG_DIR
LOG=$LOG_DIR/llm-server.log
exec >>$LOG 2>&1

# Mode diffusion (mode.sh) : le LLM reste decharge. Sortie en 0 : launchd ne relance pas le service
# (KeepAlive SuccessfulExit false), mode.sh le rechargera.
if [[ -f $MODE_FILE && $(<$MODE_FILE) == diffusion ]]; then
  echo "$(date '+%F %T') mode diffusion actif : llama-server non demarre (mode.sh llm pour revenir)"
  exit 0
fi
# Juste apres une bascule, tools/mode-server.py peut encore occuper le port quelques instants.
for i in {1..20}; do lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.5; done
echo "===== $(date '+%F %T') demarrage profil $PROFILE ($ENGINE, alias $ALIAS) ====="

# Interface web et outils : llama-server les sert dans les deux moteurs (profil mlx-dspark : voir plus bas).
# Interface web avec l'entree Documentation (tools/build-webui.py), seulement si elle a ete copiee
# depuis cette version de llama-server ; sinon l'interface integree est servie.
# Binaire : Homebrew par defaut ; les profils 1M (qwen4, inkling) utilisent llama.cpp-new/ et webui-new/
# (tools/build-webui.py --new). Le profil mlx-dspark garde le llama-server Homebrew pour son interface.
LLAMA_BIN=${LLAMA_BIN:-$LLAMA_BIN_DEFAULT}
[[ $ENGINE == dspark ]] && LLAMA_BIN=$LLAMA_BIN_DEFAULT
if [[ $LLAMA_BIN == $LLAMA_BIN_DEFAULT ]]; then WEBUI_DIR=$ROOT/webui; else WEBUI_DIR=$ROOT/webui-new; fi
WEBUI_ARGS=()
if [[ -f $WEBUI_DIR/.llama-version ]] &&
   [[ $(<$WEBUI_DIR/.llama-version) == $($LLAMA_BIN --version 2>&1 | head -1) ]]; then
  WEBUI_ARGS=(--path $WEBUI_DIR)
elif [[ -d $WEBUI_DIR ]]; then
  echo "${WEBUI_DIR:t}/ copiee depuis une autre version de llama-server : interface integree servie (relancer tools/build-webui.py)"
fi
# Outils de l'interface web (shell, fichiers), executes dans le conteneur setup-llm-tools
# (tools-runtime/, Colima) : seulement s'il tourne, sinon l'interface reste sans outils.
TOOLS_ARGS=()
export PATH=/opt/homebrew/bin:$PATH
# Au login, Colima (brew services) met environ 20 s a relancer les conteneurs : attente jusqu'a 2 min.
if command -v colima >/dev/null; then
  for i in {1..60}; do
    [[ $(docker inspect -f '{{.State.Running}}' $TOOLS_CONTAINER $WEB_CONTAINER 2>/dev/null) == $'true\ntrue' ]] && break
    sleep 2
  done
fi
if [[ $(docker inspect -f '{{.State.Running}}' $TOOLS_CONTAINER 2>/dev/null) == true ]]; then
  # ui-config.json : message systeme par defaut (fichiers sous /work, chemin cite pour le bouton Telecharger).
  TOOLS_ARGS=(--tools all --tools-runtime docker-container:$TOOLS_CONTAINER
    --ui-config-file $ROOT/tools-runtime/ui-config.json)
  # Recherche et lecture web (serveur MCP dans setup-llm-web, avec SearXNG) : seulement s'il tourne.
  if [[ $(docker inspect -f '{{.State.Running}}' $WEB_CONTAINER 2>/dev/null) == true ]]; then
    TOOLS_ARGS+=(--mcp-servers-config $ROOT/tools-runtime/mcp.json)
  else
    echo "Conteneur $WEB_CONTAINER arrete : interface web sans recherche web"
  fi
else
  echo "Conteneur $TOOLS_CONTAINER arrete : interface web sans outils"
fi

# caffeinate -s : empeche la veille systeme uniquement sur secteur, sans effet sur batterie.
if [[ $ENGINE == llama ]]; then
  exec /usr/bin/caffeinate -s $LLAMA_BIN -m $MODEL --alias $ALIAS \
    --host $HOST --port $PORT --api-key-file $PASSWORD_FILE \
    $LLAMA_COMMON $WEBUI_ARGS $TOOLS_ARGS $ARGS
elif [[ $ENGINE == router ]]; then
  # Profil duo : llama-server en mode routeur, un processus enfant par modele du fichier de presets
  # (MODEL, voir models-1m.ini), tous charges au demarrage ; le champ "model" de la requete choisit.
  # LLAMA_CACHE vide : sinon le routeur liste aussi les GGUF du cache Hugging Face comme modeles.
  mkdir -p $MODELS/router-cache
  export LLAMA_CACHE=$MODELS/router-cache
  exec /usr/bin/caffeinate -s $LLAMA_BIN --models-preset $MODEL \
    --host $HOST --port $PORT --api-key-file $PASSWORD_FILE \
    $WEBUI_ARGS $TOOLS_ARGS $ARGS
else
  # mlx-dspark ne sert que l'API, sans interface web ni outils. Trois processus, arretes ensemble par
  # launchd (meme groupe de processus) :
  # - mlx-dspark sur 127.0.0.1:$DSPARK_PORT (n'a pas d'option fichier pour la cle : lue ici) ;
  # - llama-server en mode routeur sans modele sur 127.0.0.1:$UI_PORT (interface web, outils, environ
  #   100 Mo) ; --no-models-autoload : il ne charge jamais de modele lui-meme ;
  # - tools/dspark-front.py sur le port public, qui aiguille entre les deux.
  $DSPARK_BIN serve --model $MODEL --host 127.0.0.1 --port $DSPARK_PORT \
    --api-key "$(<$PASSWORD_FILE)" $ARGS &
  $LLAMA_BIN --host 127.0.0.1 --port $UI_PORT --api-key-file $PASSWORD_FILE \
    --no-models-autoload $WEBUI_ARGS $TOOLS_ARGS &
  trap 'kill $(jobs -p) 2>/dev/null' EXIT
  /usr/bin/caffeinate -s /usr/bin/python3 $ROOT/tools/dspark-front.py --host $HOST --port $PORT \
    --dspark-port $DSPARK_PORT --ui-port $UI_PORT
fi
