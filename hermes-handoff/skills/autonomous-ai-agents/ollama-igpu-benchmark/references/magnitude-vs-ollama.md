# Magnitude vs Ollama on a Radeon 890M iGPU — measured 2026-12-11

Host: Windows 11, Ryzen AI 9 HX PRO 370 (Radeon 890M, gfx1150), 59.6 GB RAM.
Magnitude CLI 0.3.26 (CLI-only install), Ollama 0.40.21.
Model: `ornith-1.5:35b` — `general.architecture = qwen35moe`, 35.5B / 3B active,
256 experts / 8 per token, Q4_K_M, 22.6 GB, 262144 ctx.
Method: identical prompt (37 tokens), 400 output tokens, temperature 0, reasoning off,
5 runs per engine, median reported. Ollama at `num_ctx 65536`; Magnitude serves 256K.

## Decode — parity, not a win

| Engine | Decode median | Range |
|---|---|---|
| Ollama 0.40.21, `num_ctx 65536` | 21.00 tok/s | 15.16–21.57 |
| Magnitude, drafter `none` | 23.24 tok/s | 22.99–23.57 |
| Magnitude, MTP heads (built-in) | 25.29 tok/s | 24.18–25.85 |
| Magnitude, DFlash drafter 421 MB | 22.17 tok/s | 20.77–23.49 |

Ollama's own spread (15–21.6) is as large as the gap, so "Magnitude is ~10 % faster" is the
honest ceiling and "equal" is defensible. Do not quote the 25.29 MTP number as a win: the
log showed that run was not speculating at all (below).

## Prefill — Magnitude loses badly (2.6–4.5x)

| Prompt | Magnitude | Ollama |
|---|---|---|
| 37 tokens (warm) | 64.9 tok/s | 289 tok/s |
| 3509 tokens, cold | 196.5 tok/s (17.9 s) | 514 tok/s (6.8 s) |

For agent work (long system prompts, tool output, file dumps) this is the metric that decides,
and it is the opposite direction from Magnitude's marketing.

## Drafters on a fine-tune: read `avg_acc`, not the label

`%USERPROFILE%\.magnitude\logs\inference.log`, line `draft summary (request N): mode=… rounds=…
committed=… verified=… accepted=… avg_acc=…`:

- **MTP heads** (built into the GGUF): `rounds=396 committed=399 verified=13 accepted=3
  avg_acc=0.14`, then `rounds=399 committed=399 verified=1 accepted=0`. Rounds == committed
  means one token per round — no speculation happened, so this "drafter" is invisible.
- **Magnitude DFlash for Qwen3.6 35B-A3B** (421 MB, the tool's own recommendation, verdict
  `Works · DFlash`): `verified=94 accepted=31 avg_acc=0.42`, `42/18 avg_acc=0.39`,
  `3/2 avg_acc=0.50`. Real drafting, ~40 % acceptance — and decode **dropped** 23.2 → 22.2.
  A drafter trained on the base model does not predict an ORPO/derivative fine-tune well
  enough to pay for its verification passes.

Switch with `magnitude models drafter <model-id> <auto|none|reference>`; measure all three
before recommending one.

## Operational facts worth knowing before installing

- **Install (CLI only, no admin):** `powershell -NoProfile -ExecutionPolicy Bypass -Command
  "irm https://magnitude.dev/install.ps1 | iex"` → 95.6 MB, lands in
  `%LOCALAPPDATA%\Programs\Magnitude CLI\magnitude.exe`. Serve with `magnitude serve`
  (foreground, `127.0.0.1:10100`). OpenAI API at `http://127.0.0.1:10100/inference/v1`, **no
  key needed on loopback**. Add `-Desktop` for the GUI app.
- **It reuses the Ollama GGUF in place** — `models list` scans the Ollama folder and shows the
  model as `local:<name>-<quant>:<hash>`, 0 bytes copied.
- **Architecture gate passes for `qwen35moe`:** `inference/engine/families/qwen35/src/lib.rs` has
  `"qwen35moe" => Architecture::Routed`, `FAMILY_IDS = ["qwen35", "qwen35moe"]`. Ornith-1.5 is a
  Qwen3.5/3.6-MoE derivative and Magnitude even labels it `Variant of Qwen3.6 35B-A3B`, which is
  why a Qwen3.6 drafter is offered at all.
- **First load ≈ 4 min** of kernel tuning: two `magnitude-inference` processes at ~100 % CPU
  (366 s and 390 s of CPU time) while it specializes kernels for gfx1150. Budget it once; the
  second load is fast. Poll with `Get-Process | ? Name -like '*magnitude*'`.
- **`magnitude models show` breaks while the model is loaded:**
  `The hardware names no memory domain device-memory:uuid:…, which an expert bank holds memory in`.
  Stop the model first, then `show`.
- **It cannot share RAM with Ollama.** With 63 GB total: Ollama holding the 22 GB model made
  Magnitude refuse to load (`needs 6.4 GB and 4.5 GB is available`) and its API answer
  `HTTP 409 Conflict`. `ollama stop <model>` before switching; measure one engine at a time.
- **Send `reasoning_effort: "none"`** (and Ollama `"think": false`) or the thinking tokens
  pollute the benchmark; the model's `/v1/models` entry lists `reasoning.default_enabled: true`.
- Its own speed estimate (`models show`: `~12 tok/s @50K`, `~6 tok/s @256K`) was pessimistic by
  ~4x against the measured 23–25 tok/s — never quote it as a measurement.

## Verdict on this class of hardware

When the model fits in system RAM (22 GB of 59.6 GB here), Magnitude's tiered
GPU/RAM/SSD streaming has nothing to stream, so only its kernels and drafter can help — and
they do not: decode is a wash and prefill is several times slower than Ollama. Its real use
case is a model that does **not** fit RAM, where the alternative is not running it at all.
