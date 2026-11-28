#!/usr/bin/env bash
# Shared settings of the Food-R1 scripts (sourced, not run). Every value can be overridden by the environment.
#   01_download.sh   02_prepare_data.sh   03_train_lora.sh   04_serve.sh   05_check.sh   06_eval.sh
# Written for a Linux GPU box (bash); this repo's Windows PC only needs 05/06 (against a remote endpoint)
# and cpu_gguf.ps1 for the CPU path. NOT run so far on any GPU machine: see docs/food-r1.md "Ověřeno / neověřeno".
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

: "${PYTHON:=python}"
: "${FOOD_R1_DIR:=$ROOT/models/Food-R1}"            # base model (hf download, 17.5 GB)
: "${FOOD_R1_REVISION:=c70e0d6585b1e81923432df46014d6ce32855e3f}"  # commit of zy12123/Food-R1 that the scripts were written against
: "${DATA_DIR:=$ROOT/data/food_r1/e2e}"             # JSONL from 02_prepare_data.sh
: "${OUT_DIR:=$ROOT/out/food_r1}"                   # LoRA runs + merged model
: "${MERGED_DIR:=$OUT_DIR/merged}"                  # model served by 04_serve.sh
: "${SERVED_NAME:=food-r1-tray}"                    # = FOOD_R1_MODEL of the API
: "${PORT:=8080}"
# visual tokens per photo: 32 px per token side, 1024 tokens = 1 Mpx cap. The SAME value for training and serving
# (ms-swift reads it as an env var; for vLLM see 04_serve.sh).
: "${IMAGE_MAX_TOKEN_NUM:=1024}"
export IMAGE_MAX_TOKEN_NUM

say() { printf '\n== %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "ERROR: '$1' not found (pip install -r requirements-food-r1.txt)" >&2; exit 1; }; }
