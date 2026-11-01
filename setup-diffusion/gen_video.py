"""
Génération de vidéo en ligne de commande avec Wan 2.2 TI2V 5B.

  setup-diffusion/venv/bin/python setup-diffusion/gen_video.py "une vague qui se brise au lever du soleil"
  setup-diffusion/venv/bin/python setup-diffusion/gen_video.py "la personne se retourne et sourit" photo.jpg

Variables optionnelles : FRAMES (33 par défaut), STEPS (30), SEED (42).
"""

import os

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import sys
import time
from pathlib import Path

import torch
from PIL import Image, ImageOps
from diffusers import AutoencoderKLWan, WanImageToVideoPipeline, WanPipeline
from diffusers.utils import export_to_video

if len(sys.argv) < 2:
    raise SystemExit(__doc__)

MODEL = Path(__file__).resolve().parent.parent / "models" / "wan2.2-ti2v-5b"
prompt = sys.argv[1]
image_path = sys.argv[2] if len(sys.argv) > 2 else None
frames = int(os.environ.get("FRAMES", "33"))  # doit valoir 4k+1
steps = int(os.environ.get("STEPS", "30"))
seed = int(os.environ.get("SEED", "42"))
# Prompt négatif court : la liste longue habituelle donne une vidéo saturée et bruitée sur MPS (voir app.py).
negative = "low quality, blurry, watermark, text, deformed"

vae = AutoencoderKLWan.from_pretrained(MODEL, subfolder="vae", dtype=torch.float32)
height, width = 704, 1280
kwargs = {}
if image_path:
    first = ImageOps.exif_transpose(Image.open(image_path)).convert("RGB")
    if first.height > first.width:
        height, width = 1280, 704
    kwargs["image"] = ImageOps.fit(first, (width, height), Image.LANCZOS)
    pipe = WanImageToVideoPipeline.from_pretrained(MODEL, vae=vae, dtype=torch.bfloat16)
else:
    pipe = WanPipeline.from_pretrained(MODEL, vae=vae, dtype=torch.bfloat16)
pipe.to("mps")

start = time.time()
video = pipe(
    prompt=prompt,
    negative_prompt=negative,
    height=height,
    width=width,
    num_frames=frames,
    guidance_scale=5.0,
    num_inference_steps=steps,
    generator=torch.Generator("cpu").manual_seed(seed),
    **kwargs,
).frames[0]

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)
out = OUT / f"cli_video_{time.strftime('%Y%m%d-%H%M%S')}.mp4"
export_to_video(video, str(out), fps=24)
print(f"{out} ({time.time() - start:.0f} s)")
