"""
Génération ou modification d'image en ligne de commande avec FLUX.2 klein 4B.

  setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "un chat roux sur un toit parisien"
  setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "remplace le ciel par un coucher de soleil" photo.jpg
  setup-diffusion/venv/bin/python setup-diffusion/gen_image.py "le personnage de la 1re image dans le style de la 2e" perso.png style.png
"""

import os

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import sys
import time
from pathlib import Path

import torch
from PIL import Image, ImageOps
from diffusers import Flux2KleinPipeline

if len(sys.argv) < 2:
    raise SystemExit(__doc__)

prompt = sys.argv[1]
refs = [ImageOps.exif_transpose(Image.open(p)).convert("RGB") for p in sys.argv[2:]]
seed = int(os.environ.get("SEED", "42"))

MODEL = Path(__file__).resolve().parent.parent / "models" / "flux.2-klein-4b"
pipe = Flux2KleinPipeline.from_pretrained(MODEL, dtype=torch.bfloat16)
pipe.to("mps")

start = time.time()
image = pipe(
    image=refs or None,
    prompt=prompt,
    height=None if refs else 1024,
    width=None if refs else 1024,
    num_inference_steps=4,
    guidance_scale=1.0,
    generator=torch.Generator("cpu").manual_seed(seed),
).images[0]

OUT = Path(__file__).resolve().parent / "outputs"
OUT.mkdir(exist_ok=True)
out = OUT / f"cli_image_{time.strftime('%Y%m%d-%H%M%S')}.png"
image.save(out)
print(f"{out} ({time.time() - start:.0f} s)")
