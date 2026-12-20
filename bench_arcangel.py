#!/usr/bin/env python3
"""Замер ArcAngel по методике arc-b580-lab/README.md §3:
короткий промпт (A), 256 токенов, temperature 0, 3 прогона, медиана.
Стриминг: TTFT по первому дельту, скорость по usage.completion_tokens,
плюс перекрёстная проверка по серверному /stats (gen_tok_s последнего запроса).
"""
import json, sys, time, urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8082"
MODEL = sys.argv[2] if len(sys.argv) > 2 else "qwen4-35b-a3b"
NTOK = int(sys.argv[3]) if len(sys.argv) > 3 else 256
RUNS = int(sys.argv[4]) if len(sys.argv) > 4 else 3

PROMPT_A = "Write a Python function that reverses a linked list, iteratively."


def stats():
    try:
        with urllib.request.urlopen(BASE + "/stats", timeout=20) as r:
            d = json.load(r)
        last = d.get("last") or {}
        return last.get("gen_tok_s"), last.get("spec_accepted"), last.get("spec_drafted")
    except Exception:
        return None, None, None


def one_run(tag):
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": PROMPT_A}],
        "max_tokens": NTOK,
        "temperature": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }).encode()
    req = urllib.request.Request(BASE + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    t_first = None
    usage = None
    with urllib.request.urlopen(req, timeout=900) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            for ch in obj.get("choices") or []:
                d = ch.get("delta") or {}
                if (d.get("content") or d.get("reasoning_content")) and t_first is None:
                    t_first = time.time()
    t_end = time.time()
    ctok = (usage or {}).get("completion_tokens", 0)
    ptok = (usage or {}).get("prompt_tokens", 0)
    ttft = (t_first - t0) * 1000 if t_first else 0
    gen = (ctok - 1) / (t_end - t_first) if ctok > 1 and t_first and t_end > t_first else 0
    srv, acc, drf = stats()
    print(f"  {tag}: {ctok} ток, prompt {ptok}, TTFT {ttft:.0f} ms, "
          f"клиент {gen:.1f} tok/s, сервер {srv} tok/s, спекулятивно {acc}/{drf}", flush=True)
    return gen, ttft, ctok, ptok, srv


print(f"== {BASE} / {MODEL} / {NTOK} токенов, {RUNS} прогона ==", flush=True)
res = [one_run(f"прогон {i+1}") for i in range(RUNS)]
gens = sorted(r[0] for r in res)
srv = sorted(r[4] for r in res if isinstance(r[4], (int, float)))
print(json.dumps({
    "model": MODEL,
    "gen_tok_s_median_client": round(gens[len(gens) // 2], 2),
    "gen_tok_s_median_server": round(srv[len(srv) // 2], 2) if srv else None,
    "all_client": [round(g, 2) for g in gens],
    "ttft_ms_median": round(sorted(r[1] for r in res)[len(res) // 2]),
    "completion_tokens": res[0][2],
    "prompt_tokens": res[0][3],
}, ensure_ascii=False))
