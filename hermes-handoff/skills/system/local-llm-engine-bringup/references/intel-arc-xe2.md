# Intel Arc (Xe2 / Battlemage) inference under Linux

Card used for the anchors below: Arc B580 12 GB (`8086:e20b`), Bazzite 45 / kernel 6.18, driver `xe`,
IGC 2.42, Level Zero 1.18, OpenCL 3.0 NEO reporting 160 compute units and 11.33 GiB.

## Read the real link, not the endpoint

The B580 sits behind its own PCIe bridge on the card:

```
c5:00.0  8086:e2ff  PCI bridge        <-- the host link lives here
  c6:01.0  8086:e2f0  PCI bridge
    c7:00.0  8086:e20b  VGA (Arc B580)  <-- reports 2.5 GT/s x1, an artifact
    c8:00.0  8086:e2f7  audio
```

`c7:00.0` and `c6:01.0` advertise `max_link_width 1` at 2.5 GT/s — that is the card's internal
bridge, and Windows reports the same `Gen1 x1`. The width that matters is the upstream bridge:

```sh
lspci -nn | grep -Ei 'vga|display|8086:e2f'
for d in c5:00.0; do echo "$d $(cat /sys/bus/pci/devices/0000:$d/current_link_speed) x $(cat /sys/bus/pci/devices/0000:$d/current_link_width)"; done
```

16 GT/s x4 = Gen4 x4 on this box. Never call an Arc card "eGPU x1" from the endpoint alone.

## Gate checks before any download

```sh
uname -r                                  # >= 6.12 for xe on Battlemage
lsmod | grep -E '^(xe|i915)'              # xe, not i915
for r in /sys/class/drm/renderD*; do echo "$r $(cat $r/device/vendor):$(cat $r/device/device)"; done
clinfo -l                                 # OpenCL 3.0 NEO sees the card => runtime present
sycl-ls                                   # Level Zero view: [level_zero:gpu:0] Intel(R) Arc(TM) B580
lspci -vv -s <vga> | grep -A1 'Region 2'  # [size=16G] prefetchable = ReBAR on
```

A Fedora/Bazzite host ships `intel-opencl`, `intel-igc`, `libva-intel-media-driver` but no oneAPI/SYCL;
`clinfo` is enough to prove the compute stack works, `sycl-ls` lives inside the container below.

## llama.cpp with SYCL, no host oneAPI install

Image tags in `ghcr.io/ggml-org/llama.cpp`: `full-intel`, `light-intel`, `server-intel`. There is **no
`full-sycl`** — `podman pull … :full-sycl` fails with `manifest unknown`. List tags with a pull token:
`curl -s "https://ghcr.io/token?scope=repository:ggml-org/llama.cpp:pull&service=ghcr.io"`, then
`/v2/ggml-org/llama.cpp/tags/list?n=200`.

The image entrypoint is a wrapper script that rejects `bash`, so override it and call the binary directly:

```sh
podman run --rm --entrypoint /bin/bash --device /dev/dri --group-add keep-groups \
  -v /path/models:/models:ro,z ghcr.io/ggml-org/llama.cpp:full-intel \
  -lc '/app/llama-bench -m /models/Qwen3-4B-Q4_K_M.gguf -p 512 -n 128'
```

- `--device /dev/dri --group-add keep-groups` is enough for rootless podman; render nodes are often
  world-writable, so no group juggling.
- `:ro,z` only for directories you own. For another service's data (`~/.ollama/models/blobs`) use plain
  `:ro` plus `--security-opt label=disable` — relabelling `~/.ollama` breaks the context the service expects.
- `--list-devices` inside the container prints `SYCL0: Intel(R) Arc(TM) B580 Graphics (12216 MiB,
  11567 MiB free)`; `-d CPU` is not a valid device name, and `-ngl 0` is how you get the CPU control run.

## Measured anchors (B580 12 GB, ctx 4096, short prompt)

