# Serveur LLM local sur le MacBook Pro M5 Max

Ce Mac (M5 Max, 128 Go de mémoire unifiée, macOS 26.6) fait tourner en continu un LLM open-weight pour le code, les maths et l'ingénierie, en français et en anglais. Il l'expose sur le réseau local par une **API compatible OpenAI**, protégée par un mot de passe partagé.

Installation faite les 19 et 20 octobre 2026, en suivant `SETUP_LLM_SERVER.md`. Pour tout réinstaller : `./install.sh` (section 9).

> **Utiliser ce dépôt sur votre machine.** Ce dépôt documente une installation réelle : les mesures, les IP (`192.168.1.92`) et les chemins (`/Users/amaury/DEV/SETUP-LLM`) sont ceux de ce Mac. Pour l'adapter :
> - **Mac Apple Silicon avec beaucoup de mémoire** : les profils de `models.conf` visent 128 Go. Avec moins, prenez le profil `27b` ou une quantization plus petite, et baissez le contexte (`CTX_ARGS`) et la limite GPU (`GPU_WIRED_LIMIT_MB` dans `install.sh`).
> - **Dossier** : clonez où vous voulez, puis lancez `./install.sh`. Il remplace `/Users/amaury/DEV/SETUP-LLM` par votre dossier dans les scripts (`start.sh`, `switch.sh`, `status.sh`, `set-password.sh`, `models.conf`, `models-1m.ini`, `tools/*.py`).
> - **Mot de passe** : `install.sh` en génère un (fichier `password`, jamais versionné).
> - **Guides clients** : remplacez `192.168.1.92` par l'IP de votre Mac (`ipconfig getifaddr en0`) avant de les distribuer.
> - **Licence** : MIT (fichier `LICENSE`).

## 1. Ce qui est installé

| Élément | Détail |
|---|---|
| Moteur principal | `llama-server` (llama.cpp **0.7.0**, Homebrew, build 11669), API OpenAI `/v1/chat/completions`, aussi `/v1/responses` et `/v1/messages` |
| Moteur des profils 1M | `llama-server` **1.1.1-dev** (llama.cpp tag `b12999`, commit 66f43d5), compilé dans `llama.cpp-new/` : Qwen4 et Inkling demandent une version plus récente que Homebrew. Profils `qwen4`, `inkling` et `duo` seulement ; les autres gardent le llama.cpp Homebrew |
| Moteur secondaire | **mlx-dspark 0.20.3** (MLX 0.32.4), dans `venv-dspark/` sur un Python 3.12 géré par `uv` (`python/`) |
| Outils Homebrew | `llama.cpp`, `hf` 2.2.0 (client Hugging Face), `uv` 0.13.2 |
| Service | LaunchAgent `fr.local.llm-server` : démarre à l'ouverture de session et redémarre après un plantage |
| Réglages système | limite GPU à 110 Go (LaunchDaemon `fr.local.iogpu-wired-limit`), pas de veille sur secteur (`pmset`) |
| Outils de l'interface web | **Colima** 0.10.3 (VM Linux, démarrée au login par `brew services`) et client `docker` 29.9.2 ; conteneur `setup-llm-tools` où le modèle exécute ses commandes ; fichiers produits dans le volume Docker `setup-llm-fichiers` ; recherche web (`setup-llm-web`, SearXNG `setup-llm-searxng`) |
| Voix de l'interface web | **whisper.cpp** 1.9.5 (`whisper-server`, modèle `large-v3-turbo`, LaunchAgent `fr.local.whisper-server`) pour la dictée ; **Caddy** 2.11.7 (LaunchAgent `fr.local.llm-https`) pour l'accès HTTPS sur le port 443 (`https://<IP_DU_MAC>`, sans numéro de port ; 8443 accepté aussi, le port 80 redirige vers HTTPS), exigé par les navigateurs pour le micro |
| Diffusion (images et vidéo) | page **Gradio** 6.31 sur le port 7860 (`setup-diffusion/app.py`, diffusers 0.42.1, PyTorch 2.15 sur MPS, venv `setup-diffusion/venv`) : **FLUX.2 klein 4B** pour les images, **Wan 2.2 TI2V 5B** pour la vidéo (installés par `install.sh`), autres modèles d'image et LoRA en option ; LaunchAgents `fr.local.diffusion` et `fr.local.llm-mode` (bascule) |

**Modèles** (dans `models/`, un seul profil chargé à la fois ; le profil `duo` charge deux modèles) :

