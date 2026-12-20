---
name: local-llm-engine-bringup
description: Use when running or measuring a local model on a GPU.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, windows]
metadata:
  hermes:
    tags: [llm, gpu, strata, nvidia, pascal, intel-arc, sycl, inference-engine, vram]
    related_skills: [local-llm-on-amd-igpu]
---

# Bringing a model up on a specific GPU

## When to Use

- "Run model X through engine Y on card Z" (Strata, Ollama, LM Studio, llama.cpp, vLLM, Magnitude).
- The user says a card is installed but the tools do not show it.
- "How fast is it / будет ли модель N быстрее" — measuring the tok/s a client app (OpenCode,
  LM Studio, a harness) actually gets, or comparing a candidate model against the one in use.

Half-remembered product names map like this: «квен 3.8 next» = **Qwen3.8-Flash-Next** (125B MoE);
«strsta» / «страта» = **Strata** (MIT engine, `Niko1221/Strata`, streams experts beyond VRAM);
«квен 3.6» = Qwen3.6-35B-A3B. Resolve the name before searching docs.

Order of work: **silicon → enumeration → fit → install → measure**. The smallest viable pack of a
big MoE is 58-190 GB; nothing gets downloaded before steps 1-3 pass.

## 1. Prove the accelerator exists on the bus

Read-only probe of everything in this step (vendor ids, per-GPU link width/speed, hotplug slots,
`10de`/`nvidia` matches across every recorded boot): `scripts/gpu-bus-check.sh`.

```sh
lspci -nn | grep -Ei '10de|1002|vga|3d|display'
ls /dev/nvidia* /dev/dri
lsmod | grep -Ei 'nvidia|nouveau'
journalctl -k --no-pager | grep -iE '10de|nvidia' | head   # ALL recorded boots
ls /sys/bus/pci/slots/                                      # hotplug slots; `adapter` 0 = empty
```

Root-only follow-ups, hand them to the user to run (never ask for a password):
`echo 1 | sudo tee /sys/bus/pci/rescan`, `sudo dmidecode -t slot` (designation / type / current usage —
separates "slot empty" from "card in the slot but the link never trained").

Search **all boots**, not `-b`: `journalctl -k -b` only shows the current boot and cannot distinguish
"the card broke" from "the kernel has never seen it". Zero `10de` across every recorded boot is
positive evidence the device was never enumerated. The opposite finding matters just as much: a card
that printed `NVRM: loading …` in an earlier boot and is missing now **fell off the bus mid-run** —
grep `Xid 79|fallen off the bus|Xid 154` in the last boot that had it, and check whether its root port
is still in `lspci` at all. A vanished bridge (`00:0x.y` absent while its siblings are there) means the
firmware never re-trained the link, so no driver work can help; full power-off, not a reboot, is the
first move.

A card missing from `lspci` is not a driver problem. Rebasing the OS, installing NVIDIA/ROCm packages
or pulling weights cannot summon a device the PCI bus never saw — stop there and send the user to the
hardware checks: 8-pin/6-pin aux power on the card, card seated, BIOS `Above 4G Decoding` on, CSM off,
slot not sharing lanes with an M.2, slot not `Disabled`. Mini-PC boards carrying a mobile APU often
have only an x4 electrical slot or an OCuLink; say so instead of assuming an x16 slot.

**A card on an external link (OCuLink / eGPU dock) that never enumerates.** A spinning fan only proves the
dock's 12 V rail is up. The sequence that fixes it: shut the host down, switch the external PSU off and
unplug it for 10-15 s, reseat the OCuLink cable **at both ends** (SFF-8611 latches, one orientation only,
needs a firm push — a half-seated cable reproduces exactly "no `10de` in any boot"), then power the
external PSU **first** and boot the host after it; most BIOSes train no link for a card that appeared
after POST. Check `Above 4G Decoding` in the same trip: a card with >=4 GB of VRAM needs a 64-bit BAR
window, and the tell-tale on a working card is `Region 1` mapped above `4G` in `lspci -vv`.

