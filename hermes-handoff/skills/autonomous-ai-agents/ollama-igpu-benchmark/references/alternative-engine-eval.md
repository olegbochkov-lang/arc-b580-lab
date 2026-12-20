# Evaluating a non-Ollama local inference engine on this machine

Goal: answer "does it run here, and is it faster than Ollama?" without downloading tens of
GB first. Ollama on this box is the baseline (see `iGPU-baseline.md`); the target GPU is a
Radeon 890M iGPU = **gfx1150** (Strix Halo / Ryzen AI Max is gfx1151).

## 1. Arch gate on the release feed

Vendor engines ship prebuilt binaries keyed by GPU arch. Read the feed and compare:

```python
import json, urllib.request
feed = json.loads(urllib.request.urlopen(
    "https://github.com/<org>/<repo>/releases/latest/download/<engine>-feed.json").read()
    .decode("utf-8"), strict=False)          # vendor JSON is often not strict
for p in feed["engine"]["packages"]:
    if p.get("platform", "").startswith("windows") or p.get("backend") == "hip":
        print(p.get("platform"), p.get("backend"), p.get("variant"), p.get("archs"))
```

Observed shape for one such engine: Windows HIP packages listed exactly
`gfx1100, gfx1101, gfx1102, gfx1151` — no gfx1150 anywhere, i.e. no package for this iGPU.
A "Windows + AMD" line in the README is not support; the `archs` array is.

Also ask the CLI itself what it would offer, with the backend forced:

```bash
STRATA_ENGINE_BACKEND=hip-rdna3 strata.py update --check --output json   # status/offered/reasons
```

## 2. Device probe is the verdict

Run the engine's probe from the installed engine directory before touching a model:

```bash
cd "$LOCALAPPDATA/<Engine>/components/engine/<ver>-windows-x86_64-hip-rdna3" && ./strata-device.exe
```

Typical refusal: `GPU 0 (AMD Radeon(TM) 890M Graphics, gfx1150) is not an architecture this
engine was compiled for (gfx1100,gfx1101,gfx1102,gfx1151); compile it for this card … or
choose another GPU with HIP_VISIBLE_DEVICES`. Quote that line verbatim to the user — it names
the supported archs and the build flag, so it is both the diagnosis and the alternative.

## 3. Does a CPU fallback exist?

```bash
./strata.exe --help | grep -iE '^\s+--(cpu|gpu|device|backend|threads|no-gpu|avx)'
```

An engine can require a GPU even for "CPU-ish" options: `--mmap-experts` and
`--resident-cpu-experts` only relocate MoE experts, the attention/dense path still runs on
GPU. No `--cpu`/`--no-gpu`/threads flag in `--help` = CPU-only mode does not exist; do not
promise one.

## 4. Reuse the model already on disk (hardlink + preflight)

Copying a 22 GB GGUF to try an engine is wasted time and disk. The Ollama blob and the
engine's model dir are on the same volume, so hardlink it — same inode, 0 bytes:

```python
import os
blob = r"C:\Users\<u>\.ollama\models\blobs\sha256-<digest>"
dst  = r"C:\Users\<u>\Engine-models\Qwen3.5-35B-A3B-Q4_K_M.gguf"
os.makedirs(os.path.dirname(dst), exist_ok=True)
os.link(blob, dst)          # same file: os.stat(dst).st_ino == os.stat(blob).st_ino
```

Two requirements: an **ASCII** directory path (non-ASCII confuses the bundled runtime's
argv) and a real `.gguf` extension — importers filter on the suffix, and the blob is named
`sha256-…` with none.

`os.link` or PowerShell `New-Item -ItemType HardLink -Path <dst> -Target <blob>` both work. Do
**not** use `cmd //c "mklink /H …"` from git-bash: it spins up an interactive cmd shell, prints
nothing and hangs the tool call instead of creating the link (a hang here is the shell, not
the filesystem). Deleting the link later never touches the Ollama blob.

The engine's `models import --plan --output json <path>` runs a preflight for free and prints
the parsed arch and tensor count (`qwen35moe`, 733 tensors, 21.2 GB) — that is the proof the
file is a usable GGUF and the fastest way to catch "wrong architecture" before downloading
vendor packs.

## 5. Portable control bundle: run its Python without polluting the system

Unzip the bundle into one directory and drive its own interpreter with a clean env, so the
bundled runtime does not pick up user site-packages or the machine's Python:

```bash
cd "C:/Users/<u>/<Engine>"
PYTHONUTF8=1 PYTHONNOUSERSITE=1 PYTHONHOME= PYTHONPATH= ./python/python.exe strata.py doctor
```

Use `PYTHONUTF8=1` on a Cyrillic profile: without it the console output mojibakes and looks
like an engine error. If the engine state lives in `%LOCALAPPDATA%\<Engine>` while the control
bundle is elsewhere, both are teardown targets.

## 6. Teardown

- `strata.py components remove <ver>` can refuse while the engine's binaries are mapped;
  after it, kill the holders (`handle64.exe -accepteula -nobanner -u <Engine>`, then
  `Stop-Process -Id … -Force`) and delete `%LOCALAPPDATA%\<Engine>`, the bundle dir, and the
  hardlink dir. A `PermissionError` here is a mapped image, not a corrupt file.
- Antivirus hits on these engines are commonly false positives (`PDM:Trojan.Win32.Generic`,
  `BSS:Trojan.Win32.Generic` on unsigned vendor binaries, reported and closed upstream).
  Report an AV block as a block; do not call the engine malware without corroboration, and do
  not disable protection to make it run.
- Verify afterwards: no Uninstall registry entry (`HKCU`/`HKLM` + `WOW6432Node`), no `Run`
  value, no `PATH` entry, and the Ollama blob still present at its full size.

## 7. Launching it and what its "gateway" actually is

Answer "how do I just run a local model on it, window or browser?" from these facts, not from
the updater's wording:

- `strata launch` is a **terminal TUI** — guided screens (pick model, tune, serve) and then a
  monitor with 7 views (`1`-`7`, arrows) reading `/metrics` for speed, GPU load, VRAM, temp and
  context fill. `--no-tui` serves headless and prints the address; `launch --status` /
  `launch --stop` control it.
- The gateway is plain HTTP, **OpenAI-compatible**, `127.0.0.1:8080` by default; `--port`,
  `--access local|lan|cloudflare|tailscale`, `--api-key` widen it. `strata connect hermes`
  writes a client config pointing at the running server.
- A browser page exists but is **opt-in**: "No web page opens unless you pass `--open`" (the
  Monitor page). No desktop window exists in the Terminal build — `update --check` mentioning
  "App latest is 0.2.17" refers to a separate desktop app, not an installed window; check for
  `%LOCALAPPDATA%\Programs\*` / `Strata*.exe` before calling the desktop app present.

## 8. Reporting

One table — step / result (arch-support gate, device probe, import preflight, benchmark) — plus the
verbatim refusal, plus the Ollama baseline numbers it would have been compared against
(`qwen3.5:35b`: decode 21.1-22.0 tok/s, warm prefill ~390-430 tok/s @2.5k, load 17-30 s on
0.40.15). Saying "0 tok/s, does not start" is more useful than an empty comparison.
