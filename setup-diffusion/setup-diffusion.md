# Setup diffusion (images et vidéo) sur MacBook Pro M5 Max 128 Go

Projet : setup-diffusion, intégré au serveur LLM
Répertoire : /Users/amaury/DEV/SETUP-LLM/setup-diffusion
Dernière mise à jour : 1er novembre 2026

## Objectif

Avoir en local, sur le Mac, l'équivalent de ce que font ChatGPT ou Grok pour les images : une page web avec un champ de prompt, la possibilité d'y glisser des images, et en sortie une image, une image modifiée ou une vidéo. Tout tourne en Python avec diffusers et Gradio, sans logiciel tiers. Des scripts en ligne de commande permettent les mêmes générations sans passer par la page.

La diffusion partage le Mac avec le serveur LLM (voir ../README.md). Les deux ne tiennent pas ensemble en mémoire : le LLM occupe environ 105 Go. Un seul moteur est donc chargé à la fois, et on bascule avec `mode.sh` ou les boutons des pages web.

## Ce que fait la page

| Je veux | Images jointes | Ce qui se passe | Modèle |
|---|---|---|---|
| Image | aucune | création à partir du texte | FLUX.2 klein 4B |
| Image | 1 à 4 | modification de la première image, ou combinaison (style, objet, personnage) selon le prompt | FLUX.2 klein 4B |
| Vidéo | aucune | vidéo à partir du texte | Wan 2.2 TI2V 5B |
| Vidéo | 1 ou plus | la première image est animée selon le prompt | Wan 2.2 TI2V 5B |

La case « Repartir de la dernière image générée » ajoute automatiquement la dernière image produite en tête des références. On peut ainsi enchaîner les retouches comme dans ChatGPT (« rends le ciel plus orange », puis « ajoute un chat sur le toit »), ou animer l'image qu'on vient de créer en passant sur Vidéo.

Différence avec ChatGPT ou Grok : il n'y a pas de LLM qui interprète la demande. On choisit soi-même Image ou Vidéo, et chaque prompt est traité seul, sans mémoire de la conversation. Le LLM étant déchargé en mode diffusion, il ne peut pas reformuler les prompts en même temps.

## Choix des modèles

FLUX.2 klein 4B (Black Forest Labs) fait à la fois la création, la modification et les références multiples, en 4 étapes. Licence Apache 2.0, donc usage commercial possible. C'est le meilleur compromis sur Mac à ce jour.

Wan 2.2 TI2V 5B (Alibaba) fait texte vers vidéo et image vers vidéo avec le même modèle, en 720p à 24 images par seconde. Licence Apache 2.0. Il remplace Wan 2.1 1.3B (moins bon) et Wan 2.1 I2V 14B (trop lourd et trop lent sur Mac).

Aucun des deux n'est soumis à conditions sur Hugging Face : le téléchargement se fait sans jeton.

## Matériel et mémoire

En mode diffusion, le LLM est déchargé. La page garde donc les trois pipelines en mémoire (MAX_LOADED=3) : image, texte vers vidéo, image vers vidéo. Les deux pipelines vidéo partagent les poids de Wan. Mesuré : 42 Go pour les trois, après une génération de chaque.

Après chaque génération, la page rend à macOS les buffers de calcul que MPS garde en cache : plus de 50 Go après une vidéo. Sans cela, la génération suivante approchait la limite de mémoire GPU et devenait deux fois plus lente.

La génération reste nettement plus lente que sur une carte NVIDIA, surtout pour la vidéo.

## Installation

Tout est fait par `../install.sh` (étape 6 quater ; option `--no-diffusion` pour la sauter) :
- **venv** : `setup-diffusion/venv`, créé avec uv (Python 3.12), avec torch, torchvision, diffusers, transformers, accelerate, sentencepiece, protobuf, ftfy, huggingface_hub, imageio, imageio-ffmpeg, gradio et peft. Pas besoin de Python Homebrew.
- **modèles** : téléchargés dans `../models/` (dossier des modèles LLM) après confirmation, soit environ 50 Go :
  - FLUX.2 klein 4B, environ 16 Go, dans `models/flux.2-klein-4b`, sans le fichier `flux-2-klein-4b.safetensors` (7,75 Go), copie du transformer qui ne sert pas à diffusers ;
  - Wan 2.2 TI2V 5B, 34,2 Go, dans `models/wan2.2-ti2v-5b`.
