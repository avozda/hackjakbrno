#!/usr/bin/env bash
# Step 4: merge the LoRA into the base model and serve it with vLLM (OpenAI-compatible, port $PORT).
#   CKPT=out/food_r1/lora/v0-.../checkpoint-51 scripts/food_r1/04_serve.sh          # merge once, then serve
#   scripts/food_r1/04_serve.sh                                                      # serve an already merged $MERGED_DIR
# Without training (CKPT unset and no $MERGED_DIR) the base Food-R1 is served as it is: it answers in its own format
# (think + a sentence about calories), the adapter then returns None for every component -> only useful for 05_check.
#
# Needs: GPU >= 20 GB (bf16 weights 17.5 GB + KV cache for ~2.6k tokens per request), vllm 0.13.0 (requirements-food-r1.txt).
# Network: the machine running the API must reach TCP $PORT here. The default bind is 127.0.0.1; to serve another host
# use HOST=0.0.0.0 together with API_KEY=<secret> (the API side sets FOOD_R1_API_KEY) and a firewall rule limited to that
# one host, or an SSH tunnel (ssh -L 8080:127.0.0.1:8080 gpu-box). The photos are tray photos: no open port to the world.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need vllm
: "${HOST:=127.0.0.1}"
: "${CKPT:=}"
: "${MAX_MODEL_LEN:=8192}"

if [ -n "$CKPT" ]; then
  need swift
  say "merging $CKPT -> $MERGED_DIR"
  swift export --adapters "$CKPT" --merge_lora true --output_dir "$MERGED_DIR"
  # ms-swift versions differ in where the merged model lands
  [ -f "$MERGED_DIR/config.json" ] || { [ -f "${CKPT}-merged/config.json" ] && MERGED_DIR="${CKPT}-merged"; }
fi
if [ ! -f "$MERGED_DIR/config.json" ]; then
  [ -n "$CKPT" ] && { echo "ERROR: merged model not found (looked in $MERGED_DIR and ${CKPT}-merged)" >&2; exit 1; }
  echo "no merged model in $MERGED_DIR: serving the BASE model $FOOD_R1_DIR"
  MERGED_DIR="$FOOD_R1_DIR"
elif [ "$MERGED_DIR" != "$FOOD_R1_DIR" ]; then
  # tokenizer / template / processor files the merge may not write (copy only what is missing)
  for f in chat_template.jinja generation_config.json preprocessor_config.json video_preprocessor_config.json \
           tokenizer.json tokenizer_config.json vocab.json merges.txt added_tokens.json special_tokens_map.json; do
    [ -e "$MERGED_DIR/$f" ] || { [ -e "$FOOD_R1_DIR/$f" ] && cp "$FOOD_R1_DIR/$f" "$MERGED_DIR/$f"; }
  done
fi

# same pixel budget as in training: IMAGE_MAX_TOKEN_NUM visual tokens x 32 x 32 px. The processor's own default allows
# 16384 tokens per photo, so the cap is written into the served copy's preprocessor_config.json (longest_edge = max pixels).
if [ "$MERGED_DIR" != "$FOOD_R1_DIR" ]; then
  "$PYTHON" - "$MERGED_DIR/preprocessor_config.json" "$IMAGE_MAX_TOKEN_NUM" <<'PY'
import json, sys
p, tokens = sys.argv[1], int(sys.argv[2])
c = json.load(open(p))
c["size"]["longest_edge"] = tokens * 32 * 32
json.dump(c, open(p, "w"), indent=2)
print(f"preprocessor_config.json: longest_edge = {tokens * 32 * 32} px ({tokens} visual tokens)")
PY
else
  echo "WARNING: serving the base model dir: its preprocessor_config.json has no pixel cap (16384 tokens per photo); copy it to a separate dir first for the cap"
fi

say "vllm serve $MERGED_DIR as '$SERVED_NAME' on $HOST:$PORT"
exec vllm serve "$MERGED_DIR" --served-model-name "$SERVED_NAME" \
  --host "$HOST" --port "$PORT" --max-model-len "$MAX_MODEL_LEN" \
  --limit-mm-per-prompt '{"image": 2, "video": 0}' \
  ${API_KEY:+--api-key "$API_KEY"}
