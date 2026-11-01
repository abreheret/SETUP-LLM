"""
Page web locale de génération d'images et de vidéos (MacBook Pro M5 Max).

Un prompt + des images optionnelles :
  Image, sans image jointe  : FLUX.2 klein 4B, texte vers image
  Image, avec image(s)      : FLUX.2 klein 4B, modification ou références (style, objet, personnage)
  Vidéo, sans image jointe  : Wan 2.2 TI2V 5B, texte vers vidéo
  Vidéo, avec image         : Wan 2.2 TI2V 5B, la première image sert de point de départ

Lancee par setup-diffusion/start.sh (LaunchAgent fr.local.diffusion) en mode diffusion : la bascule
avec le serveur LLM se fait avec mode.sh ou le bouton "Repasser en mode LLM" de cette page.
Mot de passe : celui du serveur LLM (fichier PASSWORD_FILE), nom d'utilisateur libre.
Lancement a la main, LLM decharge :
  PASSWORD_FILE=/Users/amaury/DEV/SETUP-LLM/password setup-diffusion/venv/bin/python setup-diffusion/app.py
"""

import os

# Doit être défini avant l'import de torch : bascule sur le CPU les opérations absentes de MPS.
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import gc
import hmac
import json
import random
import re
import tempfile
import time
import types
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path

import gradio as gr
import torch
from PIL import Image, ImageOps
from diffusers import AutoencoderKLFlux2, AutoencoderKLWan, Flux2KleinPipeline, WanImageToVideoPipeline, WanPipeline
from diffusers.utils import export_to_video
from transformers import AutoModel, AutoTokenizer, Qwen3ForCausalLM

DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"
DTYPE = torch.bfloat16  # ne pas passer en float16 : images noires connues avec FLUX
OUT_DIR = Path(os.environ.get("OUT_DIR", Path(__file__).resolve().parent / "outputs")).resolve()
OUT_DIR.mkdir(parents=True, exist_ok=True)
GRADIO_CACHE = os.environ.get("GRADIO_TEMP_DIR") or str(Path(tempfile.gettempdir()) / "gradio")

# Nombre de pipelines gardés en mémoire en même temps (image, vidéo, image vers vidéo). Le serveur
# LLM est déchargé en mode diffusion (mode.sh) : les 3 tiennent (texte et image vers vidéo partagent
# les poids de Wan).
MAX_LOADED = max(1, int(os.environ.get("MAX_LOADED", "3")))
LLM_PORT = int(os.environ.get("LLM_PORT", "8080"))
MAX_REFS = 4  # limite volontaire du nombre d'images de référence

# Modeles dans le dossier models/ du serveur LLM (install.sh : black-forest-labs/FLUX.2-klein-4B et
# Wan-AI/Wan2.2-TI2V-5B-Diffusers telecharges avec hf download --local-dir).
MODELS_DIR = Path(os.environ.get("MODELS_DIR", Path(__file__).resolve().parent.parent / "models"))
VIDEO_MODEL = str(MODELS_DIR / "wan2.2-ti2v-5b")
# Choix « Modèle image » de la page. Une variante dont le dossier manque n'est pas proposée.
#   kind "klein" : FLUX.2 klein ; "encoder" remplace seulement l'encodeur de texte (Qwen3, safetensors),
#                  transformer, VAE et tokenizer restent ceux de FLUX.2 klein.
#   kind "moss"  : MOSS-Image (pipeline de pipeline_moss_image.py, dans le dossier du modèle), texte vers
#                  image seulement. Réglages de validation du modèle : 30 étapes, guidance 3.
# "steps" : valeur mise dans le curseur « Étapes image » quand on choisit la variante.
IMAGE_VARIANTS = {
    "FLUX.2 klein 4B": dict(kind="klein", path=MODELS_DIR / "flux.2-klein-4b", steps=4),
    "FLUX.2 klein 4B, encodeur uncensored": dict(
        kind="klein", path=MODELS_DIR / "flux.2-klein-4b", steps=4,
        encoder=MODELS_DIR / "klein-encoder" / "flux2-klein-4b-uncensored-text-encoder"),
    "FLUX.2 klein 9B": dict(kind="klein", path=MODELS_DIR / "flux.2-klein-9b", steps=4),
    "FLUX.2 klein 9B, encodeur uncensored": dict(
        kind="klein", path=MODELS_DIR / "flux.2-klein-9b", steps=4,
        encoder=MODELS_DIR / "klein-encoder-9b"),
    "MOSS-Image": dict(kind="moss", path=MODELS_DIR / "MOSS-Image", steps=30, guidance=3.0),
}