- **LaunchAgents** :
  - `fr.local.diffusion` : la page, lancée par `start.sh`, seulement en mode diffusion ;
  - `fr.local.llm-mode` : la bascule.

Installation à la main, équivalente :

```
cd /Users/amaury/DEV/SETUP-LLM/setup-diffusion
uv venv --python 3.12 venv
VIRTUAL_ENV=$PWD/venv uv pip install torch torchvision diffusers transformers accelerate sentencepiece protobuf ftfy huggingface_hub imageio imageio-ffmpeg gradio peft
hf download black-forest-labs/FLUX.2-klein-4B --local-dir ../models/flux.2-klein-4b --exclude 'flux-2-klein-4b.safetensors' --exclude '*.jpg'
hf download Wan-AI/Wan2.2-TI2V-5B-Diffusers --local-dir ../models/wan2.2-ti2v-5b
```

Vérification :

```
venv/bin/python -c "import torch; print('MPS :', torch.backends.mps.is_available())"
venv/bin/python -c "from diffusers import Flux2KleinPipeline, WanPipeline, WanImageToVideoPipeline; print('pipelines OK')"
```

Vérifié le 1er novembre 2026 avec torch 2.15.0, diffusers 0.42.1 et Gradio 6.31.0.

## Structure du dossier

```
setup-diffusion/
  venv/                 environnement Python (non versionné)
  app.py                page web
  gen_image.py          image en ligne de commande
  gen_video.py          vidéo en ligne de commande
  start.sh              lancé par le LaunchAgent fr.local.diffusion
  outputs/              images, vidéos, et un .json par fichier : prompt, seed, réglages, durée (non versionné)
  cache/                copies temporaires faites par Gradio (images affichées et jointes), effacées après une heure (non versionné)
  setup-diffusion.md    ce fichier
```

## La page web

```
cd /Users/amaury/DEV/SETUP-LLM
./mode.sh diffusion     # décharge le LLM, lance la page
./mode.sh llm           # décharge la diffusion, relance le LLM
./mode.sh               # affiche le mode
```

Accès sur http://localhost:7860 depuis le Mac, ou http://IP_DU_MAC:7860 depuis un autre PC du réseau. Le mot de passe est celui du serveur LLM (fichier `../password`), avec un nom d'utilisateur au choix.

Bascule depuis un navigateur :
- **vers la diffusion** : entrée « Images et vidéo » du menu de l'interface web du LLM, ou page http://IP_DU_MAC:7860 en mode LLM (une page d'attente y propose la bascule) ;
- **vers le LLM** : panneau « Repasser en mode LLM » de la page de diffusion, ou page http://IP_DU_MAC:8080 en mode diffusion.

Utilisation :
- choisir Image ou Vidéo, écrire le prompt, glisser les images éventuelles dans le champ, valider avec Entrée ;
- en mode Image, la liste « Modèle image » choisit le modèle : FLUX.2 klein (encodeur officiel ou variante), ou MOSS-Image (voir plus bas). Le curseur « Étapes image » prend la valeur du modèle choisi ;
- la barre de progression indique le chargement du modèle, puis les étapes ;
- les réglages (format, étapes, nombre d'images, seed) sont dans le panneau Réglages ;
- pour reproduire un résultat, reprendre la seed indiquée sous l'image ;
- pour effacer un résultat : la dernière image générée est sélectionnée d'office (cadre orange) ; cliquer une autre vignette pour en choisir une autre (elle s'affiche en grand, avec son nom), puis « Supprimer la sélection ». La sélection passe ensuite à l'image suivante du flux : des clics successifs effacent les images l'une après l'autre. Le `.json` associé part avec, ainsi que les copies du fichier dans `cache/`. La page n'efface que des fichiers de `outputs/`, et seulement ceux de la session : les sessions passées se nettoient dans le dossier.

