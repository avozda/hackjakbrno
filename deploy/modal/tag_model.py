"""Tray-tag vision model on Modal: Qwen3-VL-2B-Instruct behind vLLM's OpenAI-compatible API.

The api (Railway) calls it through app/tray/tag_reader.py:ChatBackend with
    TAG_MODEL_URL=https://<workspace>--tag-model-serve.modal.run/v1
    TAG_MODEL=Qwen/Qwen3-VL-2B-Instruct
    TAG_MODEL_API_KEY=<same value as VLLM_API_KEY in the Modal secret "tag-model">

Only the model runs here; cropping, retries, the menu lookup and FHIR writes stay in the api,
so this app never sees IRIS.

    modal secret create tag-model VLLM_API_KEY=<random>   # once
    make modal-deploy                                     # or: modal deploy deploy/modal/tag_model.py
    MIN_CONTAINERS=1 make modal-deploy                    # keep one GPU warm (demo; ~$0.8/h on L4)

Scales to zero after SCALEDOWN_MINUTES idle; a cold start (container + model load) takes
roughly a minute, which the api's background job absorbs (TAG_MODEL_TIMEOUT).
"""

import os
import subprocess

import modal

MODEL = "Qwen/Qwen3-VL-2B-Instruct"
VLLM_VERSION = "0.33.0"
PORT = 8000
SCALEDOWN_MINUTES = 10

image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install(f"vllm=={VLLM_VERSION}")
    # The slim image has no nvcc: use vLLM's built-in sampler instead of FlashInfer's, which
    # would JIT-compile CUDA code at startup.
    .env({"VLLM_USE_V1": "1", "VLLM_USE_FLASHINFER_SAMPLER": "0"})
)

# Weights and vLLM compile caches survive between containers, so a cold start does not
# re-download the model.
hf_cache = modal.Volume.from_name("tag-model-hf-cache", create_if_missing=True)
vllm_cache = modal.Volume.from_name("tag-model-vllm-cache", create_if_missing=True)

app = modal.App("tag-model")


@app.function(
    image=image,
    # First available wins; all fit the 2B model. L4 is the cheapest (~$0.80/h).
    gpu=["L4", "A10", "L40S"],
    min_containers=int(os.environ.get("MIN_CONTAINERS", "0")),
    scaledown_window=SCALEDOWN_MINUTES * 60,
    timeout=24 * 60 * 60,
    volumes={"/root/.cache/huggingface": hf_cache, "/root/.cache/vllm": vllm_cache},
    secrets=[modal.Secret.from_name("tag-model")],  # VLLM_API_KEY: required bearer token
)
@modal.concurrent(max_inputs=32)
@modal.web_server(port=PORT, startup_timeout=15 * 60)
def serve():
    cmd = [
        "vllm", "serve", MODEL,
        "--served-model-name", MODEL,
        "--host", "0.0.0.0", "--port", str(PORT),
        "--api-key", os.environ["VLLM_API_KEY"],
        # One tray photo per request; short prompts and JSON answers.
        "--limit-mm-per-prompt", '{"image": 1, "video": 0}',
        "--max-model-len", "8192",
        "--max-num-seqs", "16",
        # Skip CUDA graph capture: noticeably faster cold starts, plenty fast for a 2B model.
        "--enforce-eager",
    ]
    subprocess.Popen(cmd)
