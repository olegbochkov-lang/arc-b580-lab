# Strata engine (Strata, `Niko1221/Strata`)

MIT engine for large MoE models on consumer hardware. It does **not** run a single GGUF file: a model
is a directory holding the GGUF shard(s), a 29 GB n-gram lookup table and a Strata *pack* (index, dense
weights, tokenizer). The table stays on the SSD and is read per token, so model storage belongs on NVMe.

## Install / drive it (Terminal)

```sh
curl -fsSL https://github.com/Niko1221/Strata/releases/latest/download/install.sh -o install.sh && sh install.sh
strata launch --family qwen --model q2_0 --plan     # print the plan, download nothing
strata launch --family qwen --model q2_0 --yes --no-tui
strata launch --status
strata connect                                        # wire Claude Code / Codex / Hermes to :8080
strata launch --stop
```

Engine components live in `~/.local/share/strata/components`; models wherever the user chose; the API is
OpenAI/Anthropic-compatible on `http://127.0.0.1:8080`.

## Hardware matrix (short form)

| Silicon | Path |
|---|---|
| RTX 20 / 30 / 40 / 50 | supported, ready-made engine |
| Maxwell `sm_52`, Pascal `sm_60/61`, Volta `sm_70` | **experimental**, CUDA-12 engine only (Tesla P40/P100, GTX 10) |
| AMD RX 6000 / 7000 / 9000, Strix Halo | HIP packages |
| AMD Strix Point `gfx1150`, Intel iGPU, plain CPU/Vulkan | **no engine** |
| Intel Arc, Apple Silicon | separate builds |

GTX 10 series runs through the CUDA-12 engine: BF16 projections fall back to fp32, dense weights use a
wide dequant kernel, experts use an sm_61 table. LocalAI's `cuda12-strata` backend image is the only
packaging that states GTX-10 support explicitly. Below ~12 GB VRAM expect most experts in system RAM or
read from disk; the DeepSeek-V4.1 package has no Pascal kernel at all.

## Qwen3.8-Flash-Next (125B MoE) — sizes that matter

| Pack | Download | RAM + VRAM |
|---|---:|---:|
| Gyro-S (smallest, lower quality) | 58.5 GB | 27.6 GB |
| ISTA Q2_0 (fastest of the originals) | 67 GB | 37.6 GB |
| ISTA IQ2_XS | 69 GB | 39.2 GB |
| ISTA IQ3_XXS | 77 GB | 47 GB |
| ISTA IQ3_S (best quality) | 85 GB | 54.8 GB |
| Coder IQ1_M (half the experts, code only) | 59 GB | ~32 GB RAM |
| Unsloth UD-Q4_K_XL | 111 GB | ~88 GB |

Shard 1 (the experts) is loaded into RAM, the second shard is the 29 GB lookup table on SSD. Fit rule:
**RAM ≥ experts + ~10 GB**. With 64 GB every size fits; with 48 GB only Q2_0 and IQ2_XS; below that the
engine maps experts from the files (much slower). First start also fetches a ~6 GB MTP draft layer.

Smaller model from the same maker: **Qwen3.6-35B-A3B** (`--family qwen36`, Unsloth + MTP) at 22.9 / 32.6 /
37.8 GB files wanting 32 / 44 / 52 GB RAM; measured 59.7 tok/s decode on an RTX 3060 12 GB with most
experts on the CPU, 117.8 tokens/s on a 32 GB Radeon AI PRO.

## Switches that matter on old silicon

| Var | Effect |
|---|---|
| `STRATA_DENSE_F32=1` | dense GEMMs as fp32 cuBLAS on sm_61 — the big prompt-throughput win (P40: 7K prompt 430→474 tok/s); verify bitwise parity with your cuBLAS first |
| `STRATA_Q8_SM60=1` | opt-in Q8_0 decode kernel on Pascal GP100 |
| `STRATA_BF16_TC=1` | Turing: BF16 projections on FP16 tensor cores (+20-34% prompt on a Quadro RTX 8000), changes rounding |
| `STRATA_DEQUANT_WIDE=0` / `STRATA_SM61_TABLE=0` / `STRATA_MMVQ_IL=0` | turn off the sm_61 default kernels for A/B |

