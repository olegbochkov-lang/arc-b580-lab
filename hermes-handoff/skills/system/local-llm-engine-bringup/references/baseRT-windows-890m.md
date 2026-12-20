# baseRT on Windows Radeon 890M (gfx1150, ROCm/HIP)

Engine: `basecompute/baseRT` — Rust runtime + proprietary engine (`baseRT.dll`), pip package `basert` (Python 3.9+).
AMD targets gfx1151/gfx1150; Windows engine asset ships from v0.6.0 (`basert-engine-windows-x64-rocm-0.6.0.tar.gz`).
OpenAI `/v1`, Anthropic `/v1/messages` and Ollama `/api/*` endpoints are served by the Superfluid worker.

## Install into a throwaway venv

```sh
py -3.12 -m venv venv && venv/Scripts/python -m pip install basert
```

**The pip engine has no `rocblas`.** First `bench`/`complete` fails on it. Fix: download the release asset for the
same version, untar, and copy its `rocblas/` folder into `site-packages/baseRT/_engine/rocblas`.
`rocblaslt error: Could not load "TensileLibrary_lazy_gfx1150.dat"` still prints on every run and is harmless.

## Commands and their traps

- **Always pass the quant tag**: `basert bench basecompute/Qwen3.6-35B-A3B:default-q4 -p 512 -n 128`.
  Without `:default-q4` the CLI picks a CUDA variant (`cuda-q4mix`) and starts a wrong download.
- `basert complete --prompt` mangles non-ASCII (console code page) — write the prompt to a UTF-8 file and use
  `--prompt-file`. Qwen3-4B puts its whole budget into reasoning, so `-n` needs to be generous.
- Benchmark output block: `prefill N tokens: X tok/s ± Y`, `decode M tokens: Z tok/s ± W`, `size … MiB`.
  `size` is peak footprint, not the file size.
- Qwen3 decoding runs on the GPU with FFN/dense projections split onto the XDNA2 NPU (`[npu_ffn] …` lines).
  Weights are copied into a GTT-backed device pool — the log reports `GPU memory free` around 26.5 GiB on a
  64 GB Strix Point box, so a 20 GiB MoE fits.

## Superfluid server

`basert serve <model-id-or-.base> --port 8453` — first run auto-installs `superfluid-workerd.exe` into
`%LOCALAPPDATA%\baseRT\superfluid\bin`.

**Server fails if the model path has non-ASCII characters** (e.g. `C:\Users\Олег\…`): it prints
`BaseFile: failed to open … No such file or directory` even though the file exists. The CLI itself works from that
path. Workaround: hardlink the `model.base` into an ASCII path on the same NTFS volume (0 extra bytes) and pass
that file — e.g. `C:\Models\baseRT\Qwen3.6-35B-A3B-default-q4.base` — while the original stays under
`%LOCALAPPDATA%\baseRT\models\basecompute` so the catalog still resolves it. Once such a hardlink exists,
a copied duplicate (e.g. `C:\brt_models\...`) is unnecessary.
With that fixed: `/v1/models` lists the model, `/v1/chat/completions` returns `timings.predicted_per_second`, and
the auto context is device-sized (`n_ctx 40960`, `max_batch_size 1`). No API key by default — open to all local
processes; use `--api-key` if needed.

## Measured on Radeon 890M, Windows, 64 GB (2026-12-17)

| Model | Engine | Prefill tok/s | Decode tok/s |
|---|---|---|---|
| Qwen3-4B q4 (~2.1 GB) | baseRT bench | 781 | 28.7 |
| Qwen3-4B | baseRT Superfluid `/v1` | n/a (16 tok/s on 20-tok prompt) | 29.2–29.6 |
| qwen3:4b Q4_K_M | Ollama 0.40.22 | 585 | 23.1 |
| Qwen3.6-35B-A3B default-q4 (~20.5 GB) | baseRT bench | 533 | 36.2 |
| ornith-1.5:35b Q4_K_M (~22.6 GB) | Ollama 0.40.22 | 331 | 26.9 |

baseRT wins on the same chip: ~+24 % decode on 4B, ~+34 % on the 35B MoE class, and +30–60 % prefill.
Caveat: the 35B row compares different quantisations/fine-tunes of the same class, not byte-identical weights;
the Ollama run also used a longer prompt (1283 vs 512 tokens), which depresses Ollama prefill somewhat.

## Converting a foreign GGUF (e.g. an Ollama blob) with `basert convert`

`basert convert <in>.gguf -o <out>.base --target base-q4` is strict about metadata: for arch `qwen35moe` it
requires `qwen35moe.feed_forward_length`, which Ollama's own GGUFs omit (they carry only
`expert_feed_forward_length`). Error: `Error: missing metadata key: qwen35moe.feed_forward_length`.
Workaround that gets past it: copy the GGUF with one extra KV injected into the header, leaving tensor data
untouched (shift data start by a multiple of `general.alignment`; script `C:\Users\Олег\basert\gguf_add_kv.py`).
After that `convert` reports `mapped: 708 tensors kept, 45 dropped` (the 45 are auxiliary/MTP tensors), writes the
`.base` (19 084 MB for a 21.7 GB Q4_K_M), and exits 0.

**But the converted model still does not run.** `basert bench <file>.base` dies with exit 127:
`hipModuleGetFunction failed: hipErrorLaunchFailure` → `no function named 'moe_simd_gemm_q4' in ROCm module` →
`FATAL: Failed to get MoE expert GEMM pipeline: moe_expert_gemm_q4`. Same with `BASERT_ROCM_DEVICE_WEIGHTS=0`.
A stock `basecompute/Qwen3.6-35B-A3B:default-q4` bench at the same moment runs fine, so the GPU is healthy —
baseRT 0.6.0 just can't bring up its MoE pipeline on a converted ornith GGUF. Delete the temp `.gguf` copy and the
`.base` afterwards; add `gguf` to the venv (`pip install gguf`) for header probing.

Repeat control run of Qwen3.6-35B-A3B after ~5 min of heavy disk I/O gave 494.5 / 31.3 tok/s vs 533 / 36.2
earlier — run-to-run spread of ~7–14 %, so quote benches as ranges, not single numbers.

Ollama benchmark helper used for comparison: `/api/generate` with `stream:false`, **`"think": false` at top
level**, `options: {num_predict, temperature 0, seed 42, ignore_eos true, num_ctx 32768}`, read
`prompt_eval_count/prompt_eval_duration` and `eval_count/eval_duration`.

## Which model to keep for baseRT on 890M

Keep **Qwen3.6-35B-A3B:default-q4** (`model.base`, 20.5 GB): it is the model that gets the full baseRT
win on 890M (533/36.2 tok/s vs Ollama 331/26.9), and no foreign GGUF converts into a working baseRT MoE
yet (`ornith` dies in `moe_expert_gemm_q4`). `Qwen3-4B:default-q4` is at most an optional cheap bonus
(29.2/781 vs Ollama 23.1/585). `.base` weights are engine-private: keep only the chosen model, drop
duplicate copies, and record it in the shared-store placement table (`C:\Models\README.md`) with the
engine + GPU speed it was measured at, not as a generic "other engine" model.