# Disponibilite relue a chaque ouverture de la page (demo.load) et a chaque generation : un modele
# ajoute ou retire dans models/ apparait ou disparait sans redemarrer la page. Seuls FLUX.2 klein 4B et
# Wan 2.2 sont installes par install.sh ; les autres sont optionnels (voir setup-diffusion.md).
def _complete(path, parts):
    """Dossier diffusers complet : model_index.json et un config (ou fichier) par composant."""
    return (path / "model_index.json").is_file() and all(
        (path / part).is_file() or (path / part / "config.json").is_file()
        or (path / part / "scheduler_config.json").is_file() or (path / part / "tokenizer_config.json").is_file()
        for part in parts)


def _variant_ok(variant):
    if variant["kind"] == "moss":
        return _complete(variant["path"], ["transformer", "text_encoder", "tokenizer", "vae", "scheduler",
                                           "pipeline_moss_image.py"])
    parts = ["transformer", "vae", "scheduler", "tokenizer"]
    if variant.get("encoder") is None:
        return _complete(variant["path"], parts + ["text_encoder"])
    return _complete(variant["path"], parts) and (variant["encoder"] / "config.json").is_file()


def _image_variants():
    return [name for name, variant in IMAGE_VARIANTS.items() if _variant_ok(variant)]


def _video_ok():
    return _complete(Path(VIDEO_MODEL), ["transformer", "vae", "text_encoder", "tokenizer", "scheduler"])


def _modes():
    return (["Image"] if _image_variants() else []) + (["Vidéo"] if _video_ok() else [])


DEFAULT_IMAGE_VARIANT = next(iter(IMAGE_VARIANTS))
# LoRA pour FLUX.2 klein (fichiers .safetensors deposes dans models/loras/, liste relue a chaque
# ouverture de la page). La liste ne montre que les LoRA du modele choisi : meme nombre de blocs
# doubles et simples (klein 4B : 5 et 20, klein 9B : 8 et 24), lu dans l'en-tete du fichier.
LORA_DIR = MODELS_DIR / "loras"
NO_LORA = "Aucune"
_lora_shapes = {}


def _lora_shape(path):
    """(blocs doubles, blocs simples) touches par la LoRA, d'apres les noms de ses tenseurs."""
    key = (path.name, path.stat().st_mtime)
    if key not in _lora_shapes:
        with open(path, "rb") as f:
            size = int.from_bytes(f.read(8), "little")
            names = json.loads(f.read(size))
        double, single = set(), set()
        for name in names:
            m = re.search(r"single_(?:transformer_)?blocks[._](\d+)", name)
            if m:
                single.add(int(m.group(1)))
                continue
            m = re.search(r"(?:double_blocks|transformer_blocks)[._](\d+)", name)
            if m:
                double.add(int(m.group(1)))
        _lora_shapes[key] = (max(double, default=-1) + 1, max(single, default=-1) + 1)
    return _lora_shapes[key]


def _model_shape(variant):
    config = json.loads((variant["path"] / "transformer" / "config.json").read_text())
    return config["num_layers"], config["num_single_layers"]


def _loras(variant_name):
    variant = IMAGE_VARIANTS.get(variant_name)
    if not variant or variant["kind"] != "klein" or not LORA_DIR.is_dir():
        return [NO_LORA]
    shape = _model_shape(variant)
    found = []
    for path in sorted(LORA_DIR.glob("*.safetensors")):
        try:
            if _lora_shape(path) == shape:
                found.append(path.name)
        except (OSError, ValueError):
            pass  # fichier illisible : pas propose
    return [NO_LORA] + found


