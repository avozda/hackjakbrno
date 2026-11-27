"""Download the open-source model weights used by app/vision into models/hf (HF cache layout).

    .venv/Scripts/python.exe training/fetch_models.py

Re-runnable: huggingface_hub skips files that are already cached. Only safetensors weights
and the configs/processors are fetched (no duplicate pytorch_model.bin).
"""

from __future__ import annotations

from huggingface_hub import snapshot_download

from app.vision.models import HF_CACHE, MODEL_IDS

ALLOW = ["*.json", "*.safetensors", "*.txt", "*.model", "*.spm"]


def main() -> None:
    HF_CACHE.mkdir(parents=True, exist_ok=True)
    for name, repo in MODEL_IDS.items():
        path = snapshot_download(repo, cache_dir=HF_CACHE, allow_patterns=ALLOW)
        print(f"{name:10s} {repo} -> {path}")


if __name__ == "__main__":
    main()
