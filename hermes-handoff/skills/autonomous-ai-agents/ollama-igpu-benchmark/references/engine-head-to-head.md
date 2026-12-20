# Head-to-head: Ollama vs a vendor-native engine on the same device

Use when the user asks "which engine runs my model faster?". Two numbers only mean something if the
run conditions match; this is the recipe that produces a comparable pair.

## 1. Launch the competing engine on the device that actually exists

The iGPU usually already has a matching build installed — list
`%LOCALAPPDATA%\Strata\components\engine\` and look for a second directory (`…-cuda12`, `…-hip`).
Let the vendor's own device probe name the arch instead of guessing:

```bash
cd "C:/Users/<user>/AppData/Local/Strata/components/engine/<ver>-windows-x86_64-hip" \
  && ./strata-device.exe
# -> HIP arch gfx1150 wave32 (compiled for gfx1150)  == runs on the 890M
```

Launch it with the matching config JSON **and that build's own control/python**: the older
control's `serve/` resolves `component:strata-engine` to the CUDA engine and dies with the CUDA
error again.

```bash
cd "$LOCALAPPDATA/Strata/components/control/<ver>" && \
  ./python/python.exe serve/server.py --engine strata \
    --config "C:/Users/<user>/Strata/strata-qwen36-hip.json" --port 8080 --host 127.0.0.1
```

Run it as a background job, drop the `--open` from the vendor's start script (it throws a browser
window into a benchmark), and poll `/v1/models` until 200 — an expert-heavy HIP start takes ~2 min,
so a 4-second probe loop times out and looks like a failure.

## 2. Make the two sides comparable

- **Unload one engine before the other loads.** `curl /api/generate -d '{"model":"…","keep_alive":0}'`
then confirm `/api/ps` is empty. 22 GB of weights plus experts in one memory pool evict each
other; a mid-run reload silently deflates whichever engine ran second.
- **Pin the same context.** Ollama `options.num_ctx` == the other engine's `--max-context`. A
train-max (262144) profile against 32k is two different benchmarks, not faster vs slower.
- **Same two prompts, same `max_tokens`**: a ~26-token prompt for decode, a >=2k-token filler
  (`printf 'фраза. %.0s' $(seq 1 130)`) for prefill. Confirm payload size with `wc -c`.
- **Same generation params** (`temperature`, `max_tokens`) and `stream: false`, so the whole
  request is one timed `curl`.

## 3. Where the numbers actually live

Ollama: `/api/generate` response fields `eval_count`, `eval_duration`, `prompt_eval_count`,
`prompt_eval_duration`, `load_duration` (durations are nanoseconds).

Vendor engine: read the engine log, not the HTTP body. The OpenAI-compatible JSON can omit usage
entirely — then `grep -o '"completion_tokens":[0-9]*'` prints the bare key and looks like a parse
bug:

```
strata serve: session 0: prompt 1969 tokens = 0 reused + 1969 read in 5339 ms (368.8 tok/s),
130 generated in 6791 ms (19.1 tok/s)
```

Same line also carries the cold start: `every routed expert in VRAM (18.75 GiB) in 115.9 s` plus a
`warmed up in 12.5 s` entry — quote it next to decode, because a decode win that costs 4x the cold
start (27.7 s vs ~128 s) is a trade-off the user must hear.

Check the drafter line before calling anything a win: `MTP block loaded` together with
`drafts accepted 0 of 0` means no speculative decoding happened, so the numbers are plain decode
and stay comparable to Ollama's.

## 4. Measured result on the 890M (and what it does NOT say)

Qwen3.6-35B-A3B at 32k, one engine resident at a time: decode tied (19.6-20.2 vs 18.8-19.1 tok/s),
Ollama took prefill by ~40 % (517 vs 369 tok/s) and started 4.5x sooner. The table lives in
`references/iGPU-baseline.md`.

So on an iGPU the honest answer is "same decode, Ollama is better on prefill and start-up". The
custom engine's decode advantage is a discrete-card property — it keeps routed experts in pinned
host RAM and computes on the card — so state the hardware it was measured on and offer to re-run
once the card is back, rather than quoting the number as a current fact.
