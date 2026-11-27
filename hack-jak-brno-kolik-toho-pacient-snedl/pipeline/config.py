from pathlib import Path
import torch

ROOT = Path(__file__).resolve().parent.parent
PHOTOS = ROOT / "fotky"
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

MENU_CSV = ROOT / "nutricni-hodnoty-receptury-doplnene.csv"
GT_PAIRING_CSV = ROOT / "fotky-parovani.csv"
GT_OVERVIEW_CSV = ROOT / "fotky-prehled.csv"
RECIPE_DESC_JSON = ROOT / "pipeline" / "recipes_desc.json"

GDINO_ID = "IDEA-Research/grounding-dino-base"
SAM2_ID = "facebook/sam2.1-hiera-base-plus"
SIGLIP_ID = "google/siglip2-so400m-patch14-384"
DINO_ID = "facebook/dinov2-base"
VLM_ID = "mlx-community/Qwen3-VL-8B-Instruct-4bit"

DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"
WORK_SIZE = 1024  # long side used for all processing

# label diet -> menu diet column (README: label "dieta 2" == menu diet 4)
DIET_REMAP = {2: 4}
# diet 9 trays carry two meals at once
EXTRA_MEALS = {(9, "Sn"): ["Př"], (9, "Ve"): ["V2"]}
