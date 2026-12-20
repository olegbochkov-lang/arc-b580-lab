#!/usr/bin/env python3
"""Collect local-LLM throughput measurements on THIS machine and append them to a
shared JSONL file (bench/data/<host>-<os>.jsonl in the skills repo).

Nothing is downloaded and no model is loaded unless --run is passed explicitly.
Stdlib only, Python 3.8+, runs on Linux / macOS / Windows (git-bash, cmd, PowerShell).

Sources of numbers, in the order the script tries them:
  1. Ollama server logs  -> per-request `prompt eval time` / `eval time` lines;
     the model is resolved from the blob path in `starting llama-server` via the
     Ollama manifests, the device from `using device ...`.
  2. LM Studio logs      -> `print_timing` lines (`tokens per second`), context and
     offload from `n_ctx_slot` / `n_gpu_layers already set by user to N`.
  3. Strata engine logs  -> `prompt N tokens ... (X tok/s)` / `N generated in ... (X tok/s)`.
  4. Optional --run      -> a live /api/generate measurement (short + ~2k prompt).

Usage
  python3 collect.py                          # harvest logs of this machine
  python3 collect.py --run qwen36             # also measure that Ollama model live
  python3 collect.py --ollama-log /path/server.log --models-dir /path/.ollama/models \
                     --origin win-offline
  python3 collect.py --json                   # print records, do not append
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT_DIR = os.path.join(HERE, "data")


# ---------------------------------------------------------------- helpers
def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True,
                           text=True, timeout=timeout, errors="replace")
        return p.stdout or ""
    except Exception:
        return ""


def first_line(path, limit=200):
    try:
        with open(path, "r", errors="replace") as f:
            return f.readline(limit).strip()
    except Exception:
        return ""


def median(vals):
    return round(statistics.median(vals), 1) if vals else None


def cpu_model():
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    if sys.platform == "win32" or sys.platform == "cygwin":
        out = run('powershell -NoProfile -Command "(Get-CimInstance Win32_Processor).Name"')
        return out.strip().splitlines()[0] if out.strip() else ""
    if sys.platform == "darwin":
        return run("sysctl -n machdep.cpu.brand_string").strip()
    return ""


def total_ram_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    return round(int(line.split()[1]) / 1048576, 1)
    except Exception:
        pass
    try:
        import ctypes  # windows / generic fallback
        return None
    except Exception:
        return None


def os_name():
    if sys.platform.startswith("linux"):
        pretty = ""
        try:
            with open("/etc/os-release") as f:
                for line in f:
                    if line.startswith("PRETTY_NAME"):
                        pretty = line.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
        return "linux" + (f" ({pretty})" if pretty else "")
    if sys.platform == "darwin":
        return "macos " + run("sw_vers -productVersion").strip()
    return sys.platform


def list_gpus():
    """[(name, note)] - whatever the platform can name without extra tools."""
    out = []
    if sys.platform.startswith("linux"):
        for line in run("lspci -nn").splitlines():
            if re.search(r"vga|3d controller|display controller", line, re.I):
                out.append((line.split(": ", 1)[-1].strip(), ""))
    elif sys.platform == "darwin":
        txt = run("system_profiler SPDisplaysDataType")
        for m in re.finditer(r"Chipset Model: (.+)", txt):
            out.append((m.group(1).strip(), ""))
    else:
        txt = run('powershell -NoProfile -Command "Get-CimInstance Win32_VideoController | '
                  'Select-Object -Property Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"')
        try:
            data = json.loads(txt or "[]")
            if isinstance(data, dict):
                data = [data]
            for d in data:
                name = (d.get("Name") or "").strip()
                drv = d.get("DriverVersion") or ""
                if name:
                    out.append((name, f"driver {drv}" if drv else ""))
        except Exception:
            pass
    return out


def http_json(url, payload=None, timeout=20):
    data = None
    headers = {"Content-Type": "application/json", "Authorization": "Bearer ollama"}
    if payload is not None:
        data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


# ---------------------------------------------------------------- ollama
def ollama_models_dir(explicit=None):
    if explicit:
        return explicit
    for cand in (os.environ.get("OLLAMA_MODELS"),
                 os.path.expanduser("~/.ollama/models"),
                 os.path.expanduser(r"%USERPROFILE%\.ollama\models")):
        if cand and os.path.isdir(cand):
            return cand
    return None


def blob_to_tag(models_dir):
    """sha256 digest of a model layer -> 'name:tag' (+ size GB)."""
    mapping = {}
    if not models_dir:
        return mapping
    for root in ("manifests", "manifests-v2"):
        base = os.path.join(models_dir, root)
        for dirpath, _dirs, files in os.walk(base):
            for fn in files:
                path = os.path.join(dirpath, fn)
                try:
                    with open(path) as f:
                        man = json.load(f)
                except Exception:
                    continue
                layers = man.get("layers") or []
                weight = next((l for l in layers
                               if str(l.get("mediaType", "")).endswith("image.model")), None)
                if not weight:
                    continue
                tag = f"{os.path.basename(os.path.dirname(path))}:{fn}"
                info = {"tag": tag, "size_gb": round(weight.get("size", 0) / 1e9, 1)}
                cfg = (man.get("config") or {}).get("digest", "").replace("sha256:", "")
                if cfg:
                    try:
                        with open(os.path.join(models_dir, "blobs", "sha256-" + cfg)) as cf:
                            c = json.load(cf)
                        info["arch"] = c.get("model_family")
                        info["params"] = c.get("model_type")
                    except Exception:
                        pass
                mapping[weight["digest"].replace("sha256:", "")] = info
    return mapping


def ollama_log_paths(explicit):
    if explicit:
        return explicit
    paths = []
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, ".ollama", "logs", "server.log"),            # linux/mac daemon
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Ollama"),      # windows
    ):
        if os.path.isdir(cand):
            paths += [os.path.join(cand, f) for f in sorted(os.listdir(cand))
                      if f.startswith("server") and f.endswith(".log")]
        elif os.path.isfile(cand):
            paths.append(cand)
    return paths


RE_START = re.compile(r'starting llama-server.*?--model (\S+).*?-c (\d+)')
RE_DEVICE = re.compile(r'using device (\S+) .*?- (\d+) MiB free')
RE_OFFLOAD = re.compile(r'load_tensors: offloaded (\d+)/(\d+) layers to GPU')
RE_PP = re.compile(r'prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens')
RE_TG = re.compile(r'(?<!prompt )eval time =\s*([\d.]+) ms /\s*(\d+) tokens')


def harvest_ollama_logs(paths, blobmap, origin, notes_prefix="log"):
    recs = []
    for path in paths:
        model, ctx, device, offload, minfo = None, None, None, None, {}
        for line in open(path, "r", errors="replace"):
            m = RE_START.search(line)
            if m:
                path_ = m.group(1).replace('"', "").replace("\\\\", "\\").replace("\\", "/")
                blob = path_.rsplit("/", 1)[-1].replace("sha256-", "")
                ctx = int(m.group(2))
                info = blobmap.get(blob)
                model = info["tag"] if info else f"blob:{blob[:12]}"
                minfo = info or {}
                continue
            m = RE_DEVICE.search(line)
            if m:
                device = m.group(1)
                continue
            m = RE_OFFLOAD.search(line)
            if m:
                offload = f"{m.group(1)}/{m.group(2)} layers"
                continue
            m = RE_PP.search(line)
            if m and model:
                ms, tok = float(m.group(1)), int(m.group(2))
                if tok >= 200 and ms > 0:
                    recs.append(dict(origin=origin, engine="ollama", model=model,
                                     arch=minfo.get("arch"), params=minfo.get("params"),
                                     size_gb=minfo.get("size_gb"),
                                     ctx=ctx, device=device, offload=offload,
                                     pp_tok_s=round(tok / (ms / 1000), 1), pp_tokens=tok,
                                     source=f"{notes_prefix}:{os.path.basename(path)}"))
                continue
            m = RE_TG.search(line)
            if m and model:
                ms, tok = float(m.group(1)), int(m.group(2))
                if tok >= 16 and ms > 0:
                    recs.append(dict(origin=origin, engine="ollama", model=model,
                                     arch=minfo.get("arch"), params=minfo.get("params"),
                                     size_gb=minfo.get("size_gb"),
                                     ctx=ctx, device=device, offload=offload,
                                     gen_tok_s=round(tok / (ms / 1000), 1), gen_tokens=tok,
                                     source=f"{notes_prefix}:{os.path.basename(path)}"))
    return recs


# ---------------------------------------------------------------- lm studio
RE_LMS_TG = re.compile(r'eval time =\s*([\d.]+) ms /\s*(\d+) tokens')
RE_LMS_PP = re.compile(r'prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens')
RE_LMS_CTX = re.compile(r'n_ctx_slot = (\d+)')
RE_LMS_NGL = re.compile(r'n_gpu_layers already set by user to (\d+)')


def lmstudio_log_paths(explicit, limit=12):
    if explicit:
        return explicit
    base = os.path.expanduser("~/.lmstudio/server-logs")
    if not os.path.isdir(base):
        return []
    found = []
    for dirpath, _d, files in os.walk(base):
        for fn in files:
            if fn.endswith(".log"):
                found.append(os.path.join(dirpath, fn))
    found.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return found[:limit]


def harvest_lmstudio_logs(paths, origin):
    recs = []
    for path in paths:
        ctx, ngl, model = None, None, None
        for line in open(path, "r", errors="replace"):
            m = re.search(r'load_model: (?:loading|initializing).*?(?:model|name)[ =:]+([^\s,]+)', line)
            if m:
                model = m.group(1)
            m = RE_LMS_CTX.search(line)
            if m:
                ctx = int(m.group(1))
            m = RE_LMS_NGL.search(line)
            if m:
                ngl = m.group(1)
            m = RE_LMS_PP.search(line)
            if m:
                ms, tok = float(m.group(1)), int(m.group(2))
                if tok >= 200 and ms > 0:
                    recs.append(dict(origin=origin, engine="lmstudio", model=model, ctx=ctx,
                                     offload=f"ngl {ngl}" if ngl else None,
                                     pp_tok_s=round(tok / (ms / 1000), 1), pp_tokens=tok,
                                     source=f"log:{os.path.basename(path)}"))
                continue
            m = RE_LMS_TG.search(line)
            if m:
                ms, tok = float(m.group(1)), int(m.group(2))
                if tok >= 16 and ms > 0:
                    recs.append(dict(origin=origin, engine="lmstudio", model=model, ctx=ctx,
                                     offload=f"ngl {ngl}" if ngl else None,
                                     gen_tok_s=round(tok / (ms / 1000), 1), gen_tokens=tok,
                                     source=f"log:{os.path.basename(path)}"))
    return recs


# ---------------------------------------------------------------- strata
RE_ST_SERVE = re.compile(r'prompt (\d+) tokens .*?\(([\d.]+) tok/s\)')
RE_ST_DONE = re.compile(r'(\d+) generated in (\d+) ms \(([\d.]+) tok/s\)')
RE_ST_EXPERTS = re.compile(r'(\d+) of (\d+) experts? .*?VRAM')
RE_ST_CTX = re.compile(r'max[-_ ]context[ =:]+(\d+)')


def strata_log_paths(explicit, limit=20):
    if explicit:
        return explicit
    found = []
    for base in (os.path.expanduser("~/.local/share/strata/install"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Strata", "install"),
                 os.path.expanduser("~/Strata")):
        if os.path.isdir(base):
            for dirpath, _d, files in os.walk(base):
                for fn in files:
                    if fn.endswith(".log"):
                        found.append(os.path.join(dirpath, fn))
    found.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return found[:limit]


def harvest_strata_logs(paths, origin):
    recs = []
    for path in paths:
        ctx, experts = None, None
        for line in open(path, "r", errors="replace"):
            m = RE_ST_EXPERTS.search(line)
            if m:
                experts = f"{m.group(1)}/{m.group(2)} experts in VRAM"
            m = RE_ST_CTX.search(line)
            if m:
                ctx = int(m.group(1))
            m = RE_ST_SERVE.search(line)
            if m:
                recs.append(dict(origin=origin, engine="strata", model=None, ctx=ctx,
                                 offload=experts, pp_tok_s=float(m.group(2)),
                                 pp_tokens=int(m.group(1)),
                                 source=f"log:{os.path.basename(path)}"))
                continue
            m = RE_ST_DONE.search(line)
            if m and int(m.group(1)) >= 16:
                recs.append(dict(origin=origin, engine="strata", model=None, ctx=ctx,
                                 offload=experts, gen_tok_s=float(m.group(3)),
                                 gen_tokens=int(m.group(1)),
                                 source=f"log:{os.path.basename(path)}"))
    return recs


# ---------------------------------------------------------------- live api
def engine_device_hint():
    """Best-effort: which accelerator the engine reported in its own log (Linux)."""
    if not sys.platform.startswith("linux"):
        return None
    out = run("journalctl --user -n 2000 --no-pager")
    hits = re.findall(r'using device (.+?) - \d+ MiB free', out)
    if hits:
        return hits[-1].strip()
    hits = re.findall(r'name=(\S+) description="([^"]+)"', out)
    return f"{hits[-1][0]} ({hits[-1][1]})" if hits else None


def api_bench(model, base="http://127.0.0.1:11434", gen_tokens=180, ctx=None):
    """Return (gen_tok_s, pp_tok_s, pp_tokens) measured through /api/generate."""
    filler = "Осенний лес шумит и пахнет сырой листвой. " * 130
    opts = {"num_predict": gen_tokens, "temperature": 0.7}
    if ctx:
        opts["num_ctx"] = ctx
    out = {}
    for label, prompt in (("short", "Перечисли три преимущества локальных моделей."),
                          ("long", filler + "\n\nКратко: о чём этот текст?")):
        body = {"model": model, "prompt": prompt, "stream": False,
                "keep_alive": "15m", "options": opts}
        try:
            r = http_json(f"{base}/api/generate", body, timeout=1800)
        except Exception as e:
            print(f"  ! {model} {label}: {e}", file=sys.stderr)
            continue
        ec, ed = r.get("eval_count", 0), r.get("eval_duration", 0) or 1
        pc, pd = r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 0) or 1
        if label == "short":
            out["gen_tok_s"] = round(ec / (ed / 1e9), 1)
            out["gen_tokens"] = ec
        else:
            out["pp_tok_s"] = round(pc / (pd / 1e9), 1)
            out["pp_tokens"] = pc
        out["load_s"] = round((r.get("load_duration", 0) or 0) / 1e9, 1)
    try:
        ps = http_json(f"{base}/api/ps").get("models", [])
        for m in ps:
            if m.get("name", "").startswith(model.split(":")[0]):
                out["ctx"] = m.get("context_length")
                out["vram_gb"] = round(m.get("size_vram", 0) / 1e9, 1)
                out["size_gb"] = round(m.get("size", 0) / 1e9, 1)
        http_json(f"{base}/api/generate", {"model": model, "keep_alive": 0}, timeout=60)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- output
def key(rec):
    return (rec.get("origin"), rec.get("engine"), rec.get("model"), rec.get("ctx"),
            rec.get("device"), rec.get("offload"), rec.get("gen_tok_s"),
            rec.get("pp_tok_s"), rec.get("gen_tokens"), rec.get("pp_tokens"))


def append_jsonl(path, recs):
    seen = set()
    if os.path.exists(path):
        for line in open(path, errors="replace"):
            try:
                seen.add(key(json.loads(line)))
            except Exception:
                pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    added = 0
    with open(path, "a") as f:
        for r in recs:
            k = key(r)
            if k in seen:
                continue
            seen.add(k)
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            added += 1
    return added


def summarise(recs):
    groups = {}
    for r in recs:
        g = (r.get("engine"), r.get("model"), r.get("ctx"), r.get("device") or r.get("offload"))
        groups.setdefault(g, ([], []))
        if r.get("gen_tok_s"):
            groups[g][0].append(r["gen_tok_s"])
        if r.get("pp_tok_s"):
            groups[g][1].append(r["pp_tok_s"])
    print(f"{'engine':10} {'model':34} {'ctx':>7} {'device/offload':24} {'gen':>7} {'pp':>8} n")
    for (eng, model, ctx, dev), (gen, pp) in sorted(groups.items(), key=lambda x: str(x[0])):
        print(f"{eng or '-':10} {str(model)[:34]:34} {str(ctx or '-'):>7} {str(dev or '-')[:24]:24} "
              f"{str(median(gen) or '-'):>7} {str(median(pp) or '-'):>8} {len(gen)+len(pp)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="JSONL to append (default bench/data/<host>-<os>.jsonl)")
    ap.add_argument("--origin", help="label of the data origin, e.g. win-ollama (default: hostname-os)")
    ap.add_argument("--origin-os", help="OS of the origin machine when harvesting another volume")
    ap.add_argument("--origin-host", help="hostname of the origin machine when harvesting another volume")
    ap.add_argument("--ollama-log", action="append", help="Ollama server log(s)")
    ap.add_argument("--models-dir", help="Ollama models dir (blob -> tag mapping)")
    ap.add_argument("--lmstudio-log", action="append")
    ap.add_argument("--strata-log", action="append")
    ap.add_argument("--run", action="append", help="Ollama model to measure live via /api/generate")
    ap.add_argument("--ctx", type=int, help="num_ctx for --run")
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--api", action="store_true", help="inventory via the Ollama HTTP API of --base")
    ap.add_argument("--json", action="store_true", help="print records instead of appending")
    ap.add_argument("--no-logs", action="store_true", help="skip log harvest")
    args = ap.parse_args()

    host = os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "host")
    origin = args.origin or f"{host}-{sys.platform}"
    models_dir = ollama_models_dir(args.models_dir)
    blobmap = blob_to_tag(models_dir)

    recs = []
    if not args.no_logs:
        ologs = ollama_log_paths(args.ollama_log)
        if ologs:
            recs += harvest_ollama_logs(ologs, blobmap, origin)
        recs += harvest_lmstudio_logs(lmstudio_log_paths(args.lmstudio_log), origin)
        recs += harvest_strata_logs(strata_log_paths(args.strata_log), origin)

    ollama = {}
    if args.api:
        try:
            ollama["version"] = http_json(f"{args.base}/api/version").get("version")
            tags = http_json(f"{args.base}/api/tags").get("models", [])
            ollama["models"] = [{"name": t["name"],
                                 "size_gb": round(t.get("size", 0) / 1e9, 1),
                                 "params": (t.get("details") or {}).get("parameter_size"),
                                 "quant": (t.get("details") or {}).get("quantization_level")}
                                for t in tags]
            for t in ollama["models"]:
                recs.append(dict(origin=origin, engine="ollama", model=t["name"],
                                 size_gb=t["size_gb"], params=t["params"], quant=t["quant"],
                                 source=f"api:tags:{args.base}", inventory_only=True))
        except Exception as e:
            ollama["error"] = str(e)

    for model in args.run or []:
        print(f"measuring {model} …", file=sys.stderr)
        out = api_bench(model, args.base, ctx=args.ctx)
        if out:
            out["device_hint"] = engine_device_hint()
            recs.append(dict(origin=origin, engine="ollama", model=model, quant=None,
                             source="api:generate", **out))

    report = dict(origin=origin, host=args.origin_host or host,
                  os=args.origin_os or os_name(), harvest_kernel=run("uname -r").strip(),
                  harvested_on=f"{host} {os_name()}",
                  cpu=cpu_model(), ram_gb=total_ram_gb(),
                  gpus=[{"name": n, "note": note} for n, note in list_gpus()],
                  ollama=ollama, collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        for r in recs:
            print(json.dumps(r, ensure_ascii=False))
        return

    out_path = args.out or os.path.join(DEFAULT_OUT_DIR, f"{re.sub(r'[^A-Za-z0-9_.-]', '_', origin)}.jsonl")
    added = append_jsonl(out_path, recs)
    sidecar = out_path.rsplit(".jsonl", 1)[0] + ".host.json"
    try:
        old = {}
        if os.path.exists(sidecar):
            old = json.load(open(sidecar))
        old.update(report)
        json.dump(old, open(sidecar, "w"), ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"! host sidecar: {e}", file=sys.stderr)

    print(f"origin={origin}  models_dir={models_dir}")
    print(f"gpus: " + "; ".join(n for n, _ in list_gpus()))
    print(f"log records: {len(recs)}  appended: {added} -> {out_path}")
    summarise(recs)


if __name__ == "__main__":
    main()