The `--cuda`, `--gpus`, `START-HERE.bat` examples in older docs are source-checkout options, not
Terminal launch flags.

## Pascal on Linux: pick the engine package from the feed

`strata update` / `--check` chooses the variant from the detected driver. With no NVIDIA driver loaded
(`hardware.nvidia_driver: null`, `cuda_archs: []`) it offers **cuda13**, whose `archs` are
`sm_75, sm_86, sm_89, sm_120` — no Pascal kernel, the load fails. The signed feed names every package
with `archs`, `min_driver`, `size` and `sha256`, so pick from it instead of trusting the default:

```sh
curl -fsSL https://github.com/Niko1221/Strata/releases/latest/download/strata-feed.json -o feed.json
# take the linux-x86_64 cuda row whose archs contain sm_61 (e.g. 0.1.69 cuda12, ~746 MiB, min driver 575.51)
curl -fL -o pkg.tar.gz <url from that row> && sha256sum pkg.tar.gz   # compare with the feed's sha256
strata components install-file pkg.tar.gz     # offline, signature checked, test-starts before switching
strata components engines                     # expect "0.1.69 … cuda-cuda12  in use"
```

Read-only aids: `strata components backends` (OS/backend pairs this build supports),
`strata components engine` (which installed package would start), `strata update --check --json`
(`hardware`, `engine.offered`, and per-package `reasons`). Release assets tagged
`…-cuda12-noavx2-experimental` are the no-AVX2 build — skip them on a modern CPU. Old builds are not
harmless on Pascal: a 0.1.63 cuda12 engine died with `cudaMalloc … failed: no CUDA-capable device is
detected` on a GTX 1080 while 0.1.70 cuda12 ran, so stay on a recent 0.1.69/0.1.70 cuda12 package.

## Serving it: launch vs install, backend selection, long runs

`strata launch` re-detects the GPU and writes its own run config; on a machine with an NVIDIA dGPU
**and** an AMD iGPU it can target the iGPU and refuse: `This Strata is for NVIDIA cards. Your PC has an
AMD card: … this PC needs hip (requested)`. `launch` has no `--cuda` flag, so either drive it through
`strata install … --cuda 12`, or fix the config it wrote (`~/.local/share/strata/install/strata-<id>.json`):

```json
{ "backend": "cuda", "cuda": 12, "gpu": 0, "gpus_asked": true }
```

then start it yourself (the generated `run-<model>.sh` only `exec`s the same thing):

```sh
systemd-run --user --collect --unit=strata-<model> -p LimitRTTIME=infinity \
  --working-directory=~/.local/share/strata/terminal/<ver> \
  ~/.local/share/strata/terminal/<ver>/python/bin/python3.12 serve/server.py \
  --engine strata --config <run-config.json> --port 8080
```

`systemd-run` is not optional politeness: a `nohup … serve/server.py &` launched from an agent shell is
stuck to that shell — its lifeline turns the parent's exit into `KeyboardInterrupt` and the server
dies a few seconds after start, while `strata launch --stop` still reports "Nothing from `strata launch`
is running" because it never owned the process. The `LimitRTTIME=infinity` also silences the
`real-time CPU limit (RLIMIT_RTTIME)` warning the desktop session imposes, which can SIGKILL a long
run. Stop it with `systemctl --user stop <unit>`; once the config file exists there is no need for
`strata install` again.

Two argument traps: the size name is case-sensitive (`--model Q2_0`, never `q2_0`) and `--context`
takes an integer (`32768`). `--model-path` is a `launch` flag only — `install` uses `--gguf-dir`, and a
file that does not end in `.gguf` is skipped outright (`no model .gguf files there`), so point it at a
symlink when reusing Ollama's extensionless blobs.