Modèles : `install.sh` n'installe que FLUX.2 klein 4B et Wan 2.2 ; les autres (encodeurs uncensored, klein 9B, MOSS-Image, LoRA) sont optionnels, à déposer dans `models/` à la main. Liste des modèles connus : dictionnaire `IMAGE_VARIANTS` de `app.py`. À chaque ouverture de la page, `app.py` regarde ce qui est présent et complet (`model_index.json` et chaque composant : transformer, VAE, scheduler, tokenizer, encodeur) :
- un modèle absent ou incomplet n'apparaît pas dans la liste ; ajouté ou complété, il apparaît en rechargeant la page, sans redémarrage ;
- sans Wan 2.2, le choix « Vidéo » disparaît ; sans aucun modèle d'image, le choix « Image » disparaît ;
- un modèle retiré pendant que la page est ouverte : la génération s'arrête avec un message.

Téléchargement des modèles optionnels (sources retrouvées par le numéro de version gardé par `hf download` dans chaque dossier) :

```
cd /Users/amaury/DEV/SETUP-LLM
# encodeur de klein 4B sans refus (dépôt gated : accepter la licence sur sa page, puis hf auth login) ; 8 Go sans les GGUF
caffeinate -i hf download ponpoke/flux2-klein-4b-uncensored-text-encoder --local-dir models/klein-encoder --exclude '*.gguf'
# MOSS-Image avec LoRA fusionnée : seulement le dossier merged-model/ du dépôt, 27,2 Go
caffeinate -i hf download axiomofmind/Moss-image-v2-uncensored-lora --include 'merged-model/*' --local-dir models/.moss-tmp
mv models/.moss-tmp/merged-model models/MOSS-Image && rm -rf models/.moss-tmp
```

klein 9B et LoRA : voir plus bas.

MOSS-Image (`models/MOSS-Image`, 25 Go : DiT 9,5 Go, encodeur Qwen3.5 9B 16 Go, VAE de FLUX.2) :
- pipeline personnalisé, `pipeline_moss_image.py` dans le dossier du modèle. Il a été lu avant intégration : code de modèle seul, sans accès réseau ni fichier. `app.py` l'exécute sans `trust_remote_code` ;
- MPS ne gère pas le float64 de l'embedding du temps. `app.py` remplace au chargement ces trois lignes (`MOSS_MPS_PATCH`) par le même calcul sur le CPU. Le fichier du modèle n'est pas modifié. S'il change, la page le signale ;
- texte vers image seulement : une image jointe est refusée avec un message ;
- réglages de validation du modèle : 30 étapes, guidance 3. Mesure : 110 s par image 1024×1024.

LoRA pour FLUX.2 klein (liste « LoRA » et curseur « Force » de la page) :
- déposer le fichier `.safetensors` dans `models/loras/`, puis recharger la page : la liste est relue à chaque ouverture, sans redémarrage ;
- la liste ne montre que les LoRA du modèle choisi : `app.py` lit dans l'en-tête du fichier le nombre de blocs touchés (klein 4B : 5 doubles et 20 simples ; klein 9B : 8 et 24). Les LoRA publiées pour klein visent presque toutes le 9B ;
- elle s'applique au transformer, commun aux variantes d'un même klein, donc aussi avec l'encodeur uncensored. MOSS-Image l'ignore ;
- force 1 par défaut, de 0 à 1,5 ; « Aucune » la désactive sans la décharger ;
- mot déclencheur éventuel : voir la page de la LoRA, et l'écrire dans le prompt ;
- le `.json` de l'image note la LoRA et sa force ; dépendance `peft` (installée par `install.sh`).

FLUX.2 klein 9B (optionnel ; proposé seulement si ses dossiers existent ; environ 35 Go en mémoire, transformer partagé entre ses deux variantes) :