def _apply_lora(pipe, variant, lora, scale):
    """Active la LoRA choisie sur le transformer de klein (partage entre variantes), ou aucune."""
    loaded = set(pipe.get_list_adapters().get("transformer", []))
    if lora in (None, NO_LORA):
        if loaded:
            pipe.disable_lora()
        return
    name = "lora_" + "".join(c if c.isalnum() else "_" for c in Path(lora).stem)
    if name not in loaded:
        path = (LORA_DIR / lora).resolve()
        if path.parent != LORA_DIR.resolve() or not path.is_file():
            raise gr.Error(f"LoRA introuvable : {lora}")
        if _lora_shape(path) != _model_shape(variant):
            raise gr.Error(f"LoRA {lora} faite pour un autre modèle que celui choisi.")
        try:
            pipe.load_lora_weights(str(path), adapter_name=name)
        except Exception as exc:
            if name in pipe.get_list_adapters().get("transformer", []):
                pipe.delete_adapters(name)
            raise gr.Error(f"LoRA {lora} incompatible avec ce modèle ({type(exc).__name__}: "
                           f"{str(exc)[:200]})")
    pipe.enable_lora()
    pipe.set_adapters([name], adapter_weights=[float(scale)])
VIDEO_FPS = 24
# Prompt négatif court : sur le M5 Max (MPS), la liste longue habituelle (anglais ou chinois officiel)
# donnait une vidéo saturée et bruitée dès la première image, en bf16 comme en float32.
VIDEO_NEGATIVE = "low quality, blurry, watermark, text, deformed"

# (hauteur, largeur), multiples de 16 pour FLUX.2 et de 32 pour Wan 2.2 5B
IMAGE_FORMATS = {
    "Carré 1024x1024": (1024, 1024),
    "Paysage 1344x768": (768, 1344),
    "Portrait 768x1344": (1344, 768),
}
VIDEO_FORMATS = {
    "Paysage 1280x704": (704, 1280),
    "Portrait 704x1280": (1280, 704),
}

_cache = OrderedDict()


def _free_memory():
    gc.collect()
    if DEVICE == "mps":
        torch.mps.empty_cache()


MOSS_MPS_PATCH = [
    ("freq = 10000 ** (-torch.arange(half, device=times.device, dtype=torch.float64) / half)",
     "freq = 10000 ** (-torch.arange(half, dtype=torch.float64) / half)"),
    ("phase = times.double()[:, None] * freq", "phase = times.cpu().double()[:, None] * freq"),
    ("embedding = torch.cat((phase.cos(), phase.sin()), -1).float()",
     "embedding = torch.cat((phase.cos(), phase.sin()), -1).float().to(times.device)"),
]


def _build_moss(path):
    # Classes du fichier livre avec le modele (lu avant integration : code de modele seul, sans acces
    # reseau ni fichier), chargees composant par composant : le tokenizer est dans son propre dossier.
    # MPS refuse le float64 : l'embedding sinusoidal du temps (float64, comme a l'entrainement) est
    # calcule sur le CPU puis envoye sur le GPU, meme resultat. Le fichier du modele n'est pas modifie.
    source = (path / "pipeline_moss_image.py").read_text(encoding="utf-8")
    for old, new in MOSS_MPS_PATCH:
        if source.count(old) != 1:
            raise gr.Error("pipeline_moss_image.py a changé : adapter MOSS_MPS_PATCH dans app.py.")
        source = source.replace(old, new)
    moss = types.ModuleType("pipeline_moss_image")
    moss.__file__ = str(path / "pipeline_moss_image.py")
    exec(compile(source, moss.__file__, "exec"), moss.__dict__)
    return moss.MOSSImagePipeline(
        transformer=moss.MOSSImageTransformer.from_pretrained(path / "transformer", torch_dtype=DTYPE).eval(),
        scheduler=moss.MOSSImageScheduler.from_pretrained(path / "scheduler"),
        text_encoder=AutoModel.from_pretrained(path / "text_encoder", dtype=DTYPE).eval(),
        tokenizer=AutoTokenizer.from_pretrained(path / "tokenizer"),
        # VAE en float32, valeur par defaut du pipeline MOSS
        vae=AutoencoderKLFlux2.from_pretrained(path / "vae", torch_dtype=torch.float32).eval(),
    )


