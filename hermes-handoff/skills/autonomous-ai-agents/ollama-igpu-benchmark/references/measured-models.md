# Measured models — Ryzen AI 9 HX PRO 370 + Radeon 890M iGPU

Windows host, Vulkan backend (`OLLAMA_IGPU_ENABLE=1`), DDR5 dual channel, 47.6 GB GTT,
`OLLAMA_CONTEXT_LENGTH=65536`. Decode over 130 generated tokens; prefill only from
>= 2.3k-token prompts. Measured over the LAN from another machine — the numbers are
server-side (`eval_duration`), so client latency does not distort them.

| model | architecture | file | in VRAM | load | decode | prefill 2.3k | 8.3k | 33k |
|---|---|---|---|---|---|---|---|---|
| gpt-oss:20b (MXFP4) | MoE 20.9B, 4 of 32 experts (~3.6B active) | 13.8 GB | 13.33 GB | 5.5 s | 17.2-18.1 tok/s | 543 | 538-560 | 353 |
| qwen3.5:35b (Q4_K_M) | MoE 34.7B, 8 of 256 experts (~3B active) | 22.1 GB | 22.89 GB | 36-42 s | 20.4-22.1 tok/s | 363-375 | 333-355 | 215 |
| flint (NVFP4) | MoE 39.8B, 2.5B active | 22.9 GB | 22.89 GB | 21 s | 27.4-28.5 tok/s | 348 | — | — |
| qwen3-coder:30b | MoE 30B, 3.3B active | 18 GB | — | 20-34 s | 28.9 tok/s | 499 | — | — |
| qwen3.6:35b-local | MoE 35.5B, 3B active | 22 GB | — | — | 18.0 tok/s | — | — | — |
| qwen3.5:9b | dense 9B | 6.6 GB | — | — | 11.6 tok/s | — | — | — |
| qwen2.5:7b | dense 7.6B | 4.7 GB | — | — | 12.4 tok/s | — | — | — |
| qwen4:35b-a3b (q4_K_M) | MoE 56.4B, arch `qwen4exp`, + clip 903 MB (vision) | 36.1 GB | 42/42 layers: 20.2 GiB Vulkan + 13.1 GiB CPU_Mapped | 40-55 s | **13.6 tok/s @65k** | 334 @65k | — | 13.6 |
| gemma4:12b (Q4_K_M) | dense 11.9B + MTP drafter | 8.0 GB | drafter only 1.14 GB | 16.5 s | 18.1-19.5 tok/s (17.7 avg) | 118 (short) / 201 @3.5k | — | — |
| qwen4:35b-a3b (Q4_K_M) | MoE 56.4B, arch `qwen4exp`, vision (clip 903 MB) | 36.1 GB | 20.2 GiB Vulkan + 13.1 GiB host-mapped, 42/42 layers | 40-52 s | 13.6 tok/s @65k | 334 | — | — |

The gemma row is the odd one: the *weights* ran on the **CPU** — Ollama put only the 5-layer MTP
drafter on `Vulkan0 (AMD 890M)` and `nvidia-smi` showed the discrete card idle at 0 MiB. So
18-19 tok/s is a CPU figure inflated by speculative decoding (`draft acceptance 0.78, mean len
3.05`), i.e. a dense 12B on CPU + a tiny GPU drafter, not a GPU run. Compare it only against
other numbers with the same drafter state.

The qwen4 row is the mirror case of the gemma one: `/api/ps` reports `size == size_vram`
(20.77 GiB, i.e. "100% on GPU"), while `server.log` shows `Vulkan0 model buffer size = 20695.50 MiB`
plus `CPU_Mapped model buffer size = 13428.04 MiB`, `offloaded 42/42 layers`, `graph splits = 1`.
So ~13 GiB of weights sit in host memory that the GPU reads over PCIe — zero layers on CPU, but that
is why a 56B MoE lands at 13.6 tok/s where a 22 GB model gets 22. Its KV at 65 536 ctx was
64 MiB + 16 MiB (hybrid/linear attention), so context length was nearly free.

Raw rows for the 0.40.15 run (gpt-oss:20b, qwen3.5:35b) live in
`~/hermes-bridge/knowledge/ollama-gpu-2026-11-06.jsonl` on the Mac side of that setup.

## qwen4:35b-a3b — 36 GB weights, 80 MiB of KV (2026-12-07)

Named `35b`, actually **56.4B total / ~3B active**, arch `qwen4exp`, 1M ctx, `image-text-to-text`.
Needs Ollama **>= 0.40.21** (`0.40.17` answers `Error: model requires ollama version v0.40.21 or newer`).

Two traps this model teaches:

- **`/api/ps` under-reports residency.** It showed `size 20.77 GiB`, but `server.log` says
  `offloaded 42/42 layers to GPU` with `Vulkan0 model buffer size = 20695.50 MiB` **plus**
  `CPU_Mapped model buffer size = 13428.04 MiB`. The second buffer is host RAM mapped into the
  Vulkan device (read over PCIe), so the file is 36 GB while "VRAM" reads 20.7. Reconcile the two
  before claiming a model fits or sits fully on-card.
- **Hybrid/linear attention makes context nearly free.** `KV self size = 64.00 MiB`,
  `KV recurrent state size = 16.00 MiB` — 80 MiB at 65 536 ctx, i.e. no more than at 8k. Do not
  size ctx by `n_layers x n_kv_heads` for `qwen4exp`/`qwen35moe`; read the two `kv cache` lines.