```
cd /Users/amaury/DEV/SETUP-LLM
# dépôts « gated » : accepter la licence sur leur page Hugging Face, puis hf auth login
caffeinate -i hf download black-forest-labs/FLUX.2-klein-9B --local-dir models/flux.2-klein-9b --exclude 'flux-2-klein-9b.safetensors' --exclude '*.jpg'   # 34,7 Go
caffeinate -i hf download ponpoke/flux2-klein-9b-uncensored-text-encoder --local-dir models/klein-encoder-9b --exclude '*.gguf'   # 16,4 Go
```

Le téléchargement du 01/11 n'a pas ramené `vae/`. C'est le VAE commun à la famille FLUX.2 : même `config.json` (même empreinte) et même taille au octet près que celui du 4B. Il a été copié depuis `models/flux.2-klein-4b/vae` (clone APFS, sans place en plus) ; si `models/flux.2-klein-9b/vae` manque après téléchargement :

```
mkdir models/flux.2-klein-9b/vae && cp -c models/flux.2-klein-4b/vae/* models/flux.2-klein-9b/vae/
```

Mesures (1024×1024, 4 étapes) : 12 à 20 s par image, chargement compris ; avec LoRA, 13 à 15 s, la première fois comprise.

LoRA 9B déjà dans `models/loras/` : `klein9b-v2.safetensors` (AntiLeecher/Flux-Klein-v2-Lora) et `klein9b-unlocked-v1.safetensors` (harita001/klein-v2), sha256 vérifiés au téléchargement.

Variantes de FLUX.2 klein : une variante remplace seulement l'encodeur de texte (Qwen3, dossier safetensors avec `config.json`) ; transformer, VAE et tokenizer restent ceux de FLUX.2 klein, partagés en mémoire entre variantes. Une variante dont le dossier manque n'est pas proposée. Variante livrée : `models/klein-encoder/flux2-klein-4b-uncensored-text-encoder` (encodeur « abliterated », sans refus ; les `.gguf` du même dossier ne servent pas à diffusers). Mesure : 4 à 8 s par image, comme l'officiel ; même seed et prompt anodin, image quasi identique.

