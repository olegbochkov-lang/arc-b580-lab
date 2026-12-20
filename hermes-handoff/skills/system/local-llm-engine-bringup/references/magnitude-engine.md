# Magnitude — running and measuring local models

Magnitude (`magnitudedev`) is a llama.cpp-based engine with an agent focus. AMD/Intel go through
**Vulkan 1.3 only** (no ROCm; use Vulkan, never promise HIP); NVIDIA needs CUDA Ampere+. Treat it as a
third engine beside Ollama / llama.cpp / Strata when comparing on the same weights.

## Lifecycle and endpoints (Windows)

- Installer binary: `%LOCALAPPDATA%\Programs\Magnitude CLI\magnitude.exe`; state under
  `~/.magnitude/{config.json,logs/{service.log,inference.log},state}`.
- `magnitude hardware` exits non-zero while the background service is down. Start it with
  `magnitude serve` (headless, runs in background), then `magnitude status` prints Runtime / Owner /
  Version / Address / Active model. Stop with `Get-Process magnitude* | Stop-Process -Force`
  (`taskkill //IM magnitude.exe` can miss the child that actually serves).
- The OpenAI-compatible API lives under **`/inference/v1`**, not `/v1`:
  `POST http://127.0.0.1:10100/inference/v1/chat/completions`, `GET /inference/v1/models`.
  Root `/` and `/v1/...` return the desktop-UI HTML, so a 200 with HTML means wrong path. A dummy key
  works locally: `Authorization: Bearer local`.
- Model ids are `local:<name>-<quant>:<hash>`, derived automatically from the Ollama store on the same
  machine. `models list` shows runnable models with fit/speed/status; `models list --all` adds the
  rest and says why they can't run. Known rejections: qwen3 architecture ("No kernels for the qwen3
  architecture. Uses a tokenizer Magnitude doesn't support") and embedding models ("no supported
  serving context"). **Check `models list --all` before promising a model runs here.**
- `models load <id>` returns in ~1 s — it is asynchronous ("Load requested … Check progress:"). Poll
  `models show <id>` until `Runtime Ready`. First load compiles Vulkan kernels: several minutes for a
  7–23 GB model (7 GB ≈ 2.5 min, 22.6 GB ≈ 4 min); do not kill the service because it looks hung.
- `models context <id> 32k` sets the context (`32k` suffix accepted). `models show <id>` prints the
  placement (all experts in memory vs "streams from SSD"), the memory breakdown, the engine's own
  `~N tok/s` estimate and predicted decode at 25K/32K.
- Catalog: `models families`, `models search "<q>" --fits --limit 25`, `models recommend`. A
  `--json` call returns `{"initializing": false, "models": []}` until the background assessment has
  finished; the completion marker is `Assessment: Complete - N of N models assessed` in `models list`.
  On an iGPU the assessment logs device-probe failures (`thread_registers` timeout, `register_file`)
  in `logs/inference.log` and still finishes — noise, not a blocker.

## Benchmark recipe

Use a streaming request with `stream_options.include_usage: true`, top-level `reasoning_effort:
"none"` (otherwise thinking tokens count as output), and a bounded `max_tokens`. Record the timestamp
of the first delta chunk and of the last one, plus `usage.completion_tokens`:
`decode = (completion_tokens - 1) / (last_chunk - first_chunk)`.

- TTFT on a ~45-token prompt (0.8–1.5 s here) is mostly per-request overhead — **never quote it as
  prefill tok/s**. Measure prefill with a 3.5–4K prompt like for the other engines.
- Decode numbers below come from short replies (~190–230 generated tokens), under the usual ≥300-token
  fairness bar: they are fine for an engine-vs-engine delta on the same prompt, but rerun with a
  long answer before quoting an absolute figure.

## Measured — Ryzen AI 9 HX 370 / Radeon 890M (gfx1150), Vulkan, 64 GB unified (48 GB usable as GPU)

One model loaded at a time, short Russian prompt, ~190–230 tokens out:

| Ollama model | arch | quant | size | ctx | TTFT | decode: Magnitude | decode: Ollama (same box) |
|---|---|---|---|---|---|---|---|
| ornith-1.5:35b | Qwen3.6-35B-A3B MoE | Q4_K_M | 22.6 GB | 32K | 0.8 s | 24.1 tok/s | 26.9 tok/s |
| ornith-1.5:9b | dense | Q4_K_M | 6.55 GB | 256K | 1.4 s | 11.3 tok/s | ~11 tok/s |
| gemma4:12b-it-qat | dense | Q4_0 | 7.15 GB | 256K | 1.5 s | 8.2 tok/s | — |

- **No speed win when the model fits the unified-memory budget.** Experts in memory 100%, on disk
  0 MB — the SSD-expert-streaming feature Magnitude is known for never engages, and decode lands
  slightly below Ollama. Recommend Magnitude only for models that genuinely do not fit.
- MoE still beats dense on the iGPU: the 35B-A3B is ~3× the dense 9B, matching the active-parameters
  rule. The engine's own per-model estimates were 20–25% conservative (predicted ~20 tok/s at 32K for
  the 35B, ~10 for the 9B, ~7 for the 12B).