**Once it enumerates, read the link, not just the device name.** `current_link_speed` /
`current_link_width` in sysfs (or `LnkSta`) show what actually trained: an OCuLink eGPU happily comes up
at 2.5 GT/s x4 (Gen1, ~1 GB/s) instead of 8 GT/s x4 (~3.3 GB/s), and on an engine that streams experts
from system RAM that is a 3x tax. **Re-read it after the vendor driver is loaded, not before** — a link
reported `2.5 GT/s` on a boot with only `nouveau`/no driver (and even in the first minutes after the
NVIDIA driver starts) can end up at `8.0 GT/s` once the card is initialized; `nvidia-smi
--query-gpu=pcie.link.gen.current` and sysfs must be compared at the same moment, and a mismatch means
"re-check later", not "broken". A port and card that both advertise Gen3+ and still train Gen1 *after*
the driver is up is a physical limit (cable / dock adapter / connector), not a driver or BIOS setting —
the `setpci` retrain probe and its decision table are in `references/pcie-link-diagnosis.md`. Fix by a
shorter/shielded cable or the port's Gen setting in BIOS, and A/B the same prompt before and after so the
claim is measured.

When a claimed device is absent, state the evidence (device count, vendor ids scanned, boots scanned)
and ask **one closed question** about where the card physically is — do not start driver work or a
download on the assumption it is present.

## 2. Match the engine to the exact silicon

Every engine publishes a support matrix by compute capability (`sm_XX`) or `gfx` target. Find the row
for this card **before** pulling anything; README lines like "runs on any consumer hardware" are
marketing.

- NVIDIA Pascal (GTX 10, `sm_61`) and Volta: only CUDA-12 builds, and in most engines only as an
  opt-in experimental path. RTX 20+ is the normal tier. CUDA-13 packages generally need driver 580+.
- AMD APUs: check the `gfx` id (`vulkaninfo`, KFD topology). Strix Point `gfx1150` is routinely named
  and excluded where Strix Halo `gfx1151` is supported. On Windows, `baseRT` (`pip install basert`, ROCm/HIP + NPU
  prefill) does run gfx1150: install pitfalls, the ASCII-path server bug and 890M numbers are in
  `references/baseRT-windows-890m.md`.
- Magnitude (`magnitude.exe`, llama.cpp-based, Vulkan 1.3 on AMD/Intel — no ROCm): service lifecycle,
  the `/inference/v1` API (not `/v1`), the streaming benchmark recipe and 890M numbers vs Ollama are
  in `references/magnitude-engine.md`. Check `models list --all` first — the qwen3 architecture and
  embedding models are rejected, and the first load of a model spends minutes compiling kernels.
- VRAM under the engine's recommendation is not a hard stop when the engine streams experts from
  RAM/SSD, but decode drops and say so up front. "12 GB or more recommended" with an 8 GB card means
  most experts live in system RAM or on disk.

Strata specifics — pack layout, per-size memory table, Pascal switches, measured tok/s, serving tunables
(cache injection, context/VRAM tradeoff, multi-chat concurrency): `references/strata-engine.md`.

Intel Arc / Xe2 (Battlemage, `xe` driver) — why the endpoint reports a fake x1 link and which sysfs file
has the real one, the gate checks (`clinfo`, `sycl-ls`, ReBAR), the llama.cpp SYCL container that needs no
host oneAPI install, the `-ncmoe` sweep and its two different OOM messages on a 12 GB card, and ArcAngel's
per-chip recipes: `references/intel-arc-xe2.md`.

## 3. Do the engine's own fit math

Add RAM + VRAM (unified memory counts once), subtract what the OS and other apps hold (`free -g`),
and compare the download plus pack-build space against `df -h`. Engines that keep an n-gram/lookup
shard on SSD read it for every token: that shard belongs on NVMe, not a spinning or USB disk.

Quote both numbers before the pull — GB to download and GB of memory — and name what gets removed
afterwards (user preference: no undeclared large pulls).

**Когда моделей на несколько десятков ГБ и на машине стоят Windows + Linux-дистрибутивы,** держать
копии в каждом `~/.ollama` незачем: стор Ollama платформенно-независим (blobs + manifests), gguf читается
любым движком. Где разместить общий том, как посчитать место, чем монтировать и какие грабли у
NTFS/`ntfs3`/WinBtrfs — `references/shared-model-store.md`. Инвентаризацию «где что лежит / какие модели
остались» из Windows (включая Linux-разделы на btrfs и ext4-тома без буквы) начинать с
`Get-Partition`/`Get-Volume`/`du` и опроса каждого порта Ollama, а не с `ollama list`: теги не говорят ни о
размере, ни о копиях на других разделах; порядок и формат ответа — в `references/shared-model-store.md`.

## 4. OS / driver path on an Atomic host

On Bazzite, Bluefin, Aurora and other Fedora Atomic images the NVIDIA driver ships **in the image**;
layering akmods is the wrong path and manual proprietary installs are not supported.

