#!/usr/bin/env bash
# Step 5: is the endpoint ready? (the one command after every switch)
#   FOOD_R1_URL=http://<gpu-box>:8080/v1 FOOD_R1_MODEL=food-r1-tray scripts/food_r1/05_check.sh
# 1) template: what the endpoint sees == what training saw (needs the model's chat_template.jinja, no weights)
# 2) live: one pair through the same code as the pipeline
# Network: this machine (API) must reach the endpoint's TCP port ($PORT, default 8080); nothing else is needed,
# the photos go only to that host.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
: "${FOOD_R1_URL:=http://127.0.0.1:$PORT/v1}"
: "${FOOD_R1_MODEL:=$SERVED_NAME}"
export FOOD_R1_URL FOOD_R1_MODEL VISION_ESTIMATOR=food_r1

say "template check"
"$PYTHON" -m training.check_food_r1_template --model-dir "$FOOD_R1_DIR"
say "endpoint check ($FOOD_R1_URL, $FOOD_R1_MODEL)"
"$PYTHON" -W ignore -m training.check_food_r1
