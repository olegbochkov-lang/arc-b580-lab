# Which inference engine is fastest for a 22 GB MoE on Radeon 890M (gfx1150)?

Measured 2026-12-11 on Ryzen AI 9 HX PRO 370 / Radeon 890M / 59.6 GB DDR5, Windows 11.
Model: `ornith-1.5:35b` (Q4_K_M, 22.8 GB, arch `qwen35moe`, 35.5B total / ~3B active, 256 experts, 8/token).
All engines ran one at a time (22 GB fits once). Prompts salted with a UUID so prefix cache never hits.

## Measured: 5.46k-token prompt, 128 tokens out (4 reps, engine-reported timings)

| engine | prefill t/s | decode t/s | TTFT |
|---|---|---|---|
| Ollama 0.40.x, num_ctx 65536 | **567** (559–581) | **26.9** (23.1–30.7) | 9.6 s |
| llama.cpp b13171 win-vulkan, `-ngl 99 -fa on -t 8 -c 8192` | 484 (478–492) | 22.3 (21.8–22.7) | 11.3 s |
| llama.cpp + DFlash drafter (`--spec-type draft-dflash --spec-draft-n-max 8`) | 404 | 17.1 (14.1–19.9) | 13.5 s |

## Measured: short prompt (~40 tok), 256 tokens out (client-timed)

| engine | decode t/s |
|---|---|
| Ollama | 24.1–24.2 |
| llama.cpp Vulkan | 24.4 |

→ At short context both engines are identical; Ollama wins once context grows (its attention path handles depth better than llama.cpp Vulkan here).

## llama-bench synthetic sweep (Vulkan b13171, pp512 / tg128, r=2)

| config | pp512 t/s | tg128 t/s |
|---|---|---|
| `-ngl 99 -fa on -t 4` | 524 | 26,4 |
| `-ngl 99 -fa on -t 8` | 564 | 29,0 |
| `-ngl 99 -fa on -t 12` | 563 | 29,1 |
| `-ngl 99 -fa off -t 4` | 510 | 26,8 |
| `-ngl 99 -fa on -t 4 -ncmoe 8` | 484 | 21,5 |
| `-ngl 99 -fa on -t 4 -ncmoe 16` | 420 | 18,6 |
| `-ngl 99 -fa on -t 4 -d 4096` | 446 | 23,6 |
| `-ngl 0 -fa on -t 12` | 328 | 13,2 |

→ Threads saturate at 8 (t12 identical, t4 −7 %). `-ncmoe` (experts on CPU) is a pure loss on this box:
CPU feeds the iGPU slower than unified memory does, −17 % at 8 layers and −28 % at 16. Fully CPU (`-ngl 0`)
is 2,2× slower. Best short-context config: `-ngl 99 -fa on -t 8`, ceiling ≈29 t/s at 512 tokens and
≈23,6 at 4k depth — Ollama matches or beats both.

## llama.cpp flag sweep (same 5.46k prompt, 2 reps each)

| flags | prefill t/s | decode t/s |
|---|---|---|
| `-c 8192 -fa on -t 8` | 484 / 491 | 23.0 / 22.8 |
| `-c 32768 -fa on -b 4096 -ub 1024 -t 8` | 518 / 493 | 22.6 / 20.7 |
| `-c 32768 -fa off -t 8` | 393 / 430 | 20.3 / 20.9 |

→ Flash attention is mandatory on Vulkan (+13…23 % prefill, +8…10 % decode). A larger `-b/-ub` buys a little
prefill at long context and costs a little decode. Best short-prompt config stays `-c 8192 -fa on -t 8`.

## DFlash speculative decoding on this box: real acceptance, net loss