- Pascal / Maxwell / Volta → `bazzite-nvidia` (closed-module image; carries the **580 LTS** branch, the
  last one supporting these cards, kept alive with kernel-compat fixes).
- Turing and newer → `bazzite-nvidia-open`.
- Base `bazzite` carries no NVIDIA driver at all.

```sh
rpm-ostree rebase ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-nvidia:stable
```

An iGPU driving the display while a discrete card computes is normal; nothing needs the dGPU as primary.

## 5. Calibrate expectations from measured numbers

Use community/engine numbers on comparable silicon (same compute capability, similar VRAM and
bandwidth) rather than the vendor's headline card. On Pascal, Strata's own measurements put IQ3_S at
~37-38 tok/s decode and ~255 tok/s prompt on a 24 GB Tesla P40; an 8 GB GTX 1080 holds fewer experts in
VRAM and lands below that. State the estimate before the user spends an hour on the download.

Anchor for a GTX 1080 8 GB on an OCuLink link that trained Gen1 x4: Qwen3.6-35B-A3B UD-Q4_K_XL, ctx 12288 +
`--kv q4_0` → 27-32 tok/s decode, 115-132 tok/s prompt at 1-2.7K tokens, with only 5 of 256 experts per layer
in VRAM and 18.75 GiB pinned host; ctx 32768 fails with "not enough VRAM left for the hybrid experts' buffers".
Same card, Inkling-2-Mini SQ-10 (`inkling2_loop`, native `.strata`) at ctx 32768: decode 13-15 tok/s
(110-400 generated tokens, thinking on or off), prefill 155 tok/s on a 5.3K prompt, then **~29 tok/s on
a 21K prompt** (12 minutes to first token) — i.e. ~1.6x slower than Qwen3.6 in a client app and 7x worse
prefill at agent-loop prompt sizes, so it is not a speed upgrade there. The engine prefers the CPU lane
for cold experts (44.6 ms/token) over copying them across the link (152.5 ms/token) and maps the KV to host.
An expert-streaming engine that crawls is usually a slow link plus a context big enough to push KV and
experts into RAM — check `current_link_speed` and cut the context before blaming the engine.

**Harvest the machine's own numbers before benchmarking.** If the same box has a second OS (Windows next
to Linux), the user may already have run this engine on this exact card there; its launch logs carry real
prompt/decode timings plus the flags that made it fit. Mount it read-only (`lsblk`, `ntfs3` mounts under
`/run/media/<user>/`) and read the engine's own log/config dirs — for Strata
`%LOCALAPPDATA%\Strata\launch\*.engine.log` and `~\Strata\strata-*.json`, models under
`Documents\Strata\Models`. Same-partition weights can be served in place, but copy them to the native
filesystem for anything long-running: NTFS reads are slow and the pack tool wants to write beside them.

Mounting that volume has its own trap: an *internal* NTFS partition is a `HintSystem` device, so
`udisksctl mount -b /dev/…` goes through polkit and **blocks with no output** while a password dialog
waits on the desktop — it looks like a hung command and a retry just queues another prompt.
`--no-user-interaction` turns the hang into an explicit `NotAuthorizedCanObtain`, so run it first to find
out whether the session is authorized at all; otherwise start the mount once, tell the user to approve
the dialog, and keep working. Reference the partition by LABEL/UUID rather than `nvme0n1p3` — disk names
swap between boots on a dual-NVMe box, and the node that held Windows may be the ESP after a reboot.

## 6. Compare engines on the same weights, not on model cards

Same GGUF files, same prompt set, same context window, one server at a time: stop and verify the
previous one is gone (`systemctl --user is-active <unit>`, `ss -ltn | grep <port>`, `nvidia-smi`
back to idle) before starting the next. Two resident MoE models exceed 60-ish GB of RAM, and a
server you forgot about keeps the VRAM you are about to measure.

Per engine take three points: a ~30-token smoke prompt, a ~300-token generation (decode), and a
3.5-4K prompt (prefill). Read the engine's own timings, never wall clock alone — wall clock folds
prefill into the answer and makes a fast engine look slow on short replies:

| Engine | Where the numbers are |
|---|---|
| llama.cpp / LM Studio | response `timings.{prompt_per_second,predicted_per_second}`, or `print_timing` lines in its log |
| Ollama | `/api/generate` → `eval_count/eval_duration`, `prompt_eval_count/prompt_eval_duration` |
| Strata | `strata serve: session 0: prompt N tokens … generated in … ms (X tok/s)` in the engine log |
| Magnitude | no server-side timings — stream `POST 127.0.0.1:10100/inference/v1/chat/completions` with `stream_options.include_usage`, take decode from chunk timestamps + `usage.completion_tokens`; `models show <id>` prints the engine's own `~N tok/s` estimate |