def _build(name):
    if name.startswith("image:"):
        variant = IMAGE_VARIANTS[name.removeprefix("image:")]
        if variant["kind"] == "moss":
            return _build_moss(variant["path"])
        encoder_dir = variant.get("encoder")
        encoder = Qwen3ForCausalLM.from_pretrained(encoder_dir, dtype=DTYPE) if encoder_dir else None
        # Une autre variante du meme klein deja chargee : on reprend son transformer et son VAE (8 Go de
        # moins pour le 4B, 18 Go pour le 9B).
        src = next((p for k, p in _cache.items() if k.startswith("image:")
                    and IMAGE_VARIANTS[k.removeprefix("image:")]["path"] == variant["path"]), None)
        if src is not None:
            if encoder is None:
                encoder = Qwen3ForCausalLM.from_pretrained(variant["path"], subfolder="text_encoder", dtype=DTYPE)
            return Flux2KleinPipeline(
                tokenizer=src.tokenizer, text_encoder=encoder, vae=src.vae, transformer=src.transformer,
                scheduler=type(src.scheduler).from_config(src.scheduler.config), is_distilled=src.config.is_distilled,
            )
        if encoder is None:
            return Flux2KleinPipeline.from_pretrained(variant["path"], dtype=DTYPE)
        return Flux2KleinPipeline.from_pretrained(variant["path"], text_encoder=encoder, dtype=DTYPE)
    cls = WanPipeline if name == "t2v" else WanImageToVideoPipeline
    # Texte et image vers vidéo utilisent les mêmes poids : le second reprend ceux du premier. Pas de
    # from_pipe : sans dtype, il convertit tout en float32 (Wan 2,3 fois plus lent, 34 Go de plus), et
    # avec dtype il convertirait aussi le VAE, qui doit rester en float32. Scheduler à part (il a un état).
    other = "i2v" if name == "t2v" else "t2v"
    if other in _cache:
        src = _cache[other]
        return cls(
            tokenizer=src.tokenizer, text_encoder=src.text_encoder, vae=src.vae, transformer=src.transformer,
            transformer_2=src.transformer_2, scheduler=type(src.scheduler).from_config(src.scheduler.config),
            boundary_ratio=src.config.boundary_ratio, expand_timesteps=src.config.expand_timesteps,
        )
    # VAE de Wan en float32, comme dans la documentation diffusers
    vae = AutoencoderKLWan.from_pretrained(VIDEO_MODEL, subfolder="vae", dtype=torch.float32)
    return cls.from_pretrained(VIDEO_MODEL, vae=vae, dtype=DTYPE)


def get_pipe(name, progress):
    if name in _cache:
        _cache.move_to_end(name)
        return _cache[name]
    while len(_cache) >= MAX_LOADED:
        _cache.popitem(last=False)
        _free_memory()
    progress(0, desc="Chargement du modèle (long la première fois)")
    pipe = _build(name).to(DEVICE)
    _cache[name] = pipe
    return pipe


def _seed(value):
    try:
        seed = int(value)
    except (TypeError, ValueError):
        seed = -1
    if seed < 0:
        seed = random.randint(0, 2**31 - 1)
    return seed, torch.Generator("cpu").manual_seed(seed)


def _step_callback(progress, total, label):
    def callback(pipe, step, timestep, callback_kwargs):
        progress((step + 1) / total, desc=f"{label} : étape {step + 1}/{total}")
        return callback_kwargs

    return callback


def _load_images(files, last_path, use_last):
    paths = []
    if use_last and last_path:
        paths.append(last_path)
    for f in files or []:
        paths.append(f if isinstance(f, str) else f.get("path"))
    images = []
    for p in paths:
        try:
            img = Image.open(p)
            images.append(ImageOps.exif_transpose(img).convert("RGB"))
        except Exception as exc:
            raise gr.Error(f"Image illisible : {Path(p).name} ({exc})")
    return images


