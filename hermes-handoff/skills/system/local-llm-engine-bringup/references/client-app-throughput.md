# Throughput the client app actually gets (and "would model B be faster there?")

Two question shapes, one procedure: *"check generation speed in the open project
window"* and *"would <other model> be faster in that app?"*. Neither is answered
from the GUI, and neither needs a new load: both clients and engines keep their own
timings of requests that already ran.

## 1. Client side: OpenCode Desktop's message store

The renderer shows no tok/s. The app ships a headless `opencode-cli serve --service`
process that owns the port and an SQLite store:

- DB: `~/.local/share/opencode/opencode.db`, table `session_message`
  (`type`, `seq`, `data` JSON), `session_part` for the parts, `session_v2` for the
  session row (`model` = `{"id":"qwen36","providerID":"strata"}`, running token
  totals), `project` for the open window (`worktree`, `time_active`).
- `sqlite3` CLI may be absent; `python3` stdlib `sqlite3` is always there. Do not
  install anything for this.

Which session is on screen: newest `project.time_active`, then
`select id,title,model,time_updated from session_v2 where project_id=? order by time_updated desc`.

Per-request timings live in the assistant message JSON:

```json
"time": {"created":…, "firstToken":…, "streamed":…, "completed":…},
"tokens": {"input": 12767, "output": 129, "reasoning": 29,
           "cache": {"read": 4096, "write": 0}},
"finish": "tool-calls"
```

```python
import sqlite3, json, statistics
con = sqlite3.connect('/home/<user>/.local/share/opencode/opencode.db')
con.row_factory = sqlite3.Row
rows = con.execute("select seq,data from session_message "
                   "where session_id=? and type='assistant' order by seq", (sid,))
vals = []
for r in rows:
    d = json.loads(r['data']); t = d.get('time') or {}; tk = d.get('tokens') or {}
    if not tk.get('output') or not t.get('streamed') or not t.get('firstToken'):
        continue                       # still streaming, or no numbers
    gen = (t['streamed'] - t['firstToken']) / 1000
    if gen <= 3: continue              # compaction / suspended tab, not decode
    vals.append((tk['output'] + (tk.get('reasoning') or 0)) / gen)
print(len(vals), statistics.median(vals), max(vals))
```

Rules that keep this honest:
- `tokens.output` excludes `tokens.reasoning`; a thinking model generates both, so the
  divisor is `output + reasoning` or the speed reads high.
- `TTFT = firstToken - created` is prefill of the whole harness prompt, not decode.
  Quote it separately; it is what makes a fast model feel slow.
- Guard `gen > 3 s` and inspect outliers: a message whose `completed - created` spans
  many minutes is a suspended tab or a stalled request, not a 0.1 tok/s model.
- `type='compaction'` rows are summaries, not decode — filter them out.
- The newest assistant row that has `time.firstToken` but no `time.streamed` is the turn
  running right now: report it as in flight with its TTFT so far, never inside the median.
- Report a median over many requests plus one small table, not a single number.

## 2. Engine side for the very same requests

Strata under a `systemd-run --user --unit=<name>` transient unit — its log is the journal,
not a file:

```sh
journalctl --user -u strata-qwen36 --since '2 hours ago' --no-pager \
  | grep -E 'reading the prompt|thinking:|answering:|done:'
```

- `reading the prompt: 6,990 of 6,990 tokens, 36 s so far` → prefill ≈ 190 tok/s.
- `thinking: 20 of budget 6144 … 23.5 tok/s` → live decode while reasoning.
- `done: 159 tokens in 42 s (24.3 tok/s)` → decode for that request.

LM Studio (llama.cpp backend) keeps per-request `print_timing` lines in
`~/.lmstudio/server-logs/<YYYY-MM>/<YYYY-MM-DD>.1.log`:

