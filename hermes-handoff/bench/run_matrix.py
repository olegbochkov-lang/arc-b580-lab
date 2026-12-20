#!/usr/bin/env python3
"""Run the same two-prompt measurement across several engine stands and append JSONL.

A "stand" is one engine pinned to one accelerator, e.g.
  ollama-arc|http://127.0.0.1:11436|Intel Arc B580
  ollama-igpu|http://127.0.0.1:11437|Radeon 890M
  lcpp-sycl|podman ghcr.io/ggml-org/llama.cpp:full-intel|Intel Arc B580

Every stand gets the same short prompt and the same ~2k-token prompt, `num_predict` fixed,
`keep_alive` set so the model stays resident between the two, and the model is unloaded at the
end of its stand so the next engine starts on a free accelerator.

Usage
  python3 run_matrix.py --out data/bazzite-linux.jsonl \
      --stand "ollama-arc|http://127.0.0.1:11436|Intel Arc B580" \
      --stand "ollama-igpu|http://127.0.0.1:11437|Radeon 890M" \
      --model gemma4:12b-it-qat --model ornith-1.5:35b --ctx 8192
  # llama.cpp through a container (llama-bench, pp512/tg128, 3 reps):
  python3 run_matrix.py --out data/bazzite-linux.jsonl --llamabench \
      --stand "lcpp-sycl|ghcr.io/ggml-org/llama.cpp:full-intel|Intel Arc B580" \
      --gguf gemma4=/home/oleg/.ollama/models/blobs/sha256-xxxx
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

FILLER = "Осенний лес шумит и пахнет сырой листвой. " * 130
SHORT = "Перечисли три преимущества локальных моделей в двух словах."
LONG = FILLER + "\n\nКратко: о чём этот текст?"
# Промпт с низкой предсказуемостью: код модель не может «угадать» драфтером, поэтому decode
# получается честным (на списках MTP-драфтер завышает в 2-4 раза).
CODE_PROMPT = (
    "Напиши на Python класс LRUCache(capacity) с методами get(key) и put(key, value), "
    "двусвязным списком и словарём, с обработкой отсутствующих ключей. "
    "Добавь три коротких unit-теста в конце и комментарии к нетривиальным местам."
)
PROMPTS = {"list": "Напиши подробный список из 25 пунктов о том, как ухаживать за комнатными растениями зимой. Каждый пункт — одно предложение.",
           "code": CODE_PROMPT}


def http(url, payload=None, timeout=1800):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def measure_ollama(base, model, ctx, gen_tokens, think_off, prompt_kind="list", num_gpu=None):
    out = {"source": "api:generate", "model": model, "ctx": ctx, "prompt_kind": prompt_kind}
    long_prompt = PROMPTS.get(prompt_kind, PROMPTS["list"])
    for label, prompt in (("short", SHORT), ("long", long_prompt)):
        opts = {"num_predict": gen_tokens, "temperature": 0, "num_ctx": ctx}
        if num_gpu is not None:
            opts["num_gpu"] = num_gpu   # 1080 8 ГБ: 14 — оптимум, 99 — своп в RAM
        out["num_gpu"] = num_gpu
        body = {"model": model, "prompt": prompt, "stream": False,
                "keep_alive": "15m", "options": opts}
        if think_off:
            body["think"] = False
        r = http(f"{base}/api/generate", body)
        ec, ed = r.get("eval_count", 0), (r.get("eval_duration") or 1) / 1e9
        pc, pd = r.get("prompt_eval_count", 0), (r.get("prompt_eval_duration") or 1) / 1e9
        out[f"load_s_{label}"] = round((r.get("load_duration") or 0) / 1e9, 1)
        if label == "short":
            out["gen_tok_s"] = round(ec / ed, 1) if ec else None
            out["gen_tokens_short"] = ec
        else:
            out["pp_tok_s"] = round(pc / pd, 1) if pc else None
            out["pp_tokens"] = pc
            out["gen_tok_s_long"] = round(ec / ed, 1) if ec else None
            out["gen_tokens"] = ec
    try:
        for m in http(f"{base}/api/ps").get("models", []):
            if m.get("name", "").split(":")[0] == model.split(":")[0]:
                out["size_gb"] = round(m.get("size", 0) / 1e9, 1)
                out["vram_gb"] = round(m.get("size_vram", 0) / 1e9, 1)
                out["runtime_ctx"] = m.get("context_length")
        http(f"{base}/api/generate", {"model": model, "keep_alive": 0}, timeout=120)
    except Exception as e:  # noqa: BLE001
        out["ps_error"] = str(e)
    return out


def measure_llamabench(image, gguf, ngl, ncmoe, reps, extra, dev=None):
    real = os.path.realpath(gguf)          # symlinks into ~/.ollama must be resolved
    mdir = os.path.dirname(real)
    cmd = ["podman", "run", "--rm", "--device", "/dev/dri",
           "-v", f"{mdir}:/models:ro,z",     # :z — иначе SELinux даёт Permission denied
           "--entrypoint", "/app/llama-bench", image,
           "-m", f"/models/{os.path.basename(real)}",
           "-p", "512", "-n", "128", "-r", str(reps), "-ngl", str(ngl)]
    if ncmoe:
        cmd += ["-ncmoe", str(ncmoe)]
    if dev:
        cmd += ["-dev", dev]
    cmd += extra
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    txt = p.stdout + p.stderr
    row = {"source": "llama-bench", "raw_tail": txt.strip().splitlines()[-2:]}
    for line in txt.splitlines():
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.split("|")]
        try:
            i = next(i for i, c in enumerate(cells) if re.fullmatch(r"(pp|tg)\d+", c))
        except StopIteration:
            continue
        try:
            val = float(cells[i + 1].split("±")[0])
        except (ValueError, IndexError):
            continue
        row["pp_tok_s" if cells[i].startswith("pp") else "gen_tok_s"] = val
        row["backend"] = cells[i - 2] if i >= 2 else None
        row["test"] = cells[i]
    if "gen_tok_s" not in row and "pp_tok_s" not in row:
        row["error"] = txt.strip().splitlines()[-6:]
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--stand", action="append", required=True,
                    help="label|url_or_image|device description")
    ap.add_argument("--model", action="append", default=[])
    ap.add_argument("--gguf", action="append", default=[], help="label=/path.gguf (llama-bench mode)")
    ap.add_argument("--llamabench", action="store_true")
    ap.add_argument("--ctx", type=int, default=8192)
    ap.add_argument("--gen-tokens", type=int, default=180)
    ap.add_argument("--no-think", action="store_true", default=True)
    ap.add_argument("--ngl", type=int, default=99)
    ap.add_argument("--ncmoe", type=int, default=0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--dev", help="llama-bench -dev value, e.g. Vulkan1")
    ap.add_argument("--prompt", default="list", choices=["list", "code"], help="long prompt kind")
    ap.add_argument("--num-gpu", type=int, help="Ollama options.num_gpu (1080: 14 — оптимум)")
    ap.add_argument("--extra", nargs="*", default=[])
    args = ap.parse_args()

    out_path = args.out
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    added = 0
    with open(out_path, "a") as fh:
        for spec in args.stand:
            label, target, device = [s.strip() for s in spec.split("|", 2)]
            if args.llamabench:
                for item in args.gguf:
                    name, path = item.split("=", 1)
                    print(f"[{label}] {name} …", flush=True)
                    res = measure_llamabench(target, path, args.ngl, args.ncmoe, args.reps, args.extra, args.dev)
                    rec = dict(origin=os.path.basename(out_path).split(".")[0], engine=label,
                               model=name, gguf=path, device=device,
                               ngl=args.ngl, ncmoe=args.ncmoe or None,
                               collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               **res)
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
                    added += 1
            else:
                for model in args.model:
                    print(f"[{label}] {model} …", flush=True)
                    try:
                        res = measure_ollama(target, model, args.ctx, args.gen_tokens, args.no_think, args.prompt, args.num_gpu)
                    except Exception as e:  # noqa: BLE001
                        res = {"error": str(e)}
                    rec = dict(origin=os.path.basename(out_path).split(".")[0], engine=label,
                               device=device, collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               **res)
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
                    added += 1
                    print("   ", {k: rec.get(k) for k in ("gen_tok_s", "pp_tok_s", "gen_tokens", "vram_gb")}, flush=True)
    print(f"appended {added} records -> {out_path}")


if __name__ == "__main__":
    main()