Always pass the context explicitly (Ollama defaults to `num_ctx 4096`, which both truncates a long
prompt and flatters prefill) and record the offload decision the engine made — `-ngl` plus
`--n-cpu-moe` for llama.cpp, the `hybrid experts: N of M per layer in VRAM` line for Strata.

**The client app is a measurement source too.** "How fast is it in this window" and "would
model B be faster there" are answered from records, not from the GUI (clients show no tok/s):
OpenCode Desktop stores `time.firstToken`/`time.streamed` and `tokens.{output,reasoning}` per
assistant message in `~/.local/share/opencode/opencode.db`, Strata logs `reading the prompt: N of
M tokens, X s so far` + `done: N tokens in X s (Y tok/s)` to `journalctl --user -u <unit>`, LM
Studio keeps `print_timing` lines in `~/.lmstudio/server-logs/<YYYY-MM>/<date>.1.log`. Extraction
code, the `output + reasoning` divisor, the dead-model/hub-metadata harvest and the fairness rules
(one resident engine, same ctx **and prompt length**, decode from >=300 tokens):
`references/client-app-throughput.md`.

**Decode falls with prompt length on identical flags.** One Qwen3.6/Strata config measured 54 tok/s
on a 3.5-4K prompt and a 22.8 tok/s median on the 8-15k prompts an agent loop actually sends. Judge a
model swap for a client app at that app's prompt length: a 3.5-4K benchmark set against an in-app
number inverts the answer (it made a ~1.4x-slower model look like parity).

An engine can also simply not support the architecture: check before promising a comparison, with
`strata install --inspect <file.gguf>` (Strata runs Qwen3.8-Flash-Next and `qwen35moe` only — a
`flint` GGUF is rejected outright) and `strings -a libllama.so | grep -x <arch>` for the
llama.cpp-based ones. A three-way matrix with one column structurally empty is a finding, not a gap
in the test.

Anchor, one 8 GB GTX 1080 on OCuLink Gen3 x4, ctx 16384, decode / prefill tok/s: Qwen3.6-35B-A3B
UD-Q4_K_XL — Strata **54 / 256**, Ollama 34 / 150, LM Studio 34 / 134 (Strata wins by ~1.6x); Flint
Q4_K_M — Ollama 40 / 129, LM Studio 38 / 104, Strata unsupported.

## Pitfalls

- Strata's `strata update`/`--check` offers **cuda13** for a Linux CUDA host whenever `nvidia_driver` is null
  (`hardware.cuda_archs: []`), and that package has no `sm_61` — installing it on Pascal fails at load. Check the
  feed (`strata-feed.json` → `engine.packages[].archs`) for a row that actually lists `sm_61`, then install that
  package by hand: `curl … -o pkg.tar.gz`, verify its sha256 against the feed, `strata components install-file pkg.tar.gz`.
  Setup keeps the picked engine (`strata components engines` → `in use`). Force the same choice in setup with `--cuda 12`.
- `strata install --family … --model …` wants `--context` as an integer (`32768`), not `32k`; add `--no-start` to
  download the model without serving, and `--vision cpu` on a card under 24 GB so the picture reader does not eat VRAM.
- Do not install drivers to "fix" a device that is absent from `lspci`; verify the bus first.
- **Never test suspend while the dGPU is missing from the bus.** `nvidia-suspend.service` then Oopses
  inside `nvidia_modeset` (`nvidia-sleep.sh exited with irqs disabled`, `pci_pm_suspend … returns -5`),
  the failed s2idle attempt retries and leaves the display corrupt, and the box can hard-freeze into a
  power-off after which the card may not come back on the next boot. Check `lspci | grep -i 10de`
  before touching sleep, and disable KDE's idle timeout while the card is gone.
- An engine dying mid-run with nothing in its own log is a GPU-bus event more often than a model/config
  problem: `Xid 79 … GPU has fallen off the bus` + `Xid 154 GPU Reset Required` are printed by the
  kernel, not by Strata/Ollama, so grep `journalctl -k` for `Xid` before re-tuning the engine.
