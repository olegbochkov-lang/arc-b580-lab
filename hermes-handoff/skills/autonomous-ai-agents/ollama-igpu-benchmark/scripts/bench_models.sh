#!/usr/bin/env bash
# Measure real decode/prefill speed of local Ollama models on an iGPU.
# Usage: bash bench_models.sh <model> [model ...]
# Appends one line per model to $TMPDIR/bench_results.txt
#   load = model load time (s)
#   pp   = prefill tok/s  (ONLY meaningful for prompts >=2k tokens; a short prompt
#          here is overhead-dominated and will understate prefill by ~4x)
#   gen  = decode tok/s   <-- the number that matters

OUT="${TMPDIR:-/tmp}/bench_results.txt"
PROMPT='Расскажи связным текстом примерно на 130 слов про осень в средней полосе России. Без списков и заголовков.'

for m in "$@"; do
  slug=$(echo "$m" | tr ':/.' '___')
  f="${TMPDIR:-/tmp}/bench_${slug}.json"

  curl -s http://127.0.0.1:11434/api/generate \
    -d "{\"model\":\"$m\",\"prompt\":\"$PROMPT\",\"stream\":false,\"keep_alive\":\"15m\",\"options\":{\"num_predict\":130,\"temperature\":0.7}}" \
    > "$f"

  g() { grep -o "\"$1\":[0-9]*" "$f" | head -1 | cut -d: -f2; }
  ec=$(g eval_count); ed=$(g eval_duration)
  pc=$(g prompt_eval_count); pd=$(g prompt_eval_duration)
  ld=$(g load_duration)

  if [ -z "$ec" ] || [ "$ec" = "0" ]; then
    line=$(printf '%-24s FAILED (server said: %s)' "$m" "$(head -c 200 "$f")")
  else
    line=$(awk -v m="$m" -v ec="$ec" -v ed="$ed" -v pc="$pc" -v pd="$pd" -v ld="$ld" \
      'BEGIN{printf "%-24s load %5.1fs | pp %6.1f tok/s (%d tok) | gen %5.2f tok/s (%d tok)", m, ld/1e9, pc/(pd/1e9), pc, ec/(ed/1e9), ec}')
  fi
  echo "$line" | tee -a "$OUT"
done
