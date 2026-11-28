#!/usr/bin/env bash
# Step 2: fine-tuning files (train / val / test / val_syn .jsonl) in the split the pipeline's own evaluation uses.
#
# PRIVACY: by default only FLIC (public, CC BY 4.0) goes in. data/fnusa_syntetika/ is derived from FNUSA hospital
# photos, which must not leave the hospital: WITH_SYNTHETIC=1 only on a machine where that is allowed
# (decision of the user, see docs/food-r1.md). Same for real FNUSA pairs (data/fnusa/): WITH_FNUSA=1.
#
# Needs data/flic/ (training/fetch_flic.py) in this checkout. Run it where the images are; if the JSONL is then
# copied to the GPU box, set DATA_PREFIX to the checkout path on THAT box and copy data/ to the same place.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
: "${DATA_PREFIX:=$ROOT}"
: "${WITH_SYNTHETIC:=0}"
: "${WITH_FNUSA:=0}"

args=(--e2e-split --out "$DATA_DIR" --path-prefix "$DATA_PREFIX")
[ "$WITH_SYNTHETIC" = 1 ] && args+=(--syntetika data/fnusa_syntetika)
[ "$WITH_FNUSA" = 1 ] || args+=(--fnusa /nonexistent)   # make_food_r1_jsonl reads data/fnusa by default
"$PYTHON" -W ignore -m training.make_food_r1_jsonl "${args[@]}"

say "validating"
"$PYTHON" -m training.check_food_r1_jsonl --dir "$DATA_DIR" --path-prefix "$DATA_PREFIX"