An 8 GB dGPU (GTX 1080) cannot hold the 20.2 GiB buffer, and mixing CUDA with the Vulkan iGPU
splits the graph; there is no configuration where that card speeds this model up.

## Quality gates on the same box

| model | needle @ 8.3k | tokens spent | wall | tool call | wall |
|---|---|---|---|---|---|
| gpt-oss:20b | found the code word | 97-118 | 7.2-22 s | `get_weather{city}` | 2.6-3.9 s |
| qwen3.5:35b | found the code word | 366-426 | 41.9-46 s | `get_weather{city}` | 4.4-5.4 s |

### `think:false` — the practical differentiator

Same one-line question ("17*23"), `num_predict` 500, both models resident:

| model | think on | think off |
|---|---|---|
| gpt-oss:20b | 14.0 s, 61 tok, answer "391" | 5.3 s, **179 reasoning chars anyway**, answer "391" — flag ignored |
| qwen3.5:35b | 14.3 s, 300 tok, answer "391" | **0.3 s, 4 tok, answer "391"** — flag honoured |

So for a local agent loop that fires cheap tool calls constantly, qwen3.5:35b is the only one of
the two whose latency can be turned off; gpt-oss pays its thinking tax on every call. At
`num_predict:130` both end with `done_reason=length` and an empty `response` — reasoning budget,
not model failure (bump to >=700 for a one-line answer).

## Conclusions worth reusing

- **Every large MoE beats every small dense model here.** Dense 7-9B is the worst deal:
  slower than models 4x its size (11-12 vs 18-29 tok/s).
- **Prefill is not the bottleneck at realistic context**: 8.3k tokens ~ 15-23 s, 33k ~ 93 s.
  Only short-prompt prefill looks slow and that figure is an artifact.
- **Prefill degrades with length** on gpt-oss:20b: 543 → 538 → 353 tok/s from 2.3k to 33k.
- **Two large models fit — and the "third one kills the host" story was wrong.** 13.33 +
  22.89 GB coexist. The 39.8B third model appeared to take the host off the LAN, but the
  Event Log showed no `Kernel-Power 41`, only a Modern Standby (S0) entry by idle timeout
  five minutes in: the host slept mid-load, the load failed, and every port went dark. Check
  506/507/41 before writing a memory verdict, and disable standby on any box used as an
  inference server.
- **Cost per turn, worked:** 20k prompt + 2k output on gpt-oss = 48 s prefill + 118 s decode
  = 167 s and 0.019 ₽ of electricity, against deepseek-flash's 0.117 ₽ (94% cache) at a few
  seconds — ~6x cheaper, ~20x slower. Quote both sides of that trade, never just the money.
- **gpt-oss:20b always thinks** (its `think:false` is ignored by the `dhiltgen/...-llamacpp`
  build) and needs a generous answer budget; qwen3.5:35b returns a normal `response` but
  spends ~3x the thinking tokens on the same recall question.
- The 50-TOPS NPU is unused by Ollama; ROCm gives no meaningful gain over Vulkan on the
  890M. Do not send the user down that path.
- **The dense rule assumes no speculative decoding.** `gemma4:12b` (dense 11.9B, Q4_K_M) did
  18-19 tok/s where `100 / 12` predicts ~8 — a bundled MTP drafter roughly doubles dense decode
  even when the weights sit on the CPU. Check the manifest for an extra small blob and
  `server.log` for `draft acceptance` before applying the rule.
- **On hybrid/linear-attention MoE the context gate disappears.** qwen4exp held 65 536 tokens in
  ~80 MiB of KV, so 8k and 65k cost the same; the price of a bigger model shows up in decode, not
  context. Read the `llama_context: kv cache` lines before invoking the small-card context gate.
- Poor fits: dense 27-32B (~5 tok/s), 70B (~2-3 tok/s), 122B MoE with 10B active (~11 tok/s,
  and it does not fit alongside the KV cache).

## Linux / WSL on the same machine: the iGPU is NOT available

A Linux VM (WSL2, Hyper-V, VirtualBox) runs Ollama CPU-only: the 890M is not passed through
and WSLg exposes no usable Vulkan ICD (`lvp` = llvmpipe = software). Measured on flint
(39.8B, 2.5B active), same prompt: Windows+iGPU 26-28 tok/s decode / 389 tok/s prefill vs
WSL2 CPU 19-22 tok/s decode / 53 tok/s prefill. So decode is only ~20% behind (both are
RAM-bandwidth bound) while **prefill is ~7x worse** — report a VM as "decode usable, prefill
painful", not "unusable". A harness living in a VM is fine as long as it points at the
host's Ollama over the LAN IP.

## Rule of thumb for an unmeasured model (DDR5 dual-channel iGPU)

- MoE with 2-4B active: **~18-30 tok/s**, roughly independent of total size
- Dense: **~100 / size-in-B tok/s** (8B ~12, 4B ~20, 1.7B ~40)
- MoE 55-60B whose file exceeds one device buffer: **~14 tok/s** (a third of the buffer is host-mapped)
- Prefill at realistic context: **350-550 tok/s**
- So prefer MoE; dense 7-9B is the worst deal.
