# Sharing one set of weights between runtimes (dedupe in place)

Use when the user asks "can I delete one copy of this model?", disk is tight, or an engine
downloaded its own GGUF that looks identical to the Ollama blob. Two runtimes each keeping a
22 GB copy of the same quant is the normal failure of "one model for all agents".

## 1. Find every copy before touching anything

```bash
curl -s http://127.0.0.1:11434/api/tags          # names + sizes Ollama knows
ls -lh ~/.ollama/models/blobs/                    # content-addressed weights
ls -lh ~/Documents/<Engine>/Models/*/             # engine's own model dir
```

Ollama name → blob: read the manifest (`~/.ollama/models/manifests*/…/<name>/<tag>`), take the
largest `layers[]` entry with a `…model` mediaType — its `digest` names the `sha256-…` blob.
Also check `%LOCALAPPDATA%\<Engine>`, the HF cache, and LM Studio. Do NOT start a recursive
`find /c/Users -size +2G`: it times out on this profile; list the known model roots instead.

## 2. Prove byte-identity cheaply, then fully

Never delete a copy on "same filename" — MTP and base repos ship identical names for
different files. Ladder, cheapest first:

```bash
stat -c '%s %n' "$A" "$B"                       # exact size match, first gate
sz=$(stat -c %s "$A")
cmp -n 8388608 "$A" "$B" && echo HEAD_IDENTICAL
cmp -i $((sz-8388608)) "$A" "$B" && echo TAIL_IDENTICAL
dd if="$A" bs=1M skip=11000 count=8 2>/dev/null | cmp - <(dd if="$B" bs=1M skip=11000 count=8 2>/dev/null)
sha256sum "$A" "$B"                              # the verdict
```

A 22.8 GB pair hashes in ~4m20s — give the call `timeout=300`+ or run it in background; the
sampled head/tail/middle check already catches wrong-quant/wrong-repo in seconds, so use it to
decide whether the full hash is worth it. Identical hashes = safe to collapse. Different
hashes = two genuinely different artifacts: report the difference and let the user pick, do not
link them.

## 3. Collapse to one inode

```bash
rm -f "$B" && ln "$A" "$B"                       # same volume only, no admin
stat -c '%h %i %s %n' "$A" "$B"                  # link count 2, same inode
```

- **Keep both names.** Removing a name frees nothing; the bytes die only with the last link.
  `ollama rm <model>` deletes the blob name — the engine path then holds the only link, and the
  model can be re-registered with a Modelfile `FROM <path>`.
- Never hardlink a file either side will truncate or rewrite (a re-download onto the same path,
  a rebuild-in-place) — a write through one name is a write to both.
- Verify after the swap by reading through each path (tail bytes, GGUF magic `head -c 16 | od -c`)
  and by one real request (`curl -s 127.0.0.1:11434/api/tags` still lists the model at full size).

## 4. Report disk honestly

`df -h /c` before/after is the only real number. `du -sh` on either directory still prints the
full 22 GB because it walks blocks per path — summing `du` and calling it wasted space is wrong,
and a future `du` pass will make the dedupe look undone. State which path is canonical and what
breaks if it is deleted.

## 5. Repoint engine profiles after any path change

Engine profiles hold absolute model paths and an engine-version `cwd`:

```bash
grep -l "Strata-models" ~/Strata/*.json           # stale roots left by an old layout
```

Rewrite them with Python `json`, building the path as an ordinary string or `os.path.join`/forward
slashes: a raw string carrying doubled backslashes (`r"C:\\Users\\…"`) written through
`json.dump` lands as `C:\\\\Users\\\\…` and the engine silently fails to open the file. Verify by
round-trip — load the JSON, `os.path.exists(d["args"][index_of_gguf])` must be `True`. The desktop
app / launcher can hold the same stale path separately from the profile; check it too.

## 6. One file on disk is not one model in RAM

Hardlinks save disk only. Each server still maps and loads the whole file, so with weights above
VRAM the two runtimes must not be resident together (see the residency section of SKILL.md). Say
this explicitly: "both can use it, one at a time".
