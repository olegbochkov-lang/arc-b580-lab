# Measured baseline: Ryzen AI 9 HX PRO 370 + Radeon 890M iGPU

Ollama 0.40.13, Vulkan backend (`OLLAMA_IGPU_ENABLE=1`), DDR5-5600 dual channel,
60 GB visible RAM. Measured 2026-10-31. Decode over 130 generated tokens.

| Model | Type | File | Decode | Prefill @2.5k |
|---|---|---|---|---|
| qwen3-coder:30b | MoE 30B / 3.3B active | 18 GB | **28.9 tok/s** | 499 tok/s |
| flint | MoE 39.8B / 2.5B active | 22 GB | **27.4-28.5 tok/s** | 348 tok/s |
| qwen3.5:35b | MoE 34.7B / 3B active | 22 GB | 21.5 tok/s | 508 tok/s |
| qwen3.6:35b-local | MoE 35.5B / 3B active | 22 GB | 18.0 tok/s | - |
| qwen2.5:7b | dense 7.6B | 4.7 GB | 12.4 tok/s | - |
| qwen3.5:9b | dense 9B | 6.6 GB | 11.6 tok/s | - |

Model load time: 20-34 s for the 18-22 GB models.

## Same class, context capped: `qwen3.5-64k` vs `qwen3.5:35b`

`qwen3.5-64k` = base `qwen3.5:35b` with `PARAMETER num_ctx 65536` in a 2-line Modelfile.
Runtime values from `/api/ps` after a `/v1` request:

| Profile | Runtime ctx | `size_vram` |
|---|---|---|
| qwen3.5:35b | 262144 | 27 260 721 560 B (27.26 GB) |
| qwen3.5-64k | 65536 | 23 125 179 759 B (23.13 GB) |

Capping the context saved 4.14 GB of VRAM with no change in decode: 19.3 tok/s against 19.9 tok/s.
Prefill did change, and not in the expected direction: the same 14.8k-token prompt ran at 176-209
tok/s on the 64k profile versus 463-508 tok/s on the 262k base (two runs each, one of them during a
standby disturbance). Treat the prefill drop as a measurement to re-check, not as a settled
property of derived models, but do warn that a cache-missing turn can cost ~1.5 min.

Harness round-trip with this profile (`hermes chat` one-shot, 14.8k-token system prompt):

| Case | Wall time |
|---|---|
| cold, weights in page cache | 79.6 s |
| cold, page cache evicted (298 s run: 70.9 s prefill, rest weight load) | 298.4 s |
| warm, prefix cache hit | 9.4 s / 8.1 s (server side 0.48 s / 1.14 s) |
| prefix cache miss, full re-prefill | 125.0 s |

## Head-to-head on one device: Ollama Vulkan vs a vendor-native engine (HIP)

Same model class — Qwen3.6-35B-A3B, `Q4_K_M` in Ollama vs `UD-Q4_K_XL` in the native engine —
same two prompts (26 tok; 1969-tok filler), both pinned to 32768 context, one engine resident at a
time. Host had no discrete card at the moment (eGPU absent, so the CUDA build refused to start),
which is exactly what makes this an iGPU-vs-iGPU comparison:

| Metric | Ollama 0.40.17 (Vulkan0) | Strata HIP 0.1.67 (gfx1150) |
|---|---|---|
| Decode, 26-tok prompt | 19.6 tok/s | 20.2 tok/s |
| Decode, 1969-tok prompt | 18.8 tok/s | 19.1 tok/s |
| Prefill @1969 tok | **517 tok/s** | 369 tok/s |
| Cold start | 27.7 s (`load_duration`) | ~128 s (116 s expert placement + 12.5 s warm-up) |
| Placement | 42/42 layers, Vulkan0 buffer 20.7 GiB | every routed expert in VRAM, 18.75 GiB |

Conclusions worth reusing:

- On the iGPU the two engines are within noise on decode; Ollama takes prefill by ~40 % and
  starts 4.5x sooner. Report the engine comparison as a draw on tokens/s, not a win.
- Expert residency does not buy decode speed on an iGPU — both are bandwidth-bound, so moving
  experts into VRAM shows up in prefill and start-up only.
- The hybrid-engine decode win reported earlier belongs to the discrete card (experts in pinned
  host RAM, 43.3 tok/s), i.e. to a configuration that no longer exists when the eGPU is off.
  Re-measure on the card before quoting it.
- `MTP block loaded` + `drafts accepted 0 of 0` = no speculative decoding happened; numbers are
  plain decode and stay comparable to Ollama's.

## Conclusions worth reusing

- Every large MoE beats every small dense model here. Dense 7-9B is the worst deal:
  it is slower than models 4x its size.
- Prefill is NOT the bottleneck at realistic context: 10k tokens ~ 20-30 s.
  Only short-prompt prefill looks slow, and that figure is an artifact.
- 60 GB RAM fits only ONE large model. An 18 GB and a 22 GB model evict each other,
  so switching costs a 20-34 s reload - advise a long `OLLAMA_KEEP_ALIVE`.
- The 50-TOPS NPU is unused by Ollama; ROCm gives no meaningful gain over Vulkan on
  890M. Do not send the user down that path.
- Models that would be a poor fit: dense 27-32B (~5 tok/s), 70B (~2-3 tok/s),
  and 122B MoE with 10B active (~11 tok/s, and it does not fit alongside KV cache).