| model | flags | pp | tg |
|---|---|---|---|
| Qwen3-4B Q4_K_M 2.3 GiB | default | 5015 | 102.9 |
| same, CPU control | `-ngl 0` | 1011 | 22.7 |
| Qwen3.6-35B-A3B UD-Q4_K_XL 20.2 GiB | `-ngl 99 -ncmoe 20` | 431 | 54.7 |
| same | `-ncmoe 22` | 398 | 51.6 |
| same | `-ncmoe 30` | 323 | 40.5 |
| gpt-oss-20b MXFP4 12.83 GiB | `-ncmoe 4` (best) | 675 | **63.7** |
| same | `-ncmoe 6` / `8` / `12` | — | 58.8 / 54.1 / 31.2 |
| same, Vulkan image | `-ncmoe 4` | 745 | 39.7 |

MXFP4 gpt-oss-20b does not fit a 12 GB card at all (weights alone ask 12167359744 B of 12216 MiB), so the
first MoE layers must stay on the CPU; more offload only hurts. Vulkan wins on prefill and loses badly on
decode — SYCL is the default for this card.

The GPU is ~4.5x the CPU on decode and ~5x on prefill for a 4B — that ratio, not the absolute number, is
the "is this card actually computing" test.

## Getting the GGUF down a bad link

huggingface.co flaps between 6 MB/s and 1 KB/s on some networks; `hf-mirror.com` holds 2–7.5 MB/s and is
the better first source. Rules that saved hours:

- Always compare `sha256` with the LFS oid (`/api/models/<repo>/tree/main/<subdir>` → `lfs.oid`). A resumed
  download can silently mix offsets: one shard "completed" at full size with holes in it.
- Resume only from a length you trust, and never mix mirrors mid-file — a mirror that answers 200 instead
  of 206 (ignoring `Range`) appends garbage. Fetch fixed-size chunks to separate files and concatenate.
- A parallel downloader that writes with `pwrite` must assert `206` + `Content-Range` per request; HF does
  throttle parallel range streams, and silently served prefixes produce a file of the right size.
- If HF's own CDN is slow, the same GGUF may arrive faster through ollama's registry
  (`ollama pull hf.co/<user>/<repo>:<QUANT>`) and the finished blob in `~/.ollama/models/blobs` is a plain
  GGUF llama-bench can read directly — that is how the 35B-A3B numbers above were taken without a 20 GB
  re-download.

## MoE offload on 12 GB: sweep `-ncmoe`, expect a hard edge

`-ngl 99 -ncmoe N` keeps the first N layers' experts on the CPU. The cliff is narrow and its symptom
depends on which side you are:

- N too low → weights do not fit: `failed to allocate SYCL0 buffer of size 12092959232`.
- N one lower than the edge → weights fit but the graph does not: `ggml_gallocr_reserve_n_impl: failed to
  allocate SYCL0 buffer of size 525340800` / `failed to compute pp buffers`.
- For Qwen3.6-35B-A3B UD-Q4_K_XL on 12 GB the edge was exactly between 19 (fails) and 20 (works).

So sweep 18…30 and treat each failure message as information about which allocation ran out.

## Host hang under heavy load: `xe` + AMD IOMMU

A model that does not fit the card, run hard, can take the **whole machine** down, not just the engine:

```
xe 0000:c7:00.0: [drm] *ERROR* TLB invalidation fence timeout, seqno=74412 recv=74356
xe 0000:c7:00.0: [drm] PL2 disabled for channel 0, val 0x00000000
iommu ivhd0: AMD-Vi: Event logged [IOTLB_INV_TIMEOUT device=0000:c7:00.0 address=0x1002de740]
```

The B580 sits behind its own bridge on an AMD root port (see the topology above), so every host-mapped
read the card does is an IOMMU invalidation; under a stream of them the card stops answering and the
compositor never gets a frame — a black screen with a live-but-useless box (1621 such lines in one boot).

Rules that keep it from repeating:

- **One GPU client at a time.** No llama-bench next to an Ollama server on the same card, no two
  containers: they multiply the invalidations.
