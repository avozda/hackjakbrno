#!/usr/bin/env bash
# Step 1: base model zy12123/Food-R1 (Apache 2.0, 17.5 GB, 4 safetensors shards) into $FOOD_R1_DIR.
# Needs ~18 GB of disk and outbound HTTPS to huggingface.co (+ cdn-lfs / xet hosts). Resumes if interrupted.
# On the Windows PC the same command is:  hf download zy12123/Food-R1 --local-dir models\Food-R1
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need hf

say "downloading zy12123/Food-R1 @ ${FOOD_R1_REVISION:0:8} -> $FOOD_R1_DIR"
hf download zy12123/Food-R1 --revision "$FOOD_R1_REVISION" --local-dir "$FOOD_R1_DIR"

say "checking"
# total_size from model.safetensors.index.json (17534247392 bytes at the pinned revision)
want=$("$PYTHON" -c "import json,sys; print(json.load(open(sys.argv[1]))['metadata']['total_size'])" "$FOOD_R1_DIR/model.safetensors.index.json")
have=$(cat "$FOOD_R1_DIR"/model-*.safetensors | wc -c)
echo "safetensors bytes: have $have, index says $want"
[ "$have" -ge "$want" ] || { echo "ERROR: weights incomplete, run this script again" >&2; exit 1; }
ls "$FOOD_R1_DIR"/{config.json,chat_template.jinja,preprocessor_config.json,tokenizer_config.json} >/dev/null
echo OK