**Know what the engine can load before promising a test run:** `strata install --inspect <file.gguf>`
prints the quantization breakdown and the verdict. `qwen35moe` → runs on the CUDA/HIP builds via
`--family qwen36`; `flint` → `Strata runs only that model`, i.e. Flint cannot be run through Strata at
all, only through llama.cpp/Ollama.

## Write the model config with the target driver already loaded

`strata install` / `setup.py` plans from the GPUs it can see at that moment. Run it with no NVIDIA driver
loaded and the run config is written for the iGPU (`"backend": "hip"`), while
`strata models list --output json` reports `component_status: missing_or_invalid`,
`issue_codes: ["COMPONENT_MISSING"]`, `missing: [{part: engine, file: "(no engine for this PC)"}]`.
Re-running the same `strata install … --yes` once the driver is up rewrites the config for CUDA and reuses
the files already on disk — no second download, and `--no-start` still writes the `run-<model>.sh`
launcher. Read that JSON before the first launch: it is the quickest way to see which backend
`~/.local/share/strata/install/strata-<model>.json` was written for.

## Disk: the pack is not "a few GB"

The Q2_0 set (125B MoE) after a full install: 66.4 GB model shards + 0.9 GB vision reader + 5.2 GB MTP
drafter + **38 GB pack** ≈ 107 GB, and the pack is written after the download, so peak usage is that sum.
Budget `download × ~1.6` and check `df` before pulling — the docs' "a few GB of disk" for the pack is
wrong by an order of magnitude. The pack lands in `<data-dir>/packs/<model>/` as `experts.bin`,
`dense.bin`, `embd.bin`, `index.txt`, `tokenizer`.

## Measured on Pascal (for expectation setting)

- Tesla P40 24 GB, IQ3_S with MTP, sm_61 kernels: decode 37-38 tok/s, 565-token prompt ~255 tok/s;
  with `STRATA_DENSE_F32=1` a 7K prompt at 474 tok/s.
- 2x Tesla P100, IQ3_S: 28-32 tok/s decode at 128K context, prompt 526-532 tok/s.
- 8 GB cards of similar vintage (RX 5500 XT, 8 GB) reach ~15 tok/s decode on IQ3_S.
- **GTX 1080 8 GB, Qwen3.6-35B-A3B UD-Q4_K_XL, ctx 12288, `--kv q4_0`, 8 CPU threads** (measured on
  Windows, engine 0.1.70 cuda12): decode **27-32 tok/s**, prompt 115-132 tok/s at 1-2.7K tokens. Layout:
  4.40 GiB of weights on the card, **5 of 256 experts per layer in VRAM**, 18.75 GiB in pinned host
  memory. 32K context does **not** fit at 8 GB — the engine stops with `not enough VRAM left for the
  hybrid experts' buffers and slots`, so plan 12K with `--kv q4_0`. MTP drafts were accepted 0 times:
  do not promise speculative-decoding gains on a Pascal card.
- **Inkling-2-Mini SQ-10** on the same 8 GB card: 1.87 GB trunk, 1220 experts in VRAM / 1852 in an
  8.6 GB pinned host arena, 131K KV offloaded to host, picture reader on the CPU. That is the size to
  reach for when 8 GB VRAM is the ceiling; it needs the separate `strata-inkling` build (an
  `…linux-x86_64-cuda-cuda12` asset exists), not the Qwen engine.

Pascal has no BF16 and no tensor cores, and a 1080 Ti/1080-class card holds a small expert cache, so
scale the P40 numbers down rather than quoting them.

### The same 8 GB GTX 1080, measured afterwards (Linux, engine 0.1.69 cuda12)

- **Qwen3.6-35B-A3B, ctx 16384, `--mtp off`**: decode **54 tok/s**, prefill 3.5K prompt 256 tok/s;
  layout `41-45 of 256 experts per layer in VRAM` (3.0-3.3 GiB) + 18.66 GiB pinned host, 12 CPU threads.