- **Model larger than VRAM goes in with `-ncmoe`**, never "just try `-ngl 99`" — that is the configuration
  that wedged the host (18 GB GGUF against 12 GB).
- **Check between steps, not after:** `journalctl -k --since -3min | grep -iE 'TLB invalidation|IOTLB_INV'`
  and stop the run on the first hit; recovery is a reboot, and the card does come back (verify `lspci -nn`
  + `lsmod | grep xe` after boot).
- **Do not "fix" it by blacklisting `xe` or pinning `pcie_aspm=powersupersave`.** The first removes the
  accelerator the bench exists for (the desktop runs on the iGPU either way) and the second is known to
  make BMG cards vanish after a reboot on AMD root ports. Use `powersave`/`performance` if the knob is
  touched at all.

## ArcAngel (`itstxl/arcangel`) — per-chip SYCL engine

- Recipes live in the repo: `cards.tsv` (chip, VRAM, AOT target `bmg_g21` for B570/B580/Pro B50/B60) and
  `cards-qwen4.tsv` for Qwen4-35B-A3B (b580: Q2 ctx 98304 / KV 8 bit, Q4 ctx 98304 / 4 bit).
- Published image `ghcr.io/itstxl/arcangel:latest` (~2.8 GB) contains the Intel runtime and the tokenizer;
  only the GGUF is mounted in.
- With podman and no compose provider, replicate `compose.yaml` by hand:

```sh
podman run -d --name arcangel --user $(id -u):$(id -g) --group-add <render gid> \
  --device /dev/dri/renderD129:/dev/dri/renderD129:rw --ulimit memlock=-1 \
  --cap-drop ALL --security-opt no-new-privileges --security-opt label=disable \
  -v /path/Qwen4:/models:ro -e ARCANGEL_SPEC=copy -e XDG_CACHE_HOME=/tmp \
  -p 127.0.0.1:8082:8082 arcangel \
  --model /models/Qwen4-35B-A3B-UD-Q2_K_XL-00001-of-00002.gguf --n-ctx 98304 --kv-bits 8
```

- Qwen4-35B-A3B is two shards: 16.16 GB of model plus an 11.52 GB n-gram (PLE) table that is read on the
  host every token. Both files must sit side by side; the second one alone buys nothing.
- Experts of Qwen4 live in pinned system RAM (Q2 ~12.8 GiB) with a hot-expert cache in VRAM — it wants
  ~32 GB RAM (Q2) / ~48 GB (Q4) so the PLE table stays in page cache.
- It runs ITS OWN model families only (Inkling 2 Mini, Qwen4-35B-A3B). A `qwen35moe` GGUF such as
  Qwen3.6-35B-A3B is not a substitute and its llama-bench numbers are not comparable to ArcAngel's.
- Benchmark it through its OpenAI-compatible server, not with llama-bench — the engine's own kernels and
  drafting are the thing under test. `/v1/completions` answers `{"error": {"message": "not found"}}`:
  only `/v1/chat/completions` exists. Stream it (`stream: true`, `stream_options.include_usage`) and take
  the token count from `usage.completion_tokens`; deltas carry text in `delta.content` or
  `delta.reasoning_content`, never in `choices[].text`. Cross-check with `GET /stats`, whose `last` object
  prints `gen_tok_s`, `prompt_tokens/prompt_s` (prefill) and `spec_accepted/spec_drafted`.
- Measured anchor (B580, b580/q2 recipe, ctx 98304, 8-bit KV, 256 tokens, temp 0): **103.7 tok/s decode**
  (server 104.1), TTFT 398 ms, prefill ~885 tok/s at 1310 prompt tokens, cache `139 of 256 experts` (6.94 GiB),
  engine ready in 10.7 s. That is ~1.9x the 54.7 tok/s llama.cpp SYCL gets from a different 35B-A3B.
- The model id is `qwen4-35b-a3b`; Qwen4 emits reasoning first, so short `max_tokens` runs are all
  `reasoning_content` and measure TTFT/drafting, not prose speed.
