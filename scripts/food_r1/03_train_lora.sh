#!/usr/bin/env bash
# Step 3: LoRA fine-tuning of Food-R1 on the tray task (two photos -> JSON of % left per component).
#
# Needs: 1 GPU with >= 24 GB (borderline) / 40-48 GB (comfortable); ~30 GB disk for checkpoints; the packages of
# requirements-food-r1.txt. Time: ~270 samples x 3 epochs x ~2.4k visual tokens -- order of tens of minutes on one
# A100-class GPU (estimate, not measured).
# Flags are the ones documented for ms-swift's Qwen3-VL LoRA; this exact command has NOT been run (no GPU here).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need swift
: "${EPOCHS:=3}"
: "${LR:=1e-4}"
: "${GRAD_ACC:=16}"
: "${LORA_RANK:=8}"
: "${ATTN_IMPL:=flash_attn}"          # sdpa if flash-attn is not installed

[ -f "$DATA_DIR/train.jsonl" ] || { echo "ERROR: $DATA_DIR/train.jsonl missing (run 02_prepare_data.sh)" >&2; exit 1; }
[ -d "$FOOD_R1_DIR" ] || { echo "ERROR: $FOOD_R1_DIR missing (run 01_download.sh)" >&2; exit 1; }

# the tuner flag is --tuner_type in ms-swift 4.x and --train_type in 3.x
if swift sft --help 2>&1 | grep -q -- '--tuner_type'; then TUNER=--tuner_type; else TUNER=--train_type; fi

# one save + eval per epoch
n=$(wc -l < "$DATA_DIR/train.jsonl")
spe=$(( (n + GRAD_ACC - 1) / GRAD_ACC ))
val=()
[ -f "$DATA_DIR/val.jsonl" ] && val=(--val_dataset "$DATA_DIR/val.jsonl")

say "LoRA on $n samples, $spe optimizer steps per epoch, tuner flag $TUNER, IMAGE_MAX_TOKEN_NUM=$IMAGE_MAX_TOKEN_NUM"
swift sft \
  --model "$FOOD_R1_DIR" --model_type qwen3_vl \
  --dataset "$DATA_DIR/train.jsonl" "${val[@]}" \
  "$TUNER" lora --torch_dtype bfloat16 --lora_rank "$LORA_RANK" --lora_alpha $((LORA_RANK * 4)) --target_modules all-linear \
  --freeze_vit true --freeze_aligner true \
  --per_device_train_batch_size 1 --per_device_eval_batch_size 1 --gradient_accumulation_steps "$GRAD_ACC" \
  --gradient_checkpointing true --attn_impl "$ATTN_IMPL" --max_length 4096 \
  --learning_rate "$LR" --num_train_epochs "$EPOCHS" --warmup_ratio 0.05 \
  --eval_steps "$spe" --save_steps "$spe" --save_total_limit 3 --logging_steps 1 \
  --output_dir "$OUT_DIR/lora"

say "done: checkpoints in $OUT_DIR/lora/v*-*/checkpoint-*  (pick one by eval on val.jsonl, then 04_serve.sh CKPT=<dir>)"
