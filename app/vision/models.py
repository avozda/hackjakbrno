"""Lazy loaders for the local open-source models (CPU). Weights live in models/hf.

Nothing here downloads on import; the first call of a loader loads from the cache
(run training/fetch_models.py once to fill it). Photos never leave the machine.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
HF_CACHE = REPO_ROOT / "models" / "hf"
MODEL_IDS: dict[str, str] = {
    "dinov2": "facebook/dinov2-small",
    "siglip": "google/siglip-base-patch16-224",
    "gdino": "IDEA-Research/grounding-dino-tiny",
    "sam2": "facebook/sam2.1-hiera-tiny",
    "depth": "depth-anything/Depth-Anything-V2-Small-hf",
}


def _setup_torch() -> Any:
    import torch

    torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    torch.set_grad_enabled(False)
    return torch


def _kw() -> dict[str, Any]:
    # local_files_only once the cache is filled keeps inference fully offline
    offline = os.environ.get("VISION_OFFLINE", "1") == "1"
    return {"cache_dir": HF_CACHE, "local_files_only": offline}


@lru_cache(maxsize=1)
def dinov2() -> tuple[Any, Any]:
    _setup_torch()
    from transformers import AutoImageProcessor, AutoModel

    repo = MODEL_IDS["dinov2"]
    return AutoImageProcessor.from_pretrained(repo, **_kw()), AutoModel.from_pretrained(repo, **_kw()).eval()


@lru_cache(maxsize=1)
def siglip() -> tuple[Any, Any]:
    _setup_torch()
    from transformers import AutoModel, AutoProcessor

    repo = MODEL_IDS["siglip"]
    return AutoProcessor.from_pretrained(repo, **_kw()), AutoModel.from_pretrained(repo, **_kw()).eval()


@lru_cache(maxsize=1)
def grounding_dino() -> tuple[Any, Any]:
    _setup_torch()
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    repo = MODEL_IDS["gdino"]
    proc = AutoProcessor.from_pretrained(repo, **_kw())
    # default 800/1333 px costs ~9 s per photo on CPU; 480/800 ~3.5 s with the same containers found
    proc.image_processor.size = {"shortest_edge": 480, "longest_edge": 800}
    return proc, AutoModelForZeroShotObjectDetection.from_pretrained(repo, **_kw()).eval()


@lru_cache(maxsize=1)
def sam2() -> tuple[Any, Any]:
    _setup_torch()
    from transformers import Sam2Model, Sam2Processor
    from transformers.utils import logging as hf_logging

    hf_logging.set_verbosity_error()  # checkpoint is sam2_video; the image part matches
    repo = MODEL_IDS["sam2"]
    return Sam2Processor.from_pretrained(repo, **_kw()), Sam2Model.from_pretrained(repo, **_kw()).eval()


@lru_cache(maxsize=1)
def depth() -> tuple[Any, Any]:
    _setup_torch()
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    repo = MODEL_IDS["depth"]
    return AutoImageProcessor.from_pretrained(repo, **_kw()), AutoModelForDepthEstimation.from_pretrained(repo, **_kw()).eval()