| Profil | Modèle exposé (`model`) | Fichiers | Usage |
|---|---|---|---|
| `duo` (par défaut) | `qwen4-35b-a3b` et `inkling-2-mini` | les deux modèles ci-dessous, chargés ensemble (llama.cpp-new en mode routeur, `models-1m.ini`) | le client choisit par le nom du modèle (`/model` de Qwen Code) sans rechargement ; 1 utilisateur par modèle, 1M de contexte chacun |
| `qwen4` | `qwen4-35b-a3b` | Qwen4-35B-A3B **UD-Q4_K_XL** (Unsloth, 2 fichiers : 24,7 Go + 11,5 Go d'embedding n-gram gardé sur le SSD) + vision (`mmproj-F16.gguf`, 0,9 Go) ; tête MTP intégrée au GGUF | MoE 35B, environ 3B actifs, 1M de contexte natif ; 2 utilisateurs à 1M |
| `qwen4-q8` (test) | `qwen4-35b-a3b-q8` | Qwen4-35B-A3B **Q8_0** (Unsloth, 2 fichiers, 60 Go : poids 38,2 Go en mémoire GPU + 21,8 Go d'embedding n-gram Q8_0 gardé sur le SSD) + vision (`mmproj-F16.gguf`) ; tête MTP intégrée ; téléchargement optionnel (`install.sh --qwen4-q8`) | comparer la qualité avec UD-Q4_K_XL ; seul, 1 utilisateur à 1M (environ 51 Gio de mémoire GPU) |
| `qwen4-bf16` (test) | `qwen4-35b-a3b-bf16` | Qwen4-35B-A3B **BF16** sans quantification (Unsloth, 3 fichiers, 112,8 Go : poids 71,9 Go en mémoire GPU + 41 Go d'embedding n-gram BF16 gardé sur le SSD) + vision (`mmproj-F16.gguf`) ; tête MTP intégrée ; téléchargement optionnel (`install.sh --qwen4-bf16`) | comparer la qualité avec UD-Q4_K_XL ; seul, 1 utilisateur à 1M (environ 85 Gio de mémoire GPU) |
| `inkling` | `inkling-2-mini` | Inkling 2 Mini **IQ4_NL** (ggml-org, 17,6 Go) + vision (`mmproj-…-BF16.gguf`, 0,6 Go) | Thinking Machines, MoE 26,4B à couches bouclées (environ 5,4B calculés par token), 1M de contexte natif ; 2 utilisateurs à 1M |
| `flash` | `qwen3.8-flash-next` | Qwen3.8-Flash-Next **UD-Q4_K_XL** (103,7 Gio, 4 fichiers) + tête MTP Q8_0 autonome + vision (`mmproj-F16.gguf`, 0,9 Go) | modèle principal : MoE 125B, environ 6B actifs, plus 51B d'embedding n-gram |
| `27b` | `qwen3.8-27b` | Qwen3.8-27B **Q8_0** GGUF (29 Go) | secours, sous llama.cpp, 2 utilisateurs en parallèle |
| `27b-dspark` | `qwen3.8-27b` | Qwen3.8-27B MLX 8 bits + drafter DFlash 2 | secours rapide pour 1 utilisateur (requêtes traitées l'une après l'autre) |

**Téléchargement des modèles LLM** (Hugging Face). `install.sh` les télécharge et vérifie leur sha256 ; à la main, la commande `hf download` de chaque ligne, lancée depuis la racine du dépôt :

| Profil | Lien | Commande |
|---|---|---|
| `qwen4`, `duo` | [unsloth/Qwen4-35B-A3B-GGUF/UD-Q4_K_XL](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main/UD-Q4_K_XL), [mmproj-F16.gguf](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/blob/main/mmproj-F16.gguf) | `hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-Q4_K_XL/*" mmproj-F16.gguf --local-dir models/qwen4-35b-a3b` |
| `qwen4-q8` | [unsloth/Qwen4-35B-A3B-GGUF/Q8_0](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main/Q8_0) | `hf download unsloth/Qwen4-35B-A3B-GGUF --include "Q8_0/*" --local-dir models/qwen4-35b-a3b` |
| `qwen4-bf16` | [unsloth/Qwen4-35B-A3B-GGUF/BF16](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main/BF16) | `hf download unsloth/Qwen4-35B-A3B-GGUF --include "BF16/*" --local-dir models/qwen4-35b-a3b` |
| `inkling`, `duo` | [ggml-org/Inkling-2-Mini-GGUF](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF) | `hf download ggml-org/Inkling-2-Mini-GGUF Inkling-2-Mini-IQ4_NL.gguf mmproj-Inkling-2-Mini-BF16.gguf --local-dir models/inkling-2-mini` |
| `flash` | [unsloth/Qwen3.8-Flash-Next-GGUF](https://huggingface.co/unsloth/Qwen3.8-Flash-Next-GGUF) (dossiers `UD-Q4_K_XL/`, `MTP/`, `mmproj/`) | `hf download unsloth/Qwen3.8-Flash-Next-GGUF --include "UD-Q4_K_XL/*" MTP/mtp-Qwen3.8-Flash-Next-Q8_0.gguf "mmproj/mmproj-F16.gguf" --local-dir models/qwen3.8-flash-next` |
| `27b` | [unsloth/Qwen3.8-27B-GGUF](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF) | `hf download unsloth/Qwen3.8-27B-GGUF Qwen3.8-27B-Q8_0.gguf --local-dir models/qwen3.8-27b` |
| `27b-dspark` | [mlx-community/Qwen3.8-27B-8bit](https://huggingface.co/mlx-community/Qwen3.8-27B-8bit), [incoai/Qwen3.8-27B-DFlash2](https://huggingface.co/incoai/Qwen3.8-27B-DFlash2) | `hf download mlx-community/Qwen3.8-27B-8bit --local-dir models/qwen3.8-27b-mlx-8bit` et `hf download incoai/Qwen3.8-27B-DFlash2 --local-dir models/qwen3.8-27b-dflash2` |
| dictée (whisper) | [ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-large-v3-turbo.bin) | `hf download ggerganov/whisper.cpp ggml-large-v3-turbo.bin --local-dir models/whisper` |

Le même dossier contient aussi les modèles du mode diffusion :

| Dossier | Modèle | Taille | Source |
|---|---|---|---|
| `flux.2-klein-4b/` | FLUX.2 klein 4B, images ([black-forest-labs/FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B)) | 16 Go | `install.sh` |
| `wan2.2-ti2v-5b/` | Wan 2.2 TI2V 5B, vidéo ([Wan-AI/Wan2.2-TI2V-5B-Diffusers](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B-Diffusers)) | 34,2 Go | `install.sh` |
| `klein-encoder/` | encodeur de texte de klein 4B sans refus ([ponpoke/flux2-klein-4b-uncensored-text-encoder](https://huggingface.co/ponpoke/flux2-klein-4b-uncensored-text-encoder)) | 8 Go utiles | optionnel, à la main |
| `flux.2-klein-9b/`, `klein-encoder-9b/` | FLUX.2 klein 9B et son encodeur sans refus ([black-forest-labs/FLUX.2-klein-9B](https://huggingface.co/black-forest-labs/FLUX.2-klein-9B), [ponpoke/flux2-klein-9b-uncensored-text-encoder](https://huggingface.co/ponpoke/flux2-klein-9b-uncensored-text-encoder), dépôts gated) | 34,7 + 16,4 Go | optionnel, à la main |
| `loras/` | LoRA pour klein (`.safetensors`) | 0,2 à 0,3 Go chacune | optionnel, à la main |

Commandes de téléchargement des modèles optionnels : `setup-diffusion/setup-diffusion.md`. La page ne propose que les modèles présents et complets.

**Écarts par rapport au plan initial.** Ils ont été validés pendant l'installation :
- **UD-Q4_K_XL au lieu d'une quantization de moins de 85 Go.** Le modèle fait en réalité 177B paramètres, embedding n-gram compris : aucune quantization 4 bits ne fait moins de 85 Go.
  - L'embedding n-gram (`per_layer_token_embd.weight`, 26,8 Gio) reste sur le SSD, lu à la demande (`-ot "per_layer_token_embd\.weight=CPU"`, mmap). Il n'occupe donc pas de mémoire GPU.
  - Qualité mesurée par Unsloth : 92,3 % d'accord top-1 avec BF16, contre 88,3 % pour UD-Q3_K_XL.
- **Tête MTP autonome** (`mtp-…-Q8_0.gguf`) : la version « shared » ne se charge pas avec le llama.cpp Homebrew.
- **Vision** (`--mmproj …/mmproj/mmproj-F16.gguf`, ajoutée le 24 octobre 2026) : sans ce fichier, toute image envoyée échoue avec `image input is not supported - hint: … you may need to provide the mmproj`. Le MTP reste actif : 60,7 tok/s mesurés sur une réponse à une image. Le profil `27b` n'a pas encore de vision.
- **Réflexion plafonnée à 24 576 tokens par défaut** (`--reasoning-budget`). Sans plafond, le modèle a réfléchi plus de 40 000 tokens sur un problème sans conclure. Chaque requête peut fixer son propre plafond avec `thinking_budget_tokens` : les guides clients proposent les niveaux Medium (2 048), High (8 192) et Max (24 576).

## 2. Démarrer, arrêter, changer de modèle

Le service démarre tout seul à l'ouverture de session.

| Action | Commande |
|---|---|
| État, modèle chargé, IP, mémoire | `./status.sh` |
| Changer de modèle | `./switch.sh duo`, `./switch.sh qwen4`, `./switch.sh qwen4-q8`, `./switch.sh qwen4-bf16`, `./switch.sh inkling`, `./switch.sh flash`, `./switch.sh 27b` ou `./switch.sh 27b-dspark` (attend le chargement, 30 s à 2 min), ou section **Modèles du serveur** de la fenêtre **Models** de l'interface web, ou page `:7860` en mode LLM |
| Redémarrer | `launchctl kickstart -k gui/$(id -u)/fr.local.llm-server` |
| Arrêter (jusqu'au prochain démarrage) | `launchctl bootout gui/$(id -u)/fr.local.llm-server` |
| Relancer après un arrêt | `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/fr.local.llm-server.plist` |
| Lancer à la main, sans le service | `./start.sh [duo|qwen4|qwen4-q8|qwen4-bf16|inkling|flash|27b|27b-dspark]` (service arrêté avant) |
| Changer le mot de passe | `./set-password.sh <nouveau>` (12 caractères minimum, sans espace ; redémarre le service) |
| Journaux | `logs/llm-server.log` (serveur), `logs/launchd.*.log` (lancement) |
| Passer en mode diffusion, revenir au LLM | `./mode.sh diffusion`, `./mode.sh llm` ; `./mode.sh` affiche le mode (voir plus bas) |

Tous les paramètres sont dans **`models.conf`** :
- le profil par défaut ;
- la taille du contexte ;
- le nombre d'utilisateurs simultanés (`-np`) ;
- le MTP ;
- le plafond de réflexion.

**Mode diffusion : images et vidéo à la place du LLM** (ajouté le 1er novembre 2026). Le LLM occupe environ 105 Go de mémoire : il ne peut pas tourner en même temps que la diffusion. Un seul moteur est donc chargé à la fois, et on bascule de l'un à l'autre.
- **Basculer** :
  - **sur le Mac** : `./mode.sh diffusion` ou `./mode.sh llm` ;
  - **depuis l'interface web du LLM** : entrée **Images et vidéo** du menu, sous Fichiers, puis un second clic pour confirmer ; la page part ensuite sur la diffusion ;
  - **depuis la page de diffusion** : bouton **Repasser en mode LLM**.
  - Le mode est gardé au redémarrage du Mac (fichier `mode`, non versionné).
- **Page de diffusion** : `http://<IP_DU_MAC>:7860`. Mot de passe : celui du LLM ; nom d'utilisateur au choix.
  - Image : texte vers image, ou modification d'une à quatre images jointes (FLUX.2 klein seulement).
    - Liste **Modèle image** : FLUX.2 klein 4B ou 9B, chacun avec son encodeur officiel ou sans refus. Elle ne montre que les modèles présents et complets dans `models/`, relus à chaque ouverture de la page : un modèle ajouté apparaît sans redémarrage. Liste des modèles connus : `IMAGE_VARIANTS` dans `app.py`.
    - Liste **LoRA** et curseur **Force** : fichiers `.safetensors` de `models/loras/`, seulement ceux qui vont avec le klein choisi (nombre de blocs lu dans l'en-tête du fichier).
  - Vidéo : texte vers vidéo, ou animation de la première image jointe. Le choix disparaît si Wan 2.2 est absent.
  - Sorties dans `setup-diffusion/outputs/` (non versionné), avec un `.json` par fichier (prompt, seed, modèle, LoRA, durée).
  - Effacement depuis la page : la dernière image générée est sélectionnée d'office ; un clic sur une vignette en choisit une autre ; **Supprimer la sélection** efface le fichier, son `.json` et ses copies dans le cache, puis sélectionne l'image suivante. Les fichiers des sessions passées restent dans le dossier.
  - Cache de Gradio (copies des images affichées et jointes) dans `setup-diffusion/cache/` au lieu de `/var/folders`, vidé de ce qui a plus d'une heure.
  - Détails dans `setup-diffusion/setup-diffusion.md`.
- **Fonctionnement** :
  - `mode.sh` décharge le moteur actif (`launchctl bootout`), attend la fin du processus pour que la mémoire soit libérée, puis charge l'autre et attend qu'il réponde.
  - `start.sh` et `setup-diffusion/start.sh` sortent aussitôt si le mode ne les concerne pas ; leurs LaunchAgents ne relancent un moteur que s'il a planté (`KeepAlive` / `SuccessfulExit false`).
  - Le service `fr.local.llm-mode` (`tools/mode-server.py`, Python du système) occupe le port du moteur arrêté.
    - En mode diffusion, le port 8080 répond **503** avec un message en JSON (« serveur en mode diffusion ») : les clients (OpenCode, Qwen Code…) affichent une erreur claire. Le navigateur y affiche une page avec le bouton de retour.
    - En mode LLM, le port 7860 affiche une page « mode LLM actif » avec le bouton de bascule (mot de passe demandé).
  - L'interface web en cache (service worker, sur `localhost` et `https://<IP_DU_MAC>`) affiche le même écran en mode diffusion.
  - API de bascule : `POST /mode {"mode": "llm"|"diffusion"}` avec le mot de passe, sur le port du moteur arrêté (`/setup-llm-mode` en HTTPS). `GET /mode` donne l'état. Une seule bascule à la fois (`409` sinon).
- **Mesures** (1er novembre 2026) :

| Opération | Durée |
|---|---|
| LLM vers diffusion (page prête ; chaque modèle se charge à sa première génération) | 6 s, jusqu'à 50 s si llama-server tarde à rendre sa mémoire |
| Diffusion vers LLM (Flash-Next prêt) | 8 à 22 s |
| Image 1024×1024, FLUX.2 klein 4B, 4 étapes | 4 à 10 s, 6 s la première fois avec le chargement |
| Image 1024×1024, FLUX.2 klein 9B, 4 étapes, avec ou sans LoRA | 12 à 20 s |
| Vidéo 1280×704, 17 images (0,7 s), 30 étapes, texte ou image de départ | 153 à 167 s |
| Mémoire de la page avec les trois pipelines chargés | 42 Go (mémoire verrouillée : 4 Go en mode diffusion, 107 Go en mode LLM) |

## 3. Se connecter

- **API** : `http://<IP_DU_MAC>:8080/v1`, avec l'en-tête `Authorization: Bearer <mot de passe>`. Le mot de passe est dans `password` (droits 600, exclu de git).
- **Interface web** : `http://<IP_DU_MAC>:8080`, ou `https://<IP_DU_MAC>` pour la dictée au micro (`http://<IP_DU_MAC>` y redirige) (voir plus bas). Elle demande le mot de passe au premier accès.
- **Documentation dans l'interface web** : entrée **Documentation** sous Settings, ou directement `http://<IP_DU_MAC>:8080/?docs`. Elle reprend `CLIENTS.md` et les guides `clients/*.md`, et reste lisible sans mot de passe.
  - **D'où vient la page** : llama-server sert `webui/` (`--path`), une copie de son interface intégrée à laquelle `tools/build-webui.py` ajoute l'entrée de menu et la doc. La doc est intégrée à `index.html` : llama-server ne sert sans mot de passe que les fichiers de son interface intégrée, un fichier ajouté (`docs/…`) demanderait la clé.
  - **Navigateurs déjà venus** : l'interface est mise en cache. Après une modification, rechargez avec **Cmd+Shift+R** (Ctrl+Shift+R sous Windows et Linux). Sur `localhost`, un service worker affiche « Update available » : cliquez sur **Reload**.
  - **Après une modification des fichiers `.md`** : relancez `uv run --no-project --with markdown python tools/build-webui.py`. Pas besoin de redémarrer le service.
  - **Après une mise à jour de llama.cpp** : `start.sh` détecte que la copie vient d'une autre version et sert l'interface intégrée, sans doc. Relancez le même script, puis `launchctl kickstart -k gui/$(id -u)/fr.local.llm-server`.
- **Création de fichiers depuis l'interface web** (ajoutée le 25 octobre 2026) : le modèle dispose d'outils (shell, lecture et écriture de fichiers) et produit des `.docx`, `.xlsx`, `.pptx`, `.pdf`… que l'utilisateur télécharge depuis la page.
  - **Où s'exécutent les outils** : dans le conteneur Docker `setup-llm-tools` (`--tools all --tools-runtime docker-container:setup-llm-tools`, ajouté par `start.sh`), sous Colima. Image `tools-runtime/Dockerfile` : Python 3.12, python-docx, openpyxl, python-pptx, reportlab, pandoc.
  - **Isolation** : pas de réseau, système en lecture seule, utilisateur sans privilèges, 1 Gio de mémoire. Seul `/work` est accessible en écriture : c'est le volume Docker `setup-llm-fichiers`, dans la VM Colima, et non un dossier du Mac. Vérifié : le modèle ne voit ni `/Users` ni le fichier `password`.
  - **Un dossier par conversation** (ajouté le 26 octobre 2026) : `/work/<id de la conversation>`. `webui-src/inject.js` intercepte les requêtes de la page : il ajoute ce chemin au message système envoyé au modèle, et l'envoie aux outils comme dossier courant (en-tête `x-tool-cwd`, prévu par llama-server). Quand une conversation est supprimée dans l'interface, son dossier est effacé.
  - **Séparation des utilisateurs** : `/work` appartient à root en mode `1733` (`tools-runtime/Dockerfile`). Le modèle peut y créer un dossier et travailler dedans, mais ne peut pas lister `/work` : il ne voit que le dossier dont il connaît l'id, aléatoire. Un utilisateur ne voit donc pas les fichiers d'un autre, ni par le menu Fichiers, ni en demandant au modèle. Les droits d'un dossier partagé avec le Mac (`~/LLM-fichiers`) n'étaient pas appliqués de façon fiable à travers Colima, d'où le volume.
  - **Téléchargement et suppression** : bouton **Télécharger** à côté de chaque chemin `/work/…` cité en code dans une réponse. L'entrée **Fichiers** du menu (`/?docs=files`) liste les fichiers des conversations de ce navigateur, regroupés par conversation, avec **Télécharger**, **Supprimer** et **Supprimer le dossier** (second clic pour confirmer). La page passe par `POST /tools` (`read_file` en base64, `exec_shell_command`) avec la clé déjà saisie dans l'interface : rien n'est servi sans mot de passe.
  - **Voir les fichiers depuis le Mac** : `docker run --rm -v setup-llm-fichiers:/w alpine ls -la /w` (sans `-u`, le conteneur lit en root). Les dossiers d'une conversation perdue sans passer par l'interface (données du navigateur effacées, navigation privée) y restent : les supprimer de la même façon, avec `rm -rf /w/<id>`.
  - **Message système par défaut** (`tools-runtime/ui-config.json`, `--ui-config-file`) : enregistrer les fichiers dans le dossier de la conversation et citer leur chemin complet entre backticks. Un utilisateur qui a son propre message système dans Settings garde le sien ; le chemin du dossier est ajouté dans tous les cas.
  - **Coût** : la génération n'est pas ralentie (le modèle reste sur le GPU) ; la VM prend 2 Gio de mémoire, et chaque appel d'outil environ 0,2 s.
  - **Sécurité** : toute personne qui a le mot de passe peut faire exécuter des commandes dans le conteneur. Elle n'accède qu'aux dossiers de conversation dont elle connaît l'id. Le Mac lui-même reste hors d'atteinte.
  - **Au démarrage du Mac** : Colima relance le conteneur en environ 20 s ; `start.sh` l'attend jusqu'à 2 min. Conteneur arrêté : llama-server démarre sans outils (message dans `logs/llm-server.log`).
  - **Désactiver** : `docker stop setup-llm-tools`, puis redémarrer le service. **Recréer** le conteneur (après une modification du `Dockerfile`) : `tools-runtime/setup.sh`.
- **Recherche web depuis l'interface web** (ajoutée le 25 octobre 2026) : outils `web_search` (recherche) et `web_fetch_page` (texte principal d'une page, par tranches de 20 000 caractères), pour l'actualité et les informations récentes.
  - **Comment** : serveur MCP maison (`tools-runtime/web/server.py`, sans SDK) dans le conteneur `setup-llm-web`, lancé par llama-server avec `docker exec -i` (`--mcp-servers-config tools-runtime/mcp.json`). Il interroge **SearXNG** (conteneur `setup-llm-searxng`, version figée, sans clé ni compte) et lit les pages avec trafilatura.
  - **Isolation** : ces deux conteneurs ont Internet (réseau Docker `llm-web`) mais pas les fichiers produits. Le shell du modèle (`setup-llm-tools`) reste sans réseau : une page piégée ne peut pas lui faire envoyer les fichiers produits. `web_fetch_page` refuse les adresses non publiques (LAN, `localhost`, Docker), redirections comprises.
  - **Limites** : les pages chargées en JavaScript renvoient peu de texte ; les PDF ne sont pas lus. Un moteur peut limiter le débit de SearXNG : `docker logs setup-llm-searxng`.
  - **Désactiver** : `docker stop setup-llm-web`, puis redémarrer le service (`start.sh` n'ajoute `--mcp-servers-config` que si le conteneur tourne).
- **Voix dans l'interface web** (ajoutée le 25 octobre 2026) : bouton **micro** à côté du bouton d'envoi (dictée), et bouton **Lire à voix haute** (🔊) sous chaque réponse.
  - **Adresse avec micro : `https://<IP_DU_MAC>`**. Les navigateurs n'autorisent le micro qu'en HTTPS (ou sur `localhost`). Sur `http://…:8080`, le bouton micro explique où aller. L'API reste en HTTP sur 8080 : les clients (OpenCode, Qwen Code…) n'ont rien à changer.
  - **Certificat auto-signé** (`voice/https.sh`, dans `voice/tls/`, non versionné) : alerte du navigateur au premier accès (*Paramètres avancés*, puis *Continuer*). Il couvre `localhost`, le nom Bonjour et les IP du Mac ; il est régénéré au démarrage si l'IP a changé (nouvelle alerte dans ce cas).
  - **Autre adresse, autres données** : sur `https://<IP_DU_MAC>`, le navigateur ne reprend ni le mot de passe ni les conversations de `http://…:8080`. Il faut ressaisir le mot de passe une fois.
  - **Dictée** : le navigateur enregistre, convertit en WAV 16 kHz, puis envoie à `https://<IP_DU_MAC>/whisper/inference`. Caddy (`voice/Caddyfile`) n'accepte cette route qu'avec le mot de passe partagé et la transmet à `whisper-server` (`127.0.0.1:8178`, non joignable depuis le réseau). Modèle `large-v3-turbo` (1,6 Go, GPU), langue détectée automatiquement : 0,2 à 0,7 s pour une phrase. Tout reste sur le Mac. Dictée limitée à 5 minutes.
  - **Lecture à voix haute** : synthèse vocale du navigateur, avec les voix installées sur le PC de l'utilisateur. La langue (français ou anglais) est déduite du texte. La réflexion, les blocs de code et les adresses web ne sont pas lus. Les voix « naturelles » (Edge) ou « premium » (macOS : Réglages, Accessibilité, Contenu énoncé) sont choisies en priorité.
  - **Journaux** : `logs/whisper-server.log`, `logs/llm-https.log`.
- **Guides pour les utilisateurs** :
  - `CLIENTS.md` : tous les clients (OpenCode, Qwen Code, Aider, Hermes, Codex, éditeurs, dépannage) ;
  - `clients/OPENCODE.md`, `clients/QWEN-CODE.md` et `clients/HERMES.md` : les guides pas à pas.
- **Test rapide** :
  ```bash
  curl -H "Authorization: Bearer $(cat /Users/amaury/DEV/SETUP-LLM/password)" http://$(ipconfig getifaddr en0):8080/v1/models
  ```

## 4. Accès réseau

- **L'IP du Mac change selon le réseau** (maison, travail). `./status.sh` affiche l'IP de `en0`/`en1` et l'URL complète. À la maison, au moment de l'installation : `192.168.1.92`.
- **Réservation DHCP conseillée à la maison.** Dans l'interface de la box, réservez une IP fixe pour l'adresse MAC du Mac (`ifconfig en0 | grep ether`). Les clients n'auront plus à changer leur configuration.
- **Nom Bonjour** : `<NOM_DU_MAC>.local` (donné par `scutil --get LocalHostName`). **WSL2 ne résout pas toujours les noms `.local`** : pour Hermes sous WSL2, et en cas de doute, utilisez l'IP.
- **Pare-feu macOS** : désactivé au moment de l'installation, donc rien à autoriser. S'il est activé un jour, autorisez le vrai binaire de `llama-server` (`realpath $(which llama-server)`) et le Python de `venv-dspark` avec `socketfilterfw --add` puis `--unblockapp`. `install.sh` le fait. Ne désactivez pas le pare-feu pour contourner un blocage.
- **Le trafic n'est pas chiffré** (HTTP). N'envoyez pas de données sensibles, en particulier sur le réseau du travail.

## 5. Veille et écran

- **Sur secteur, le Mac ne se met plus en veille** (`pmset -c sleep 0`). L'écran s'éteint après 10 min, et le serveur continue de tourner.
- **Sur batterie, les réglages sont inchangés** : le Mac se met en veille, et le serveur devient injoignable.
- **Un MacBook écran rabattu se met en veille**, sauf s'il est branché **à la fois sur secteur et sur un écran externe** (mode clamshell). Sans écran externe, **laissez l'écran ouvert**.
- `start.sh` lance le serveur sous `caffeinate -s`, qui empêche aussi la veille système sur secteur tant qu'il tourne.

## 6. Performances mesurées

Mesures du 20 octobre 2026, le Mac sur secteur, avec `tools/bench.py` et `tools/load.py`. Les vitesses de génération sont en tokens/s.

**Génération, prompts courts** (environ 650 à 700 tokens générés, 3 essais chacun) :

| Configuration | Code C++ | Prose française |
|---|---|---|
| Flash-Next, sans MTP | 43,8 | 40,3 |
| **Flash-Next + MTP `n-max 2` (retenu)** | **61,4** | **45,5** |
| Flash-Next + MTP `n-max 3` | 64,3 | 40,4 |
| Flash-Next + MTP `n-max 5` | 67,3 | 34,1 |
| 27B Q8_0, llama.cpp | 14,1 | 13,1 |
| 27B 8 bits, mlx-dspark DFlash 2 | 47,5 | 25,7 |

Tokens proposés par le MTP et acceptés : 89 % sur le code, 57 % sur la prose avec `n-max 2`, et environ 61 % à 60K tokens de contexte.

**Charge, prompts longs** (500 tokens générés) :

| Scénario | Lecture du prompt | Génération | Durée totale |
|---|---|---|---|
| Flash-Next, 1 utilisateur, prompt de 60K | 650 tok/s (92 s) | 45,7 | 103 s |
| Flash-Next, 2 utilisateurs, prompts de 60K | environ 550 tok/s chacun | 33,0 au total | 225 s |
| Flash-Next, 1 utilisateur, prompt de 157K | 518 tok/s (303 s) | 31,1 | 319 s |
| Flash-Next, 2 utilisateurs, prompts de 157K | environ 405 tok/s chacun | 25,6 au total | 13 min |
| Flash-Next, 2 utilisateurs, prompts courts | – | 75,6 au total | – |
| 27B llama.cpp, 1 utilisateur, prompt de 60K | 451 tok/s | 13,6 | 169 s |
| 27B llama.cpp, 2 utilisateurs, prompts de 60K | environ 350 tok/s chacun | 9,7 au total | 386 s |
| 27B mlx-dspark, 1 utilisateur, prompt de 60K | – | – | 153 s |

**Profils 1M** (5 décembre 2026, `tools/bench.py`, 3 essais, réflexion désactivée, prompts courts) :

| Configuration | Code C++ | Prose française |
|---|---|---|
| **Qwen4-35B-A3B + MTP `n-max 2`** (profil `duo`) | **116,7** | **88,3** |
| Inkling 2 Mini (profil `duo`) | 18,3 | 18,4 |
| Inkling 2 Mini seul, contexte 8K | 18,7 | 17,7 |

- MTP de Qwen4 : 69 % de tokens acceptés sur le code, 46 % sur la prose.
- Inkling : environ 3 fois plus lent que prévu (estimation 50 à 70 tok/s), quel que soit le contexte. Tout est sur le GPU (49/49 couches) : c'est l'implémentation des couches bouclées dans llama.cpp, récente. À remesurer après une mise à jour de `llama.cpp-new/`.
- Profil `duo` : les deux modèles prêts 12 s après le lancement ; 89 Go de mémoire GPU au total (limite 110 Go).

**Qwen4, prompts longs** (5 décembre 2026, profil `duo`, 1 utilisateur, réflexion désactivée, en-têtes du SDK macOS, préfixe unique pour éviter le cache) :

| Prompt | Lecture du prompt | Génération | Durée totale |
|---|---|---|---|
| 53K tokens | 1 416 tok/s (37 s) | 88,4 | 40 s |
| 131K tokens | 1 230 tok/s (106 s) | 78,3 | 109 s |
| 547K tokens | 873 tok/s (627 s) | 49,9 | 633 s |
| Flash-Next, 157K (mesure du 20 octobre, pour comparer) | 518 tok/s (303 s) | 31,1 | 319 s |

- Qwen4 lit les longs prompts 2 à 3 fois plus vite que Flash-Next et génère 2,5 fois plus vite à contexte égal.
- Les réponses restent cohérentes avec le contenu du prompt, jusqu'à 547K.
- Non mesuré : 1M (estimation : environ 20 min de lecture à froid), Inkling en long contexte.

**Mémoire** : Flash-Next occupe 97 Go sur le GPU (limite : 110 Go), dont 10,4 Go de cache KV et 5,5 Go de tampons de calcul. Pendant les tests de charge, il restait au moins 19 % de mémoire libre, sans swap. Le 27B Q8_0 occupe 46 Go.

## 7. Contexte retenu

Paramètres communs aux profils llama.cpp (`CTX_ARGS` dans `models.conf`) : `-np 2 -kvu --kv-unified-per-slot 262144 -ctk q8_0 -ctv q8_0 -c 524288`.

- **2 utilisateurs en même temps : 262 144 tokens garantis à chacun.** C'est le contexte natif du modèle, qu'on ne dépasse pas, pour ne pas avoir à utiliser YaRN.
- **Un utilisateur seul : 262 144 tokens**, plafonnés par `--kv-unified-per-slot`.
- **Coût du cache KV en q8_0** : environ 18,4 Kio par token pour Flash-Next (cache principal, index de l'attention creuse et MTP), et 34 Kio par token pour le 27B. Les 524 288 tokens coûtent environ 9,4 Gio pour Flash-Next.
- **Passer à 3 utilisateurs** (`-np 3` dans `CTX_ARGS`, non testé) : environ 174K tokens garantis par utilisateur avec le même `-c 524288`, et toujours 262K pour un utilisateur seul.
  - Pour donner 262K à chacun des 3, il faudrait `-c 786432`, soit environ 14 Gio de cache. Ça tient sur le GPU, mais la RAM deviendrait juste, avec l'embedding n-gram en cache disque.
  - Le 27B tiendrait 3 × 262K sans difficulté.
- **Profil `27b-dspark`** : jusqu'à 262 144 tokens par requête (`--context-window`), une requête à la fois. mlx-dspark ne sert que l'API : l'interface web et ses outils viennent d'un llama-server en mode routeur sans modèle (environ 100 Mo), derrière `tools/dspark-front.py` (voir `start.sh`).
- **Profils 1M** (`qwen4`, `inkling` : `CTX_ARGS_1M` = 2 x 1 048 576 tokens ; `duo` : `models-1m.ini`, 1 x 1 048 576 tokens par modèle). Contexte natif des deux modèles, sans YaRN. Peu de couches ont un cache qui grandit avec le contexte :
  - Qwen4 : 10 couches sur 40 (les autres : Gated DeltaNet, état fixe), environ 11 Kio par token en q8_0, soit environ 11 Gio à 1M ;
  - Inkling : 4 couches globales sur 24 (les autres : fenêtre de 1 024 tokens), mais les couches bouclées gardent un cache par passage : 32 Kio par token en f16 mesurés à 8K, soit environ 17 Gio à 1M en q8_0.
  - Lecture mesurée pour Qwen4 : 547K tokens en 10,5 min (873 tok/s, section 6) ; 1M d'un coup prendrait environ 20 min. 1M sert surtout aux longues sessions, dont le début reste en cache.
- **Lecture des longs prompts** : 400 à 650 tok/s. La première requête d'une session d'agent (7 000 à 12 000 tokens d'instructions) prend 10 à 20 s, puis le serveur garde ce début en cache.

## 8. Modifications système et comment les annuler

| Modification | Annulation |
|---|---|
| `sysctl iogpu.wired_limit_mb=112640` (limite GPU, 0 par défaut) | `sudo sysctl iogpu.wired_limit_mb=0` |
| LaunchDaemon `/Library/LaunchDaemons/fr.local.iogpu-wired-limit.plist` (réapplique la limite au démarrage) | `sudo launchctl bootout system/fr.local.iogpu-wired-limit && sudo rm /Library/LaunchDaemons/fr.local.iogpu-wired-limit.plist` |
| `pmset -c sleep 0 disksleep 0 displaysleep 10 powernap 0` (avant : `sleep 1`, `disksleep 10`, `powernap 1`) | `sudo pmset -c sleep 1 disksleep 10 displaysleep 10 powernap 1` |
| Pare-feu macOS | **non modifié** (désactivé au moment de l'installation) |
| LaunchAgent `~/Library/LaunchAgents/fr.local.llm-server.plist` | `launchctl bootout gui/$(id -u)/fr.local.llm-server && rm ~/Library/LaunchAgents/fr.local.llm-server.plist` |
| Paquets Homebrew `llama.cpp` (+ `ggml`, `libomp`), `hf`, `uv` | `brew uninstall llama.cpp hf uv && brew autoremove` |
| LaunchAgents de la voix `fr.local.whisper-server` et `fr.local.llm-https` | `for L in whisper-server llm-https; do launchctl bootout gui/$(id -u)/fr.local.$L; rm ~/Library/LaunchAgents/fr.local.$L.plist; done` |
| Paquets Homebrew `whisper-cpp` et `caddy`, modèle Whisper (1,6 Go) | `brew uninstall whisper-cpp caddy && brew autoremove && rm -rf models/whisper voice/tls` |
| Colima, `docker`, VM, conteneurs `setup-llm-tools`, `setup-llm-web` et `setup-llm-searxng` (environ 2,5 Go sur disque) | `brew services stop colima && colima delete -f && brew uninstall colima docker && brew autoremove` ; les fichiers produits (volume `setup-llm-fichiers`) disparaissent avec la VM ; dossier vide `~/LLM-fichiers` : `rmdir ~/LLM-fichiers` |
| Jeton Hugging Face `~/.cache/huggingface/token` | `hf auth logout`, puis révoquez le jeton sur huggingface.co |
| Modèles (environ 175 Go), venv, Python, journaux, mot de passe | `rm -rf models venv-dspark python logs password` dans ce dossier |
| Diffusion : LaunchAgents `fr.local.diffusion` et `fr.local.llm-mode`, venv, modèles (environ 50 Go dans `models/`) | `for L in diffusion llm-mode; do launchctl bootout gui/$(id -u)/fr.local.$L; rm ~/Library/LaunchAgents/fr.local.$L.plist; done; rm -rf setup-diffusion/venv setup-diffusion/outputs setup-diffusion/cache mode models/flux.2-klein-4b models/wan2.2-ti2v-5b` ; modèles optionnels : `rm -rf models/klein-encoder models/flux.2-klein-9b models/klein-encoder-9b models/MOSS-Image models/loras` ; remettre le LLM avant : `./mode.sh llm` |

## 9. Réinstaller : `install.sh`

```bash
cd /Users/amaury/DEV/SETUP-LLM
./install.sh            # tout
./install.sh --help     # options : --no-dspark, --no-models, --no-tools, --no-voice, --no-diffusion, --no-sudo, --yes
```

Le script rejoue toute l'installation et peut être relancé sans risque : chaque étape vérifie d'abord ce qui est déjà fait. Il :
1. vérifie le matériel ;
2. installe Homebrew, `llama.cpp`, `hf` et `uv`, et contrôle que llama.cpp gère `qwen4exp` et le MTP ;
3. règle la limite GPU et le LaunchDaemon (`sudo`) ;
4. télécharge les modèles, dont le fichier de vision de Flash-Next (`mmproj-F16.gguf`) et le modèle de dictée Whisper (`ggml-large-v3-turbo.bin`), avec vérification de la taille et du sha256, et 5 essais en cas de coupure ;
5. installe mlx-dspark et le lien `models/mlx-alias/qwen3.8-27b` ;
6. crée le mot de passe s'il n'existe pas, puis installe Colima et les conteneurs de l'interface web : outils (shell, fichiers) et recherche web avec SearXNG (`tools-runtime/setup.sh`, sauf avec `--no-tools`), et enfin `whisper-cpp` et `caddy` pour la voix (sauf avec `--no-voice`) ;
7. crée le venv de la diffusion (`setup-diffusion/venv`, Python 3.12, PyTorch, diffusers, Gradio) et télécharge FLUX.2 klein 4B et Wan 2.2 TI2V 5B dans `models/` (environ 50 Go, sauf avec `--no-diffusion`), puis installe les LaunchAgents : serveur ; pour la voix `fr.local.whisper-server` et `fr.local.llm-https` ; pour la diffusion `fr.local.diffusion` et `fr.local.llm-mode` ;
8. règle la veille avec `pmset` (`sudo`) ;
9. autorise les serveurs dans le pare-feu s'il est actif (`sudo`) ;
10. vérifie l'accès via l'IP du réseau (200 avec le mot de passe, 401 sans) et, pour le profil `flash`, que la vision est active ; contrôle aussi que les outils tournent dans le conteneur isolé, que `web_search` répond, que le HTTPS (port 443) répond et que la dictée transcrit une phrase générée par `say` ;
11. construit `webui/` (interface web avec la documentation clients) et redémarre le service pour la servir.

Il demande confirmation avant chaque `sudo` et chaque gros téléchargement, sauf avec `--yes`. Installé dans un autre dossier que `/Users/amaury/DEV/SETUP-LLM`, il adapte les chemins absolus des scripts.

Avant de lancer un gros téléchargement, connectez-vous à Hugging Face, sinon le débit est limité :
```bash
hf auth login --token "$(pbpaste)"
```
Il faut un jeton de type « Read », copié dans le presse-papiers.

## 10. Fichiers du dépôt

| Fichier | Rôle |
|---|---|
| `SETUP_LLM_SERVER.md` | le plan d'installation d'origine |
| `LICENSE` | licence MIT |
| `install.sh` | installation complète et idempotente |
| `models.conf` | profils de modèles et paramètres serveur |
| `models-1m.ini` | presets du profil `duo` (Qwen4 et Inkling chargés ensemble par llama-server en mode routeur) |
| `start.sh`, `switch.sh`, `status.sh`, `set-password.sh` | exploitation au quotidien |
| `mode.sh` | bascule LLM ↔ diffusion |
| `tools/mode-server.py` | pages d'attente et API de bascule sur le port du moteur arrêté (LaunchAgent `fr.local.llm-mode`), liste et changement des modèles (`/profiles`) |
| `tools/dspark-front.py` | profil `27b-dspark` : frontal du port 8080 qui envoie la génération à mlx-dspark (127.0.0.1:8081) et l'interface web et les outils à llama-server en mode routeur sans modèle (127.0.0.1:8082) |
| `setup-diffusion/` | diffusion : `app.py` (page Gradio), `gen_image.py` et `gen_video.py` (ligne de commande, en mode diffusion), `start.sh` (lancé par le LaunchAgent), `setup-diffusion.md` (choix des modèles, réglages, journal) |
| `system/fr.local.diffusion.plist`, `system/fr.local.llm-mode.plist` | LaunchAgents de la diffusion et de la bascule (`@ROOT@` remplacé par `install.sh`) |
| `system/fr.local.llm-server.plist` | modèle du LaunchAgent (`@ROOT@` remplacé par `install.sh`) |
| `system/fr.local.iogpu-wired-limit.plist` | LaunchDaemon de la limite GPU |
| `tools/bench.py` | vitesse de génération (code et prose) : `PORT=8080 MODEL=qwen3.8-flash-next python3 tools/bench.py essai 3` |
| `tools/load.py` | test de charge avec 1 puis 2 utilisateurs et prompts longs : `python3 tools/load.py essai 60000` |
| `CLIENTS.md`, `clients/*.md` | guides de connexion pour les utilisateurs |
| `tools/build-webui.py` | construit `webui/` (ou `webui-new/` avec `--new`, pour les profils sur `llama.cpp-new/`) : copie de l'interface web de llama-server, avec l'entrée Documentation et la doc clients en HTML |
| `webui-src/` | sources ajoutées à cette copie : `inject.js` (entrées Documentation et Fichiers, dossier par conversation, boutons Télécharger dans le chat, micro et lecture à voix haute), `docs.css` (style de la doc) |
| `voice/` | voix de l'interface web : `whisper.sh` (dictée, `whisper-server`), `https.sh` et `Caddyfile` (HTTPS sur les ports 443 et 8443, redirection depuis le port 80, certificat auto-signé) |
| `system/fr.local.whisper-server.plist`, `system/fr.local.llm-https.plist` | LaunchAgents de la voix (`@ROOT@` remplacé par `install.sh`) |
| `tools-runtime/` | outils de l'interface web : `Dockerfile` (image du conteneur du shell), `setup.sh` (Colima, images, conteneurs), `ui-config.json` (message système par défaut), `mcp.json` (serveur MCP de recherche web), `web/` (serveur MCP `server.py`), `searxng/` (image et réglages SearXNG) |

Ne sont pas versionnés (voir `.gitignore`) : `models/`, `logs/`, `password`, `venv-dspark/`, `python/`, `webui/` et `webui-new/` (régénérés par `tools/build-webui.py`), `llama.cpp-new/` (compilé par `install.sh`), `mode`, `setup-diffusion/venv/`, `setup-diffusion/outputs/`, `setup-diffusion/cache/`.

## 11. Problèmes connus

- **Claude Code ne fonctionne pas** avec le modèle principal (`Jinja Exception: System message must be at the beginning`). Utilisez OpenCode ou Qwen Code.
- **Inkling 2 Mini lent sous llama.cpp** : 18 tok/s mesurés au lieu de 50 à 70 attendus (section 6). Pas de décodage spéculatif pour lui dans llama.cpp mainline.
- **Profil `duo` : les autres modèles répondent `model not found`.** Seuls `qwen4-35b-a3b` et `inkling-2-mini` sont chargés ; pour Flash-Next ou le 27B, changer de profil.
- **Interface web : une copie par llama-server.** `webui/` est celle du llama.cpp Homebrew, `webui-new/` celle de `llama.cpp-new/`. `tools/build-webui.py` refuse de copier l'interface du mauvais binaire (il compare avec `/props`) ; après une mise à jour de l'un ou l'autre, relancer le script avec ou sans `--new`, pendant qu'un profil de ce binaire tourne. Le service worker de `llama.cpp-new` est `/service-worker.js` (et non plus `/sw.js`) : s'il manque dans la copie, llama-server sert à sa place un worker qui se désinstalle et recharge la page, ce qui donne une page vide en boucle (constaté le 05/12/2026 sur `https://…:8443`). Le script le copie, refuse de copier ce worker de suppression, et ajoute l'empreinte de l'index à sa version pour que les navigateurs relisent l'index après chaque reconstruction.
- **Un très long prompt bloque l'autre utilisateur.** Le serveur lit les prompts l'un après l'autre : deux prompts de 157K envoyés en même temps mettent environ 13 minutes.
- **Command Line Tools** : l'éditeur de liens refuse le SDK par défaut, `MacOSX27.0.sdk` (`tapi error: malformed file`). Compilez avec `-isysroot /Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk`, ou mettez à jour les Command Line Tools (`softwareupdate --list`).
- **Python 3.15 Homebrew (OpenSSL 4.0)** : des délais dépassés pendant l'établissement des connexions chiffrées ont été constatés avec `pip` et `hf`. C'est pourquoi mlx-dspark tourne sur un Python 3.12 géré par `uv`.
- **Vidéo Wan 2.2 détruite par un long prompt négatif** (saturée et bruitée dès la première image). C'est le cas sur MPS avec la liste habituelle, en anglais comme dans la version chinoise officielle, en bf16 comme en float32. La page utilise donc un prompt négatif court (`low quality, blurry, watermark, text, deformed`).
- **`from_pipe` de diffusers convertit tout en float32 quand on ne lui donne pas de `dtype`.** Partager Wan entre texte et image vers vidéo avec `from_pipe` doublait la mémoire et rendait la vidéo 2,3 fois plus lente. `app.py` construit donc le second pipeline à partir des composants du premier.
- **Le téléchargement de FLUX.2 klein 9B du 01/11 n'a pas ramené `vae/`.** C'est le VAE commun à la famille FLUX.2 (même `config.json`, même taille) : il a été copié depuis `models/flux.2-klein-4b/vae`. Sans lui, la page cache le modèle.
- **Gradio copie chaque fichier affiché dans son cache**, ce qui n'est pas désactivable ; par défaut dans `/var/folders`, où les copies restaient après suppression. `start.sh` le place dans `setup-diffusion/cache/` (`GRADIO_TEMP_DIR`), que la page vide.
- **Mot de passe en clair dans la liste des processus pour le profil `27b-dspark`** : mlx-dspark n'accepte la clé qu'en argument, elle est donc visible avec `ps` pour les autres comptes de ce Mac.

## 12. Historique des modifications

Chaque modification faite après l'installation, avec l'endroit où elle est rejouée par `install.sh`.

| Date | Modification | Fichiers | Rejoué par `install.sh` |
|---|---|---|---|
| 20/10/2026 | Installation initiale, étapes 0 à 12 de `SETUP_LLM_SERVER.md` | tout le dépôt | étapes 0 à 10 |
| 21/10/2026 | **Niveaux de réflexion** Medium (2 048), High (8 192) et Max (24 576, par défaut) dans les guides clients, avec une commande qui crée le fichier de configuration (OpenCode, Qwen Code, Hermes) | `CLIENTS.md`, `clients/*.md` | — (côté clients) |
| 21/10/2026 | **Plafond de réflexion du serveur** relevé de 4 096 à 24 576 tokens : le niveau Max de l'interface web et les clients qui n'envoient rien (Aider, Codex) en profitent | `models.conf` | oui, via `models.conf` |
| 21/10/2026 | **Documentation dans l'interface web** : entrée Documentation sous Settings, ou `http://<IP_DU_MAC>:8080/?docs` | `tools/build-webui.py`, `webui-src/`, `start.sh` (`--path`), `.gitignore` | étape 11 |
| 24/10/2026 | **Qwen Code** : variable `QWEN_USAGE_STATISTICS_ENABLED=false` (Linux, macOS, WSL2, PowerShell, `cmd`) pour couper les statistiques d'usage | `clients/QWEN-CODE.md` | — (côté clients) |
| 24/10/2026 | **Vision pour Flash-Next** : `mmproj-F16.gguf` (862 Mio, `unsloth/Qwen3.8-Flash-Next-GGUF`) et `--mmproj` dans le profil `flash`. Corrige `image input is not supported - hint: … you may need to provide the mmproj` | `models.conf`, `install.sh`, `CLIENTS.md` (Cline : Image Support) | étape 3 (téléchargement), étape 10 (contrôle) |
| 25/10/2026 | **Création de fichiers depuis l'interface web** : outils de llama-server (`--tools all`) exécutés dans un conteneur isolé (Colima, `setup-llm-tools`, sans réseau, seul `~/LLM-fichiers` partagé) ; bouton **Télécharger** dans les réponses et entrée **Fichiers** du menu ; message système par défaut. Répond à « Relance llama-server avec l'argument --agent », que le modèle proposait sans outils | `tools-runtime/`, `start.sh`, `models.conf` (`TOOLS_CONTAINER`), `webui-src/inject.js`, `webui-src/docs.css`, `install.sh`, `CLIENTS.md` | étape 6 bis (Colima et conteneur), étape 11 (interface web) |
| 25/10/2026 | **Recherche web depuis l'interface web** : outils `web_search` et `web_fetch_page` (serveur MCP `tools-runtime/web/server.py` dans `setup-llm-web`, SearXNG dans `setup-llm-searxng`, Internet sans accès à `~/LLM-fichiers` ni au LAN). Le shell reste hors ligne | `tools-runtime/` (`web/`, `searxng/`, `mcp.json`, `setup.sh`, `ui-config.json`), `start.sh`, `models.conf` (`WEB_CONTAINER`), `install.sh`, `CLIENTS.md` | étape 6 bis, étape 10 (contrôle) |
| 25/10/2026 | **Voix dans l'interface web** : dictée (bouton micro, `whisper-server` avec `large-v3-turbo`, sur le Mac) et lecture à voix haute des réponses (voix du navigateur, français ou anglais). Accès HTTPS sur le port 8443 (Caddy, certificat auto-signé), le micro étant refusé en HTTP | `voice/`, `system/fr.local.whisper-server.plist`, `system/fr.local.llm-https.plist`, `webui-src/inject.js`, `install.sh`, `status.sh`, `.gitignore`, `CLIENTS.md` | étape 3 (modèle), étape 6 ter, étape 7, étape 10 (contrôle) |
| 26/10/2026 | **Un dossier par conversation et suppression des fichiers** : chaque conversation de l'interface web a son dossier `/work/<id>`, effacé avec elle ; fichiers dans le volume Docker `setup-llm-fichiers` au lieu de `~/LLM-fichiers`, `/work` non listable pour qu'un utilisateur ne voie pas les fichiers d'un autre ; menu **Fichiers** limité aux conversations du navigateur, avec **Supprimer** | `webui-src/inject.js`, `webui-src/docs.css`, `tools-runtime/Dockerfile`, `tools-runtime/setup.sh`, `tools-runtime/ui-config.json`, `install.sh`, `CLIENTS.md` | étape 6 bis, étape 11 |
| 01/11/2026 | **Mode diffusion et bascule LLM ↔ diffusion** : page Gradio (FLUX.2 klein 4B pour les images, Wan 2.2 TI2V 5B pour la vidéo) qui remplace le LLM en mémoire ; bascule par `mode.sh`, par l'entrée **Images et vidéo** de l'interface web ou par le bouton de la page de diffusion ; en mode diffusion, le port 8080 répond 503 avec un message clair ; mode gardé au redémarrage | `mode.sh`, `tools/mode-server.py`, `setup-diffusion/`, `system/fr.local.diffusion.plist`, `system/fr.local.llm-mode.plist`, `system/fr.local.llm-server.plist` (`KeepAlive`), `start.sh`, `switch.sh`, `status.sh`, `models.conf`, `voice/Caddyfile`, `webui-src/inject.js`, `tools/build-webui.py`, `install.sh`, `.gitignore`, `CLIENTS.md` | étape 6 quater, étape 7, étape 9 |
| 01/11/2026 | **Diffusion, modèles et page** : modèles de diffusion déplacés du cache Hugging Face vers `models/` ; liste **Modèle image** (FLUX.2 klein 4B et 9B, encodeurs sans refus, MOSS-Image) limitée aux modèles présents et complets, relue à chaque ouverture ; LoRA pour klein (`models/loras/`, filtrées par modèle, curseur de force, dépendance `peft`) ; suppression depuis la page (sélection par défaut de la dernière image, passage à la suivante, copies du cache effacées) ; cache de Gradio dans `setup-diffusion/cache/` | `setup-diffusion/app.py`, `setup-diffusion/start.sh`, `setup-diffusion/gen_image.py`, `setup-diffusion/gen_video.py`, `setup-diffusion/setup-diffusion.md`, `install.sh` (`--local-dir`, `peft`), `.gitignore`, `CLIENTS.md` | étape 6 quater |
| 07/11/2026 | **Changement de modèle depuis l'interface web** : section **Modèles du serveur** dans la fenêtre **Models** (profils de `models.conf`, bouton **Charger**), aussi sur les pages d'attente des ports 7860 et 8080 ; `switch.sh` prend le verrou de `mode.sh` et attend que le modèle réponde. **Interface web en profil 27b-dspark** : `tools/dspark-front.py` sur le port 8080, mlx-dspark sur 127.0.0.1:8081, llama-server en mode routeur sans modèle sur 127.0.0.1:8082 pour l'interface et les outils ; le frontal ajoute les statistiques (t/s), traduit `thinking_budget_tokens` en `reasoning_effort` et garde le flux vivant pendant les appels d'outils ; mlx-dspark passe de 2048 à 65536 tokens par réponse par défaut (`--default-max-tokens`), la réflexion était coupée | `tools/mode-server.py` (`GET`/`POST /profiles`), `tools/dspark-front.py`, `start.sh`, `switch.sh`, `mode.sh`, `models.conf` (`DSPARK_PORT`, `UI_PORT`), `voice/Caddyfile` (`/setup-llm-profiles`), `webui-src/inject.js`, `CLIENTS.md` | étape 7, étape 11 |
| 25/10/2026 | **Préparation à la publication** : aucun secret dans les fichiers suivis ni dans l'historique (mot de passe, jeton Hugging Face, clés) ; prénom, nom du Mac et exemple SSH anonymisés ; `SETUP_M5.md` (notes personnelles) retiré du dépôt ; licence MIT ; encadré « Utiliser ce dépôt sur votre machine » | `README.md`, `CLIENTS.md`, `clients/HERMES.md`, `LICENSE`, `.gitignore` | — (documentation) |
| 05/12/2026 | **Qwen4-35B-A3B et Inkling 2 Mini en contexte 1M** : llama.cpp `b12999` compilé dans `llama.cpp-new/` (Homebrew inchangé pour les profils d'origine), binaire choisi par profil (`LLAMA_BIN`) ; profils `qwen4`, `inkling` (2 x 1M) et **`duo`** (les deux chargés ensemble par llama-server en mode routeur, `models-1m.ini`, choix par le nom du modèle, 1M chacun), `duo` par défaut ; interface web `webui-new/` (`tools/build-webui.py --new`, contrôle du binaire qui tourne) ; `inject.js` gère le champ de saisie CodeMirror de la nouvelle interface (micro, texte dicté inséré par l'EditorView) ; mesures section 6 (Qwen4 : 117 tok/s en code, prompt de 547K lu en 10,5 min) ; guides OpenCode, Hermes, Qwen Code et `CLIENTS.md` avec Qwen4 par défaut et Inkling. Jeveration (images, NUS) écarté : CUDA seulement, 512 px | `models.conf`, `models-1m.ini`, `start.sh`, `tools/build-webui.py`, `tools/mode-server.py`, `install.sh` (étape 3 bis, `--no-1m`), `.gitignore`, `CLIENTS.md`, `clients/*.md`, `webui-src/inject.js` | étape 1, étape 3, étape 11 |
| 13/12/2026 | **Qwen4-35B-A3B Q8_0 et BF16, profils de test `qwen4-q8` et `qwen4-bf16`** : Q8_0 (38,2 Go en mémoire GPU) et BF16 sans quantification (71,9 Go), embedding n-gram de même précision (21,8 et 41 Go) gardé sur le SSD avec `-ot`, MTP intégrée, vision, 1 slot de 1M ; modèles exposés `qwen4-35b-a3b-q8` et `qwen4-35b-a3b-bf16` (noms distincts de la version UD-Q4_K_XL) ; téléchargements optionnels `install.sh --qwen4-q8` et `--qwen4-bf16` | `models.conf`, `start.sh`, `install.sh` (étape 3 bis, `--qwen4-q8`, `--qwen4-bf16`), `CLIENTS.md` | étape 3 |
| 14/12/2026 | **HTTPS sans numéro de port, et 403 « Cross-origin request not allowed » sur l'IP du Mac corrigé** : Caddy écoute sur 443 (`https://<IP_DU_MAC>`, 8443 gardé pour les anciens liens) et redirige le port 80 vers HTTPS. Avec les outils de l'interface, llama.cpp-new n'accepte par 127.0.0.1 que des requêtes dont `Host` est local : Caddy envoie `Host: 127.0.0.1:8080` et réécrit `Origin` quand il désigne la page elle-même ; une page d'un autre site reste refusée. Après le changement d'adresse, mot de passe à ressaisir et conversations de l'ancienne adresse non reprises (autre origine pour le navigateur) | `voice/Caddyfile`, `voice/https.sh`, `webui-src/inject.js`, `status.sh`, `install.sh`, `tools/mode-server.py`, `CLIENTS.md` | étape 6 ter |
| 14/12/2026 | **Interface web : entrée de menu « Modèles du serveur »** (lien direct `/?docs=models`, ou clic sur le nom du modèle dans la barre de saisie quand un seul modèle est chargé) : liste des profils avec le bouton **Charger**, quel que soit le profil chargé. Avec un profil à un seul modèle (`qwen4`, `qwen4-q8`, `qwen4-bf16`, `inkling`), llama.cpp-new n'ouvre pas de menu sur le nom du modèle, et la section accrochée à ce menu n'apparaissait pas : plus moyen de changer de modèle depuis la page | `webui-src/inject.js` | étape 11 |
| 14/12/2026 | **MOSS-Image retiré de la documentation** : son dépôt Hugging Face (`axiomofmind/Moss-image-v2-uncensored-lora`) répond 401 sans compte, il n'est plus téléchargeable. Le code de `setup-diffusion/app.py` est inchangé : une copie déjà présente dans `models/MOSS-Image/` reste proposée par la page | `README.md`, `CLIENTS.md`, `setup-diffusion/setup-diffusion.md` | étape 6 quater |
| 13/12/2026 | **Liens de téléchargement des modèles** dans le README (Hugging Face, avec la commande `hf download` de chaque profil) | `README.md` | section 1 |
| 13/12/2026 | **Qwen Code : liste des modèles mise à jour automatiquement** : `tools/qwen-code-models.py` lit `GET :7860/profiles` et écrit dans `~/.qwen/settings.json` un modèle par nom exposé des profils disponibles (fichiers présents), garde les réglages existants et les autres fournisseurs ; à lancer avant `qwen` par une fonction zsh ; niveau de réflexion choisi par **`/effort`** (`capabilities.reasoning` par modèle, `reasoning_effort` retiré d'`extra_body`), plafond `thinking_budget_tokens` 65536 et `max_tokens` 98304 | `tools/qwen-code-models.py`, `clients/QWEN-CODE.md` (3.2 bis) | étape 11 |

**Après une modification d'un guide `.md`**, régénérez la doc de l'interface web : `uv run --no-project --with markdown python tools/build-webui.py`.
