#!/usr/bin/env bash
# Step 6: score the endpoint on held-out FLIC days, same report as the pipeline's (training.eval_flic_e2e).
#   scripts/food_r1/06_eval.sh            -> val.jsonl (dev days: use this to choose a checkpoint / settings)
#   SPLIT=test scripts/food_r1/06_eval.sh -> test.jsonl (final numbers: run ONCE after the choice is made)
# EVERY=n evaluates every n-th tray (a GPU endpoint needs a few seconds per pair; a CPU one minutes).
# Compares head to head with the newest runs/flic_e2e_v*.csv of the pipeline (same trays, same truth).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
: "${FOOD_R1_URL:=http://127.0.0.1:$PORT/v1}"
: "${FOOD_R1_MODEL:=$SERVED_NAME}"
: "${SPLIT:=val}"
: "${EVERY:=1}"
export FOOD_R1_URL FOOD_R1_MODEL

"$PYTHON" -W ignore -m training.eval_food_r1 --jsonl "$DATA_DIR/$SPLIT.jsonl" --every "$EVERY" ${PATH_PREFIX:+--path-prefix "$PATH_PREFIX"}