Variables lues par `app.py` (fixées par `start.sh`) : PASSWORD_FILE, APP_HOST (0.0.0.0 par défaut, 127.0.0.1 pour n'autoriser que le Mac), APP_PORT (7860), LLM_PORT (8080), MAX_LOADED (3), OUT_DIR (outputs), MODELS_DIR (../models). `start.sh` met aussi GRADIO_TEMP_DIR=cache : Gradio copie dans son cache chaque fichier qu'il affiche (ce n'est pas désactivable), et sans cette variable il le fait dans /var/folders, où les copies restaient après suppression. La page y efface les copies de plus d'une heure (`delete_cache`). Il met aussi HF_HUB_OFFLINE=1. Sans cette variable, diffusers interroge le Hub à chaque chargement, et une coupure réseau a fait attendre la première image plus de 9 minutes.

Journal : `../logs/diffusion.log`.

Sécurité : le mot de passe passe en clair sur le réseau local (HTTP). Ne pas rediriger le port sur la box. Pour un accès depuis l'extérieur, passer par un VPN.

## Scripts en ligne de commande

À lancer en mode diffusion, pour que le LLM ne soit pas en mémoire en même temps, et de préférence quand personne n'utilise la page.

```
cd /Users/amaury/DEV/SETUP-LLM
setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "un chat roux sur un toit parisien"
setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "remplace le ciel par un coucher de soleil" photo.jpg
setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "le personnage de la 1re image dans le style de la 2e" perso.png style.png

setup-diffusion/venv/bin/python setup-diffusion/gen_video.py "une vague qui se brise au lever du soleil"
setup-diffusion/venv/bin/python setup-diffusion/gen_video.py "la personne se retourne et sourit" photo.jpg
FRAMES=49 STEPS=40 setup-diffusion/venv/bin/python setup-diffusion/gen_video.py "un drone survole une forêt"
```

Le nombre d'images d'une vidéo doit valoir 4k+1 (17, 33, 49, 81, 121). À 24 images par seconde, 33 images font environ 1,4 s et 121 images environ 5 s.

## Option : mflux (MLX natif)

mflux est une implémentation MLX de FLUX, souvent plus rapide que diffusers sur Mac pour les images. Elle est à installer à part, car elle ne dépend pas de PyTorch :

```
uv tool install --upgrade mflux
mflux-generate-flux2 --help
```

La commande mflux-generate-flux2 couvre FLUX.2 klein. Les options évoluent souvent : toujours vérifier avec --help. Non installé ni testé ici.

## Points d'attention

Prompt négatif de la vidéo : sur MPS, la liste longue habituelle (« overexposed, static, blurry details, subtitles… », ou la version chinoise officielle de Wan) donne une vidéo saturée et bruitée dès la première image. C'est le cas en bf16 comme en float32, avec le prompt en français comme en anglais. Un prompt négatif court (« low quality, blurry, watermark, text, deformed ») donne une vidéo propre. Ne pas l'allonger sans vérifier le résultat.

Partage des poids de Wan : `from_pipe` de diffusers, appelé sans `dtype`, convertit tous les composants en float32. Le transformer partagé passait alors en float32 : 34 Go de plus et une vidéo 2,3 fois plus lente. `app.py` construit le second pipeline vidéo à partir des composants du premier, sans conversion.

Vidéo et MPS : un défaut de corruption progressive des vidéos Wan sur MPS a été signalé en 2026 (sur M3 Pro et M4 Pro, via ComfyUI). Il apparaît quand le nombre d'images augmente. Non observé à 17 images sur le M5 Max ; commencer à 17 ou 33 images, regarder le résultat jusqu'à la fin, puis monter progressivement.

Précision : garder bfloat16. Le float16 donne des images noires avec FLUX. Le VAE de Wan reste en float32.

Références multiples : la page limite volontairement à 4 images. En mode vidéo, seule la première image est utilisée.

Pas de CUDA sur Mac : xformers, bitsandbytes et les modèles en FP8 ne fonctionnent pas.

## Ce qui a été vérifié

Le 26 octobre 2026, sur diffusers 0.42.0 et Gradio 6.30.0 :
- noms des modèles, classes des pipelines et paramètres d'appel, lus dans le code source de diffusers ;
- composants et paramètres Gradio ;
- fonctionnement complet de la page avec des modèles factices : les 4 cas du tableau, plus « Repartir de la dernière image », y compris l'envoi d'images et l'enregistrement des sorties.

Le 1er novembre 2026, sur le M5 Max, avec les vrais modèles (torch 2.15.0, diffusers 0.42.1, Gradio 6.31.0) :
- les 4 cas du tableau ;
- la bascule dans les deux sens : par `mode.sh`, par l'interface web du LLM, par la page de diffusion et par les pages d'attente ;
- la reprise au redémarrage des services, dans le mode enregistré.

## Journal

Date, mode, modèle, réglages, durée, résultat.

| Date | Mode | Réglages | Durée | Résultat |
|---|---|---|---|---|
| 01/11/2026 | Image, FLUX.2 klein | 1024×1024, 4 étapes, seed 42 | 571 s la 1re fois (Hub injoignable), puis 4 à 10 s ; 6 s chargement compris avec HF_HUB_OFFLINE=1 | bon : chat roux sur un toit parisien, tour Eiffel au coucher du soleil |
| 01/11/2026 | Vidéo, texte, Wan 2.2 | 1280×704, 17 images, 30 étapes, long prompt négatif | 143 s | inutilisable : saturée et bruitée dès la 1re image |
| 01/11/2026 | Vidéo, texte, Wan 2.2 | 1280×704, 17 images, 30 étapes, prompt négatif court | 153 à 165 s | bon : vague au lever du soleil |
| 01/11/2026 | Vidéo, image, Wan 2.2 | 1280×704, 17 images, 30 étapes, image FLUX ci-dessus | 377 à 391 s avec `from_pipe`, 159 à 167 s sans | bon, mouvement discret (le chat bouge peu en 0,7 s) |
| 01/11/2026 | Bascule | LLM vers diffusion / diffusion vers LLM | 6 à 50 s / 8 à 22 s | mémoire verrouillée : 107 Go en mode LLM, 4 Go en mode diffusion |