def generate(message, mode, image_variant, lora, lora_scale, use_last, img_format, vid_format, num_frames, img_steps,
             vid_steps, seed, last_path, history, progress=gr.Progress()):
    message = message or {}
    prompt = (message.get("text") or "").strip()
    if not prompt:
        raise gr.Error("Écris un prompt avant de lancer la génération.")
    if use_last and not last_path:
        raise gr.Error("Aucune image générée pour l'instant : décoche la case 'Repartir de la dernière image'.")

    refs = _load_images(message.get("files"), last_path, use_last)
    seed_value, generator = _seed(seed)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    notes = []
    start = time.time()

    if mode == "Image":
        steps = int(img_steps)
        available = _image_variants()
        if not available:
            raise gr.Error("Aucun modèle d'image dans models/ : lancer install.sh (étape diffusion).")
        if image_variant not in available:
            raise gr.Error(f"Modèle « {image_variant} » absent de models/ : choisis-en un autre "
                           "(recharge la page pour mettre la liste à jour).")
        variant = IMAGE_VARIANTS[image_variant]
        if refs and variant["kind"] == "moss":
            raise gr.Error(f"{image_variant} ne fait que du texte vers image : retire les images jointes "
                           "(ou décoche « Repartir de la dernière image »), ou choisis FLUX.2 klein.")
        if variant["kind"] == "moss" and lora not in (None, NO_LORA):
            notes.append("LoRA ignorée : elle ne s'applique qu'à FLUX.2 klein")
        pipe = get_pipe(f"image:{image_variant}", progress)
        if refs:
            if len(refs) > MAX_REFS:
                notes.append(f"seules les {MAX_REFS} premières images ont été utilisées")
                refs = refs[:MAX_REFS]
            task = f"modification avec {len(refs)} image(s)"
            height = width = None  # le pipeline reprend la taille de la première image (max 1 Mpx)
        else:
            task = "texte vers image"
            height, width = IMAGE_FORMATS[img_format]
        if variant["kind"] == "moss":
            # Pas de callback par etape dans ce pipeline : la progression passe par sa barre tqdm.
            pipe.progress_bar = lambda iterable: progress.tqdm(iterable, desc="Image")
            result = pipe(prompt=prompt, height=height, width=width, num_inference_steps=steps,
                          guidance_scale=variant["guidance"], generator=generator).images[0]
        else:
            _apply_lora(pipe, variant, lora, lora_scale)
            result = pipe(
                image=refs or None,
                prompt=prompt,
                height=height,
                width=width,
                num_inference_steps=steps,
                guidance_scale=1.0,  # valeur de référence pour klein distillé
                generator=generator,
                callback_on_step_end=_step_callback(progress, steps, "Image"),
            ).images[0]
        path = OUT_DIR / f"{stamp}_image_{seed_value}.png"
        result.save(path)
        last_path = str(path)
        image_out = gr.Image(value=str(path), visible=True)
        video_out = gr.Video(value=None, visible=False)
        params = {"model": image_variant, "steps": steps, "size": list(result.size)}
        if variant["kind"] == "klein" and lora not in (None, NO_LORA):
            params["lora"] = {"file": lora, "scale": float(lora_scale)}
    else:
        if not _video_ok():
            raise gr.Error("Modèle vidéo (Wan 2.2) absent de models/ : lancer install.sh (étape diffusion).")
        steps = int(vid_steps)
        frames = int(num_frames)
        height, width = VIDEO_FORMATS[vid_format]
        common = dict(
            prompt=prompt,
            negative_prompt=VIDEO_NEGATIVE,
            num_frames=frames,
            guidance_scale=5.0,
            num_inference_steps=steps,
            generator=generator,
            callback_on_step_end=_step_callback(progress, steps, "Vidéo"),
        )
        if refs:
            if len(refs) > 1:
                notes.append("la vidéo part uniquement de la première image")
            first = refs[0]
            if first.height > first.width:
                height, width = VIDEO_FORMATS["Portrait 704x1280"]
            else:
                height, width = VIDEO_FORMATS["Paysage 1280x704"]
            first = ImageOps.fit(first, (width, height), Image.LANCZOS)
            task = "image vers vidéo"
            pipe = get_pipe("i2v", progress)
            frames_out = pipe(image=first, height=height, width=width, **common).frames[0]
        else:
            task = "texte vers vidéo"
            pipe = get_pipe("t2v", progress)
            frames_out = pipe(height=height, width=width, **common).frames[0]
        path = OUT_DIR / f"{stamp}_video_{seed_value}.mp4"
        export_to_video(frames_out, str(path), fps=VIDEO_FPS)
        image_out = gr.Image(value=None, visible=False)
        video_out = gr.Video(value=str(path), visible=True)
        params = {"steps": steps, "frames": frames, "fps": VIDEO_FPS, "size": [width, height]}

    elapsed = time.time() - start
    # MPS garde les buffers de calcul en cache (plus de 50 Go apres une video) : sans les rendre, la
    # generation suivante approche la limite de memoire GPU et ralentit (image vers video : 377 s au
    # lieu de 159 s).
    _free_memory()
    meta = {"prompt": prompt, "mode": mode, "task": task, "seed": seed_value,
            "duration_s": round(elapsed, 1), "file": path.name, **params}
    path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    history = [str(path)] + (history or [])
    status = f"{task}, seed {seed_value}, {elapsed:.0f} s. Fichier : {path.name}"
    if notes:
        status += ". Note : " + ", ".join(notes) + "."
    # La nouvelle image est selectionnee : « Supprimer la sélection » vise ce qui est affiché.
    return (image_out, video_out, gr.Gallery(value=history, selected_index=0), history, last_path,
            path.name, status)


