#!/usr/bin/env bash
# Ф2: подбор ncmoe для Qwen3.6-35B-A3B (UD-Q4_K_XL) в llama.cpp SYCL
set -u
BLOB=/blobs/sha256-d372de8e934898a59e6ccfabc3368474711384d8f1fd4d22d87a3f0a45400cdc
IMG=ghcr.io/ggml-org/llama.cpp:full-intel
OUT=/var/home/oleg/arc-b580-lab/bench-f2-sweep.log
: > "$OUT"
for n in 16 20 22 24 26 30; do
  echo "=== ncmoe=$n $(date +%H:%M:%S) ===" | tee -a "$OUT"
  podman run --rm --entrypoint /bin/bash --security-opt label=disable \
    --device /dev/dri --group-add keep-groups \
    -v /var/home/oleg/.ollama/models/blobs:/blobs:ro "$IMG" \
    -lc "/app/llama-bench -m $BLOB -p 512 -n 128 -ngl 99 -ncmoe $n 2>&1" \
    2>&1 | grep -E 'qwen35moe|error|Error|failed' | tee -a "$OUT"
done
echo "=== готово $(date +%H:%M:%S) ===" | tee -a "$OUT"