`--spec-type draft-dflash` loads and works with the Qwen3.5 DFlash drafter
(`Anbeeld/Qwen3.5-35B-A3B-DFlash-GGUF`, Q4_K_M, 236 MB) even though the target is an Ornith fine-tune.
Server log: `draft acceptance = 0.395 / 0.467 / 0.430`, `mean len = 4.10–4.67` tokens per verify pass.
Decode still fell 22.3 → 17.1 t/s and prefill 484 → 404 t/s.

Why: on a bandwidth-bound MoE every verify pass reads expert weights for *n_draft* tokens but only
~4.4 are accepted, so bytes-per-accepted-token rises. Speculative decoding pays off on dense models
and on compute-rich GPUs, not on an iGPU feeding 22 GB of experts from DDR5.
Same result earlier with Magnitude's DFlash/MTP (23.2 → 22.2 t/s, avg_acc 0.39–0.50).

## num_batch sweep (Ollama, 4181-token prompt)

| num_batch | prefill t/s |
|---|---|
| 512 | 479 |
| 1024 | 556 |
| 2048 | 525 |
| default (unset) | 567–581 |

Default is already ≈1024 — no free prefill win from tuning. Changing num_batch forces a full model
reload (~40 s per switch), so never alternate batch sizes inside one timing loop.

## Roofline: why nothing will 2x decode

Active-weight traffic per token ≈ 22.8 GB × 3/35.5 ≈ 1.93 GB. At 26.9 t/s that is ~52 GB/s of
real DDR5 traffic against ~89.6 GB/s peak (5600 MT/s dual channel) and ~55–60 GB/s achievable on an
iGPU — about 90 % of the achievable ceiling. Decode is memory-bound; only fewer bytes per token
(lower quant) or a matched drafter can move it, and the drafter loses (above).

## What the ecosystem claims vs what applies here

| engine | claim | applies to gfx1150? |
|---|---|---|
| Loom / HRX (`hrx-system`) | gfx1151 Qwen3.5-35B-A3B: decode 100.2 t/s short / 84.6 @2k / 56.8 @32k, prefill 2561–3132 t/s, +60…129 % vs llama.cpp | Officially no (gfx1151 + gfx120x only). Lemonade users patch `gfx1150 → kStrixHaloTarget` and it runs; on a Radeon 880M they measured 25.3–29.1 t/s decode — i.e. the same ballpark as Ollama here, because it is the same DDR5 wall. Realistic upside on this box: prefill ~2x, decode parity. Needs a `.loom` package built for *this* GGUF (loom-port-llm), 1–3 h of agent work. |
| Magnitude | RTX 5090 452 t/s, tiering VRAM/RAM/NVMe | Measured here: 23.2 decode, 196 prefill @3.5k. Tiering never engages (22 GB fits in RAM). No gain. |
| Lemonade Server / LM Studio / Jan / KoboldCpp | "AMD support" | Wrappers over the same llama.cpp Vulkan binary → same 22–24 t/s. |
| FastFlowLM | NPU Ryzen AI, its own models | 35B model needs 64 GB RAM (we have 59.6) and is not Ornith. No. |
| vLLM / SGLang + DFlash | 3.7x on B200 | Linux + NVIDIA only. No Windows/AMD path. |
| KTransformers | CPU+GPU MoE split | Linux, Intel AMX + CUDA. Not this hardware. |
| ik_llama.cpp | CPU-optimised MoE | CPU-only speed class (~13 t/s here). |
| ExLlamaV2 / TensorRT-LLM / MLC-LLM / moex / Gufo | CUDA or gfx1151 | Not applicable. |

## Verdict

Keep **Ollama** as the primary engine: fastest measured at long context, already configured (65k ctx, tools, vision),
and 90 % of the memory roofline. **llama.cpp b13171 Vulkan** is a fine spare for short-prompt scripting
(build at `scratch/llcpp/vulkan-x64`, symlink `ornith.gguf` → the Ollama blob; no 22 GB re-download) — do not
bother with `-md` drafters on this hardware. **Loom** is the only engine with a real (prefill) upside, and only
if someone ports the GGUF with loom-skills.