- **The same at ctx 65536 with `--kv int8`**: decode **56.5 tok/s**, prefill 255 tok/s. On an 8 GB card
  int8 KV is what makes 64K affordable (1.02 KiB/token/layer vs 4.00 fp32) and it costs nothing
  measurable — offer it instead of trading quality for context.
- `--resident-experts` / `--resident-budget-gib` do **not** pin experts on this path: RSS stayed at
  3-6 GB, `VmLck` 0, and the engine read **226 GB from disk** while serving a handful of requests, so
  speed tracks the expert-cache hit rate (14% hit → 3.1 tok/s, 61% hit → 7.4 tok/s). Do not promise RAM
  residency you cannot see in `ps`/`VmRSS`.
- **Qwen3.8-Flash-Next Q2_0 on the same card is a 3-7 tok/s engine**: 34 GB of experts against 8 GB of
  VRAM. Wins that are worth taking: `--mtp off`, ctx 16K, and a warm cache (7.4 tok/s at 61% hit).
  Ten times slower than the 35B model — say that before the user downloads 67 GB.

## Serving tunables: cache injection, context/VRAM tradeoff, concurrency

`serve/server.py` injects the host RAM conversation cache itself: it appends
`--conversation-cache-mib N` budgeted from free RAM (9.2-9.5 GiB on a 59 GB box) plus
`--conversation-cache-min-tokens 1024`, and those flags show up only in the engine's
`/proc/<pid>/cmdline`, never in the run config. The injection stands down when the config sets a cache
option itself, so pinning it means editing the config's `args` (`--conversation-cache-mib 4096`);
`STRATA_NO_AUTO_CONVERSATION_CACHE=1` in the unit's environment drops the flag altogether.

Measured, 8 GB GTX 1080, Qwen3.6-35B-A3B UD-Q4_K_XL, `--kv int8`, 12 CPU threads, engine 0.1.69 cuda12:

| `--max-context` | cache | experts in VRAM | VRAM free | notes |
|---|---|---|---|---|
| 65536 | auto 9.2 GiB | 41 of 256 (3.0 GiB) | 0.75 GiB | served 18-20K prompts at 229-258 tok/s prefill |
| 32768 | 4096 MiB | 48 of 256 (3.5 GiB) | 4.3 GiB | `loaded: true` in ~15-20 s, warmed in 4 s |

RSS is ~40 GB at either setting because it is 21.7 GB of GGUF plus 18.66 GiB of pinned experts — the cache
is not the driver. Do not report that RSS as bloat and do not try to reclaim it by shrinking the cache.
When an agent chat exceeds the new context, Hermes compacts earlier — that is the visible cost of the cut,
not a fault.

**One engine, one generation.** 3-4 agent chats with ~18-20K-token prompts against this single card gave
17-20 tok/s each at 74-77 °C / 152 W, versus 54 tok/s for one stream; prefill stayed 229-258 tok/s and each
chat re-read its whole prompt (only ~12K reusable inside a session, nothing across chats). A big Hermes
system prompt (skills index + memory) is most of that 18-20K, so expect ~30 s of prefill per fresh tab.

After any restart, prove it twice: `curl -s 127.0.0.1:8080/health` for `"loaded": true`, then one
`/v1/chat/completions` with `max_tokens: 8`. A cold-start smoke inside a 60 s `curl -m` will time out while
the engine warms — that timeout says nothing about health.

When the engine is killed by hand the wrapper still logs `the engine stopped unexpectedly (process exited;
status unavailable) … The usual cause is running out of RAM` — the advice is generic boilerplate. Confirm the
real cause from `journalctl --user -u <unit>` and the wall-clock kill time before chasing an OOM.

## Engine choice / packaging notes

LocalAI exposes Strata as an experimental backend (`local-ai backends install strata`) which bundles the
engine plus a portable Python; that is the easiest route when the user already runs LocalAI. The gallery
there pins the same ISTA/Unsloth packs by SHA-256 and builds the pack on first load.