- `eval time = 27828.26 ms / 650 tokens (42.88 ms per token, 23.32 tokens per second)` → decode
- `prompt eval time = 9367.21 ms / 2201 tokens (…, 234.97 tokens per second)` → prefill
- `load_model: initializing, n_slots = 4, n_ctx_slot = 8192` and
  `n_gpu_layers already set by user to 34` → the conditions those numbers were taken at.

Old logs are a legitimate measurement source: they are the same machine, the same card,
the same weights. Say which date/ctx they came from.

## 3. Weights deleted ≠ measurements lost

A model dir can be emptied while its identity survives:

- `~/.lmstudio/hub/models/<owner>/<name>/model.yaml` — `paramsStrings` (e.g. `40B`),
  `minMemoryUsageBytes` (24.2e9 for a 40B Q4_K_M), `contextLengths`, `reasoning`,
  `trainedForToolUse`; `README.md` names active params ("40B total, ~2.5B active").
- `find / -maxdepth 8 -iname '*<name>*'` and `du -sh ~/.lmstudio/models/*` before
  telling the user the model is gone; the GGUF may live only under the hub cache.
- Artifact size for a re-download: `curl -sIL 'https://huggingface.co/<repo>/resolve/main/<file>.gguf' | grep -i x-linked-size`
  (the HF `/api/models/<repo>` `siblings` list carries names but no sizes). Pair it
  with `df -h` before promising a download.

## 4. Making the comparison fair

- **One resident engine at a time.** On an 8 GB card a 40B Q4 hybrid and a 35B Q4
  hybrid cannot coexist; whichever is already loaded keeps the VRAM the next one
  must use. Check `nvidia-smi --query-gpu=memory.used --format=csv` and stop the
  serving unit before starting the other. LM Studio's server needs the app running
  (`lms server start` talks to it); the app's own desktop window may be broken on
  Linux while the CLI server works.
- **Same context as the app uses.** A 32k/kv-int8 run is not comparable to a
  `n_ctx_slot = 8192` run; note both.
- **Same prompt length, not just the same ctx setting.** Decode drops as the prompt grows on
  identical flags: a Qwen3.6/Strata config read 54 tok/s on a 3.5-4K prompt and a 22.8 tok/s
  median on the 8-15k prompts OpenCode sends. Comparing a benchmark number with an in-app one
  is what turned "flint is ~1.4x slower" into a wrong "roughly parity" verdict — re-run both
  models at the app's prompt length, or judge only from that app's own stored requests.
- **Quote decode from >=300 generated tokens.** Measured on one flint Q4_K_M/Q4 run:
  29.8 tok/s on a 30-token answer vs 23.3 tok/s on 650-token answers, same engine and
  card — short completions flatter decode by ~25 %.
- Separate the three numbers: prefill tok/s, decode tok/s, TTFT. Two models with the
  same decode but different prefill feel completely different in an agent loop that
  resends 8-15k tokens per turn.

Measured anchor, GTX 1080 8 GB, Linux, same box:

- Qwen3.6-35B-A3B UD-Q4_K_XL on Strata, ctx 32768 / kv int8, served to OpenCode with 8-15k
  prompts → decode median 22.8 tok/s over 68 requests (max 32), prefill ~175 tok/s, TTFT
  0.3-60 s (a fresh turn after auto-compaction spent 70 s before its first token).
- The same engine and config on 3.5-4K prompts → 54 tok/s decode, 256 prefill. Same weights,
  same flags: the 2x gap is prompt length, not a regression.
- Flint Q4_K_M on LM Studio, ctx 8k, 34 layers on GPU, 30-750-token answers → decode
  23.3-29.8, prefill 235-275; in Ollama 39.9 / 129 on the same 3.5-4K prompt.

So at equal prompt length Strata+Qwen (54 / 256) beats flint (38-40 / 104-129): flint is the
slower option, not the upgrade. Never pitch a swap to it as a speed win, and never set numbers
from different prompt lengths against each other — that comparison is how the opposite
conclusion gets reported.