- **On Intel Arc the same class of event wedges the whole host, not just the engine:**
  `xe … TLB invalidation fence timeout` + `AMD-Vi: IOTLB_INV_TIMEOUT device=0000:c7:00.0` and the screen
  goes black until a reboot. It came from an oversized model run hard (`-ngl 99` with an 18 GB GGUF on a
  12 GB card, alongside other GPU work). Keep one GPU client at a time, bring over-VRAM models in with
  `-ncmoe`, grep those two lines between steps, and do not disable `xe` to "stabilize" the box —
  `references/intel-arc-xe2.md` has the log signature, the rules and the recovery check.
- Strata shape models (arch `inkling2_loop`, `q4_lite`, …) need their **own engine component**, not the
  generic one: the wrapper refuses with "inkling2 needs its own engine … the component folder holds no
  engine package". It lives at `<components>/shapes/<shape>/engine/<ver>-<platform>-<backend>[-<variant>]/`
  (`shapes` is a sibling of `engine/`), ships as a separate release asset
  (`strata-inkling-<ver>-linux-x86_64-cuda-cuda12.tar.gz`), and `strata components install-file` **rejects**
  it (`engine-component.json is not an engine component (id 'strata-inkling')`). `strata update --model-config`
  does not fetch it either. Working install: download the asset, `tar xzf` it into that exact folder, then
  start as usual — `engine_component.expand` re-hashes every file against the manifest and checks the
  signature before loading. Model itself is a native `.strata` container, useless to llama.cpp/Ollama/LM Studio.
- `pkill -f '<pattern>'` also matches the shell that runs that very command and kills your own call
  (exit -15, nothing else happens — the job you meant to stop keeps running). `pgrep -af` first and `kill`
  by PID, captured in one call and used in the next. When no PID is at hand, build the pattern from
  concatenated literals so the agent's own command line never contains it: `P="ollama"" pull"; pgrep -f "$P"`.
- A `--rm` container survives the death of its client (tool timeout, killed pipeline): it stays `Up`
  holding its VRAM, and every later run fails with `failed to allocate SYCL0 buffer` on sizes far below
  what the card has — a false OOM that reads as "the model does not fit". Run `podman ps -a` (and
  `docker ps`) before believing any allocation failure, remove the stale container, then repeat the exact
  config that failed.
- A `nohup … &` inside a `background=true` terminal call returns `exit 0` the moment the launcher shell
  exits; that result says nothing about the job. Judge progress by the artifact (size/mtime of the
  `.part` file) and know when it truly finished with a watcher as its own background call:
  `while pgrep -f '<job>' >/dev/null; do sleep 20; done` + `notify=true`. Chunked downloaders keep a
  `*.part.chunks` map — a single missing chunk shows as `(100%)` in the log while the file stops growing.
- Verify any multi-GB model fetch against the repo's own size and sha256, and check each chunk's length
  before appending: a resumed download through a mirror that ignores `Range`, or a parallel writer into one
  file, yields a file of exactly the right size with holes in it (right size, wrong hash, several distant
  offsets hashing identically). Chunked recipe, hash source and traffic forensics:
  `references/large-model-fetch.md`.
- Sample throughput over at least one chunk interval, not over seconds: a file that grows in 256 MB
  appends reports `0 MB/s` for minutes at a time.
