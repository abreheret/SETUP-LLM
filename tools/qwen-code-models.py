#!/usr/bin/python3
"""Met a jour la liste de modeles de Qwen Code (~/.qwen/settings.json) avec les modeles du serveur LLM.

Qwen Code ne lit pas /v1/models : il ne propose que les modeles ecrits dans modelProviders. Ce script
lit GET http://<hote>:7860/profiles (tools/mode-server.py, sans mot de passe), qui liste tous les
profils de models.conf avec "available" (fichiers presents), charges ou non. Il ecrit un modele par
nom expose (alias) des profils disponibles.

- Seules les entrees qui pointent sur ce serveur (baseUrl http://<hote>:8080/v1) sont remplacees ;
  les autres fournisseurs restent tels quels.
- Un modele deja present garde ses reglages (generationConfig, envKey, name) : seuls les nouveaux
  prennent les valeurs par defaut ci-dessous. Exception : une entree sans "capabilities" (ecrite
  avant le 13/12/2026) est mise a niveau une fois pour /effort (voir upgrade()).
- Niveau de reflexion : /effort de Qwen Code (model.reasoningEffort), envoye en reasoning_effort.
  capabilities.reasoning declare les niveaux acceptes par chaque modele ; reasoning_effort ne doit
  pas etre dans extra_body, sinon il passe avant /effort. thinking_budget_tokens (extra_body) reste
  un plafond fixe, au-dessus du --reasoning-budget du serveur (la valeur de la requete l'emporte).
- Le mot de passe n'est pas lu ici : envKey reprend la variable des entrees existantes
  (MAC_LLM_PASSWORD par defaut, voir clients/QWEN-CODE.md).
- Serveur injoignable : rien n'est modifie (code de sortie 0 avec --quiet, pour ne pas bloquer qwen).

Usage : tools/qwen-code-models.py [--host 127.0.0.1] [--quiet] [--dry-run]
Lancement automatique avant chaque qwen : fonction zsh dans clients/QWEN-CODE.md.
"""
import argparse
import json
import os
import shutil
import sys
import urllib.request

LLM_PORT = 8080
MODE_PORT = 7860
SETTINGS = os.path.expanduser("~/.qwen/settings.json")
DEFAULT_ENV_KEY = "MAC_LLM_PASSWORD"
# Contexte par nom expose ; les autres : 262144 (contexte natif des Qwen3.8, CTX_ARGS de models.conf).
CONTEXT_1M = ("qwen4-", "inkling-")
NAMES = {
    "qwen4-35b-a3b": "Qwen4 35B-A3B Q4 (1M)",
    "qwen4-35b-a3b-q8": "Qwen4 35B-A3B Q8_0 (1M)",
    "qwen4-35b-a3b-bf16": "Qwen4 35B-A3B BF16 (1M)",
    "inkling-2-mini": "Inkling 2 Mini (1M)",
    "qwen3.8-flash-next": "Qwen3.8 Flash Next",
    "qwen3.8-27b": "Qwen3.8 27B",
}


# Plafond de reflexion envoye avec chaque requete, et max_tokens qui doit le contenir (les tokens de
# reflexion comptent dans max_tokens) avec 32768 tokens de reponse.
THINKING_BUDGET = 65536
MAX_TOKENS = THINKING_BUDGET + 32768


def capabilities(alias):
    # Qwen4 refuse "medium" (CLIENTS.md) ; tous refusent "max" (erreur 500 du template).
    efforts = ["low", "high", "xhigh"] if alias.startswith("qwen4-") else ["medium", "high", "xhigh"]
    return {"reasoning": {"profile": "openai-effort", "efforts": efforts, "defaultEffort": "xhigh"}}


def generation_config(alias):
    ctx = 1048576 if alias.startswith(CONTEXT_1M) else 262144
    return {
        "timeout": 600000,
        "contextWindowSize": ctx,
        "samplingParams": {"temperature": 1.0, "top_p": 0.95, "max_tokens": MAX_TOKENS},
        "extra_body": {"thinking_budget_tokens": THINKING_BUDGET},
    }


def upgrade(m):
    """Entree d'avant /effort : ajoute capabilities, retire reasoning_effort d'extra_body, releve le plafond."""
    if "capabilities" in m:
        return False
    m["capabilities"] = capabilities(m["id"])
    g = m.setdefault("generationConfig", generation_config(m["id"]))
    g.setdefault("extra_body", {}).pop("reasoning_effort", None)
    g["extra_body"]["thinking_budget_tokens"] = THINKING_BUDGET
    g.setdefault("samplingParams", {})["max_tokens"] = MAX_TOKENS
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1", help="adresse du Mac (defaut : 127.0.0.1)")
    ap.add_argument("--quiet", action="store_true", help="n'afficher que les changements")
    ap.add_argument("--dry-run", action="store_true", help="afficher sans ecrire")
    a = ap.parse_args()
    base_url = f"http://{a.host}:{LLM_PORT}/v1"

    try:
        with urllib.request.urlopen(f"http://{a.host}:{MODE_PORT}/profiles", timeout=3) as r:
            state = json.load(r)
    except Exception as e:
        print(f"qwen-code-models : serveur {a.host}:{MODE_PORT} injoignable ({e}), liste inchangee",
              file=sys.stderr)
        return 0 if a.quiet else 1

    aliases = []
    for p in state.get("profiles", []):
        if p.get("available"):
            for alias in p["alias"].split(","):
                if alias not in aliases:
                    aliases.append(alias)
    active = [x for p in state["profiles"] if p["name"] == state.get("active") for x in p["alias"].split(",")]

    settings = {}
    if os.path.exists(SETTINGS):
        with open(SETTINGS) as f:
            settings = json.load(f)
    providers = settings.setdefault("modelProviders", {}).setdefault("openai", [])
    ours = {m["id"]: m for m in providers if m.get("baseUrl") == base_url}
    others = [m for m in providers if m.get("baseUrl") != base_url]
    env_key = next((m["envKey"] for m in ours.values() if m.get("envKey")), DEFAULT_ENV_KEY)

    new, upgraded = [], []
    for alias in aliases:
        m = ours.get(alias) or {
            "id": alias,
            "name": NAMES.get(alias, alias),
            "baseUrl": base_url,
            "envKey": env_key,
            "wireApi": "chat-completions",
            "capabilities": capabilities(alias),
            "generationConfig": generation_config(alias),
        }
        if alias in ours and upgrade(m):
            upgraded.append(alias)
        new.append(m)
    added = [x for x in aliases if x not in ours]
    removed = [x for x in ours if x not in aliases]

    model = settings.get("model", {})
    if model.get("baseUrl", base_url) == base_url and model.get("name") not in aliases and aliases:
        settings["model"] = {"name": (active or aliases)[0], "baseUrl": base_url}

    if not added and not removed and not upgraded and settings.get("model") == model:
        if not a.quiet:
            print(f"qwen-code-models : a jour ({', '.join(aliases)})")
        return 0
    for x in added:
        print(f"qwen-code-models : + {x}")
    for x in upgraded:
        print(f"qwen-code-models : ~ {x} (niveaux /effort, plafond de reflexion {THINKING_BUDGET})")
    for x in removed:
        print(f"qwen-code-models : - {x} (fichiers absents ou profil supprime)")
    if a.dry_run:
        return 0
    settings["modelProviders"]["openai"] = new + others
    if os.path.exists(SETTINGS):
        shutil.copy(SETTINGS, SETTINGS + ".bak")
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
    os.replace(tmp, SETTINGS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