def _gallery_names(gallery):
    # La galerie (valeur venue du navigateur) donne des copies dans le cache de Gradio, sous le meme nom
    # de fichier. On s'appuie sur elle et non sur history_state, perdu quand la page redemarre alors que
    # le navigateur affiche encore les vignettes.
    names = []
    for item in gallery or []:
        item = item[0] if isinstance(item, (tuple, list)) else item
        names.append(Path(str(item)).name)
    return names


def _show(name, message=""):
    """Affiche le fichier choisi en grand dans Résultat (image ou vidéo), avec son nom."""
    if not name:
        return gr.Image(value=None, visible=True), gr.Video(value=None, visible=False), message
    path = str(OUT_DIR / name)
    is_video = name.endswith(".mp4")
    return (gr.Image(value=None if is_video else path, visible=not is_video),
            gr.Video(value=path if is_video else None, visible=is_video),
            f"{message}Sélection : {name}. Bouton « Supprimer la sélection » pour l'effacer.")


def select_item(gallery, evt: gr.SelectData):
    # Nom et non index : une generation terminee entre-temps decale l'historique.
    names = _gallery_names(gallery)
    if not 0 <= evt.index < len(names) or not (OUT_DIR / names[evt.index]).is_file():
        return None, gr.Image(), gr.Video(), gr.Markdown()
    return (names[evt.index], *_show(names[evt.index]))


def delete_files(gallery, selected, last_path):
    """Supprime de outputs/ le fichier choisi dans l'historique, et son .json."""
    names = _gallery_names(gallery)
    if not names:
        raise gr.Error("L'historique de la session est vide : rien à supprimer.")
    if not selected or selected not in names:
        raise gr.Error("Clique d'abord sur une image ou une vidéo de l'historique.")
    path = (OUT_DIR / selected).resolve()
    if path.parent != OUT_DIR:  # uniquement les fichiers generes par cette page
        raise gr.Error("Fichier hors du dossier des résultats.")
    path.unlink(missing_ok=True)
    path.with_suffix(".json").unlink(missing_ok=True)
    # Copies du fichier dans le cache de Gradio (un sous-dossier par empreinte, meme nom de fichier).
    for copy in Path(GRADIO_CACHE).glob(f"*/{selected}"):
        copy.unlink(missing_ok=True)
    index = names.index(selected)
    remaining = [n for n in names if n != selected and (OUT_DIR / n).is_file()]
    history = [str(OUT_DIR / n) for n in remaining]
    if last_path and Path(last_path).name == selected:
        last_path = None
    # La selection passe a l'image suivante du flux (la precedente si c'etait la derniere) : des clics
    # successifs sur « Supprimer » effacent les images l'une apres l'autre.
    new_index = min(index, len(remaining) - 1) if remaining else None
    following = remaining[new_index] if remaining else None
    image, video, status = _show(following, f"{selected} supprimé. ")
    return (image, video, gr.Gallery(value=history, selected_index=new_index), history, last_path,
            following, status)