- The host's disk names are not stable across boots (`nvme0`/`nvme1` swapped after a reboot) and a
  partition mounted by `udisksctl` is not remounted automatically. A Steam library kept on such a
  partition simply disappears, and Steam re-downloads the whole game instead of erroring — which eats the
  bandwidth and disk you reserved for the model. Reference partitions by UUID/LABEL and put the library
  mount in `/etc/fstab` (user's sudo), and after any reboot re-check `df -h` before starting a download.
- Do not size a model by download size alone — RAM+VRAM decides, and an SSD-resident shard is read
  per token.
- A `--plan` / dry-run flag exists in most engines (`strata launch --plan ...`); use it to show the
  user what would be downloaded instead of actually downloading it.
- Do not compare runtimes across different models; the spread between a dense 8B and a 35B MoE dwarfs
  any engine difference. Compare the *same weights* across engines instead (step 6).
- Name the process that actually answers before measuring or restarting anything: an Electron
  client (OpenCode Desktop) is only the renderer — its `*-cli serve --service` child owns the port
  and drives the engine. Read `ss -ltnp` and the engine that owns the port; the window's model is in
  the client DB (`session_v2.model`), not in the window title.
- Weights deleted from disk do not erase their measurements: hub metadata
  (`~/.lmstudio/hub/models/<owner>/<name>/model.yaml` → params, min memory, context) and old
  `~/.lmstudio/server-logs` still carry params, ctx, offload and tok/s. Harvest them before telling
  the user a comparison needs a fresh multi-GB download.
- A short completion inflates decode: the same flint Q4_K_M read 29.8 tok/s on a 30-token answer and
  23.3 tok/s on 650-token answers on one card and run. Quote decode from >=300 generated tokens, and
  never from a progress bar or a stopwatch.
- `strata launch` re-detects the GPU and, on a box with a discrete NVIDIA card **and** an AMD iGPU,
  can pick the iGPU: `This Strata is for NVIDIA cards … this PC needs hip (requested)`. `launch` has no
  `--cuda` flag; run `strata install … --cuda 12` instead, or edit the written run config
  (`"backend": "cuda", "cuda": 12, "gpu": 0`) and start `serve/server.py --engine strata --config <json>`.
  Only cards visible in `nvidia-smi`/sysfs at that moment count, so do this after the driver is loaded.
- `--model-path` exists on `strata launch`, **not** on `strata install` (install takes `--gguf-dir`); and a
  model file must end in `.gguf` or Strata ignores it — an Ollama blob has no extension, so symlink it
  (`ln -s ~/.ollama/models/blobs/sha256-… ~/models/<name>.gguf`). Model size names are case-sensitive
  (`--model Q2_0`, not `q2_0`).
- Read a host-resident MoE's RSS as weights, not as a leak: 40 GB RSS for Qwen3.6-35B-A3B UD-Q4_K_XL is
  the 21.7 GB GGUF plus 18.66 GiB of pinned experts, and cutting the conversation cache 9 GiB → 4 GiB
  left RSS unchanged. Add up the weights before calling a process bloated, and change the suspect knob
  once to prove it rather than reporting a leak you have not measured.
- One active generation per engine. Open chat tabs cost nothing, simultaneous turns cost everything:
  four chats against one 8 GB card dropped decode from 54 to 17-20 tok/s each and pushed the card to
  74-77 °C. When the user asks why it is slow or hot with several tabs answering, answer "serialize",
  not "re-tune".
- Put serving flags in the run config JSON (`args`), not on a command line: whatever restarts the engine
  later — desktop app, another chat, the user — re-reads that file, so `--max-context`, `--kv`,
  `--conversation-cache-mib` survive a restart and a hand-typed flag does not. Back the file up before
  editing, then verify with `tr '\0' ' ' < /proc/<engine-pid>/cmdline` and the `/health` `max_context`.
- Model server died and the `systemd-run --user --unit=<name>` unit is gone from
  `systemctl --user list-units --all`: that was a transient unit with `--collect`, so it vanishes with the
  process and `systemctl --user restart` says "could not be found". Restart from the written run config and
  the wrapper script, not from the GUI app:
  `systemd-run --user --unit=strata-qwen36 --collect --working-directory=<terminal/ver> <py3.12> serve/server.py --engine strata --config <install/strata-<model>.json> --port 8080`,
  then poll `curl -s 127.0.0.1:8080/health` for `"loaded": true` (≈20 s warm) and prove inference with one
  short `/v1/chat/completions`. Agent chats pinned to that endpoint fail with
  `launch_credentials_unavailable` ("model.api_key changed") and never recover — tell the user to `/new`.
- A long-running local server started by the agent dies when its launcher shell exits: Strata's
  `serve/server.py` traps that as `KeyboardInterrupt` and shuts down. Run it under
  `systemd-run --user --collect --unit=<name> -p LimitRTTIME=infinity …` — that also clears the desktop
  session's `RLIMIT_RTTIME` limit, which otherwise lets Linux SIGKILL the server mid-run.
- LM Studio's bundled CUDA `llama-server` needs its vendored runtime:
  `LD_LIBRARY_PATH=~/.lmstudio/extensions/backends/vendor/linux-llama-cuda-vendor-v1:<backend dir>`,
  else `libcudart.so.11.0: cannot open shared object file`. Check `sm_61` in that build's
  `libggml-cuda.so` before promising Pascal support; MoE on a small card wants
  `-ngl 999 --n-cpu-moe 99 -fa on -ctk q8_0 -ctv q8_0`.
- Ollama hides its own offload choice behind `PROCESSOR` in `ollama ps` (`3%/97% CPU/GPU`) and defaults
  `num_ctx` to 4096 — set `options.num_ctx` explicitly in every benchmark request.
