#!/usr/bin/env python3
"""Measure an Ollama endpoint: decode, prefill at 2.3k/8.3k/33k, needle recall, tool call.

Prints one JSON line per stage and appends to $BENCH_OUT (default ./bench_results.jsonl).

    OLLAMA_HOST=http://192.168.10.190:11434 python3 bench_ollama.py gpt-oss:20b
    OLLAMA_HOST=... python3 bench_ollama.py qwen3.5:35b --skip-long
    OLLAMA_HOST=... python3 bench_ollama.py qwen3.5:35b --only needle --needle-tokens 8300
    OLLAMA_HOST=... python3 bench_ollama.py gpt-oss:20b --unload

Notes baked in: /api/ps is GET-only; prefill is only quoted from >=2k prompts; thinking
models put text in `thinking`, so the answer budget is generous by default.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OUT = os.environ.get("BENCH_OUT", "bench_results.jsonl")
FILLER = "Осенний лес шумит и пахнет сырой листвой. "


def call(path, payload=None, timeout=900):
    url = HOST + path
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
            method="POST",
        )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), time.time() - t0
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode("utf-8", "replace"), "status": e.code}, time.time() - t0
    except Exception as e:  # noqa: BLE001 - connection drops are data here too
        return {"error": repr(e)}, time.time() - t0


def ps():
    body, _ = call("/api/ps", timeout=20)
    return [
        {
            "name": m.get("name"),
            "size_vram_gb": round((m.get("size_vram") or 0) / 1e9, 2),
            "context_length": m.get("context_length"),
            "expires_at": m.get("expires_at"),
        }
        for m in body.get("models", [])
    ]


def row(tag, model, body, wall):
    def sec(key):
        return (body.get(key) or 0) / 1e9

    n_prompt = body.get("prompt_eval_count") or 0
    cached = body.get("prompt_eval_cached_count") or 0
    n_eval = body.get("eval_count") or 0
    t_prompt, t_eval = sec("prompt_eval_duration"), sec("eval_duration")
    fresh = n_prompt - cached
    return {
        "tag": tag,
        "model": model,
        "wall_s": round(wall, 1),
        "load_s": round(sec("load_duration"), 1),
        "prompt_tokens": n_prompt,
        "prompt_cached": cached,
        "decode_tokens": n_eval,
        "decode_tok_s": round(n_eval / t_eval, 2) if t_eval else None,
        # cache hits inflate this; use the fresh-token rate when cached > 0
        "prefill_tok_s": round(fresh / t_prompt, 1) if t_prompt and fresh > 0 else None,
        "prefill_s": round(t_prompt, 1),
        "thinking_chars": len(body.get("thinking") or ""),
        "answer": (body.get("response") or "")[:300],
        "done_reason": body.get("done_reason"),
        "error": body.get("error"),
    }


def generate(model, prompt, num_predict, tag, temperature=0.7, think=None):
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "20m",
        "options": {"num_predict": num_predict, "temperature": temperature},
    }
    if think is not None:
        payload["think"] = think
    body, wall = call("/api/generate", payload)
    return row(tag, model, body, wall)


def tool_probe(model):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "What is the weather in Berlin? Use the tool."}],
        "tools": [{
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Current weather for a city",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
            },
        }],
        "tool_choice": "auto",
        "max_tokens": 400,
        "stream": False,
    }
    body, wall = call("/v1/chat/completions", payload)
    msg = ((body.get("choices") or [{}])[0].get("message") or {})
    return {
        "tag": "tools",
        "model": model,
        "wall_s": round(wall, 1),
        "tool_calls": msg.get("tool_calls"),
        "content": (msg.get("content") or "")[:200],
        "usage": body.get("usage"),
        "error": body.get("error"),
    }


def filler_tokens(target):
    """Repeat the filler until the prompt is roughly `target` tokens (Russian ~15 tok/repeat)."""
    return max(1, int(target / 15))


def emit(rows):
    with open(OUT, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            print(json.dumps(r, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--only", choices=["all", "short", "long", "needle", "tools"], default="all")
    ap.add_argument("--skip-long", action="store_true")
    ap.add_argument("--needle-tokens", type=int, default=8300)
    ap.add_argument("--needle-code", default="7419")
    ap.add_argument("--think", choices=["on", "off"], default=None)
    ap.add_argument("--unload", action="store_true", help="unload the model and exit")
    args = ap.parse_args()

    if args.unload:
        body, _ = call("/api/generate", {"model": args.model, "prompt": "", "keep_alive": 0})
        print(json.dumps({"unloaded": args.model, "error": body.get("error")}, ensure_ascii=False))
        print(json.dumps({"ps": ps()}, ensure_ascii=False))
        return

    think = None if args.think is None else (args.think == "on")
    rows = []

    if args.only in ("all", "short"):
        # first call pays the load; it is reported separately in load_s
        rows.append(generate(args.model, "Explain briefly how a heat pump works.", 130, "decode", think=think))
        rows.append({"tag": "ps", "model": args.model, "ps": ps()})

    if args.only in ("all", "long") and not args.skip_long:
        for target in (2300, 8300, 33000):
            prompt = FILLER * filler_tokens(target) + "\n\nSummarise the text above in one sentence."
            rows.append(generate(args.model, prompt, 60, "prefill_%dk" % (target // 1000), think=think))
            emit(rows[-1:])
        rows.append({"tag": "ps_after_long", "model": args.model, "ps": ps()})

    if args.only in ("all", "needle"):
        text = FILLER * filler_tokens(args.needle_tokens)
        mid = len(text) // 2
        secret = "KEDR-" + args.needle_code
        prompt = (text[:mid] + " IMPORTANT, remember: the code word is " + secret + ". " + text[mid:]
                  + "\n\nFrom the text above, name the code word. Answer with the word only.")
        rows.append(generate(args.model, prompt, 700, "needle_%dk" % (args.needle_tokens // 1000),
                             temperature=0.0, think=think))

    if args.only in ("all", "tools"):
        rows.append(tool_probe(args.model))

    emit(rows)


if __name__ == "__main__":
    sys.exit(main())