def _refresh_models(mode, image_variant):
    """Listes de la page selon les modeles presents dans models/ (appele a chaque ouverture)."""
    modes, variants = _modes(), _image_variants()
    if image_variant not in variants:
        image_variant = variants[0] if variants else None
    mode = mode if mode in modes else (modes[0] if modes else None)
    steps = IMAGE_VARIANTS[image_variant]["steps"] if image_variant else 4
    return (gr.Radio(choices=modes, value=mode),
            gr.Dropdown(choices=variants, value=image_variant, visible=len(variants) > 1),
            steps, gr.Dropdown(choices=_loras(image_variant), value=NO_LORA))


def _password():
    path = os.environ.get("PASSWORD_FILE")
    if path:
        return Path(path).read_text().strip()
    return os.environ.get("APP_PASSWORD", "")


def switch_to_llm():
    """Demande la bascule vers le LLM à tools/mode-server.py, qui occupe le port du LLM."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{LLM_PORT}/mode", data=json.dumps({"mode": "llm"}).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + _password()})
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise gr.Error(f"Bascule refusée (HTTP {exc.code}) : lancer mode.sh llm sur le Mac.")
    except OSError as exc:
        raise gr.Error(f"Service de bascule injoignable ({exc}) : lancer mode.sh llm sur le Mac.")
    return "Bascule vers le LLM lancée : cette page va s'arrêter, puis vous serez redirigé vers le chat."


# Après la demande : attente que le LLM réponde sur son port (requête sans CORS, réponse opaque), puis
# redirection vers son interface web.
REDIRECT_JS = """() => {
  const url = location.protocol + "//" + location.hostname + ":%d/";
  const t0 = Date.now();
  const poll = async () => {
    try { await fetch(url + "health", { mode: "no-cors", cache: "no-store" }); location.href = url; return; }
    catch (e) {}
    if (Date.now() - t0 < 600000) setTimeout(poll, 2000);
  };
  setTimeout(poll, 4000);
}""" % LLM_PORT


# Gradio copie dans son cache (GRADIO_TEMP_DIR, setup-diffusion/cache via start.sh) chaque fichier affiché
# et chaque image jointe : copies de plus d'une heure effacées toutes les heures.
with gr.Blocks(title="Diffusion locale", delete_cache=(3600, 3600)) as demo:
    last_state = gr.State(None)
    history_state = gr.State([])

    gr.Markdown("### Génération locale d'images et de vidéos")
    with gr.Row():
        with gr.Column(scale=3):
            image_out = gr.Image(label="Résultat", type="filepath", interactive=False)
            video_out = gr.Video(label="Résultat", visible=False)
            status = gr.Markdown("Écris un prompt, joins des images si besoin, puis valide avec Entrée.")
        with gr.Column(scale=2):
            # Choix mis a jour a l'ouverture de la page (demo.load) selon les modeles presents.
            mode = gr.Radio(["Image", "Vidéo"], value="Image", label="Je veux")
            image_variant = gr.Dropdown(list(IMAGE_VARIANTS), value=DEFAULT_IMAGE_VARIANT, label="Modèle image")
            with gr.Row():
                # allow_custom_value : la liste change avec le modele choisi ; _apply_lora verifie le fichier.
                lora = gr.Dropdown(_loras(DEFAULT_IMAGE_VARIANT), value=NO_LORA, allow_custom_value=True,
                                   label="LoRA (FLUX.2 klein, dossier models/loras)",
                                   scale=3)
                lora_scale = gr.Slider(0, 1.5, value=1.0, step=0.05, label="Force de la LoRA", scale=2)
            use_last = gr.Checkbox(value=False, label="Repartir de la dernière image générée")
            with gr.Accordion("Réglages", open=False):
                img_format = gr.Dropdown(list(IMAGE_FORMATS), value="Carré 1024x1024",
                                         label="Format image (sans image jointe)")
                img_steps = gr.Slider(1, 50, value=IMAGE_VARIANTS[DEFAULT_IMAGE_VARIANT]["steps"], step=1,
                                      label="Étapes image (4 pour FLUX.2 klein, 30 pour MOSS-Image)")
                vid_format = gr.Dropdown(list(VIDEO_FORMATS), value="Paysage 1280x704",
                                         label="Format vidéo (sans image jointe)")
                num_frames = gr.Dropdown([17, 33, 49, 81, 121], value=33,
                                         label="Nombre d'images de la vidéo (24 par seconde)")
                vid_steps = gr.Slider(10, 50, value=30, step=1, label="Étapes vidéo")
                seed = gr.Number(value=-1, precision=0, label="Seed (-1 = aléatoire)")
            with gr.Accordion("Repasser en mode LLM", open=False):
                gr.Markdown("Décharge la diffusion (génération en cours perdue) et recharge le modèle de "
                            "langage, environ une minute. Le chat et les clients de code redeviennent disponibles.")
                llm_btn = gr.Button("Repasser en mode LLM", variant="stop")

    prompt_box = gr.MultimodalTextbox(
        placeholder="Décris l'image ou la vidéo, ou la modification à faire. Glisse des images ici.",
        file_types=["image"],
        file_count="multiple",
        show_label=False,
    )
    gallery = gr.Gallery(label="Historique de la session (clic : sélectionner)", columns=6, height=220,
                         object_fit="contain", interactive=False, allow_preview=False)
    selected_state = gr.State(None)
    delete_btn = gr.Button("Supprimer la sélection", size="sm")

    prompt_box.submit(
        generate,
        inputs=[prompt_box, mode, image_variant, lora, lora_scale, use_last, img_format, vid_format, num_frames, img_steps, vid_steps,
                seed, last_state, history_state],
        outputs=[image_out, video_out, gallery, history_state, last_state, selected_state, status],
    )
    image_variant.change(lambda v: (IMAGE_VARIANTS.get(v, {}).get("steps", 4),
                                    gr.Dropdown(choices=_loras(v), value=NO_LORA)),
                         inputs=image_variant, outputs=[img_steps, lora])
    demo.load(_refresh_models, inputs=[mode, image_variant], outputs=[mode, image_variant, img_steps, lora])
    gallery.select(select_item, inputs=gallery, outputs=[selected_state, image_out, video_out, status])
    delete_outputs = [image_out, video_out, gallery, history_state, last_state, selected_state, status]
    # trigger_mode="once" : un clic pendant une suppression en cours est ignore (pas de suppression
    # sur une selection perimee).
    delete_btn.click(delete_files, inputs=[gallery, selected_state, last_state],
                     outputs=delete_outputs, trigger_mode="once")
    llm_btn.click(switch_to_llm, outputs=status).success(None, js=REDIRECT_JS)


if __name__ == "__main__":
    password = _password()
    if not password:
        raise SystemExit("Mot de passe absent : définir PASSWORD_FILE (fichier password du serveur LLM).")
    demo.queue(max_size=8).launch(
        server_name=os.environ.get("APP_HOST", "0.0.0.0"),
        server_port=int(os.environ.get("APP_PORT", "7860")),
        # Mot de passe du serveur LLM ; nom d'utilisateur libre.
        auth=lambda user, pw: hmac.compare_digest(pw.encode(), password.encode()),
        auth_message="Mot de passe du serveur (le même que pour le chat). Nom d'utilisateur : au choix.",
        allowed_paths=[str(OUT_DIR)],
    )
