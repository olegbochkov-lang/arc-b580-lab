# Pulling a multi-GB model file over a flaky link

Applies to any 10-150 GB GGUF/blob fetch: Hugging Face, an HF mirror, the Ollama registry, a vendor CDN.

## Know the file's size and hash before you start

```sh
curl -s "https://huggingface.co/api/models/<user>/<repo>/tree/main/<subdir>" | \
  python3 -c 'import sys,json;[print(f["path"], f["size"], (f.get("lfs") or {}).get("oid","")[:16]) for f in json.load(sys.stdin)]'
```

`lfs.oid` is the file's sha256. Verify the finished download with `sha256sum <file> | cut -c1-16` against
it. A sharded GGUF has one oid per shard; verify each shard separately.

## Signals that the file is fake-complete

- Right size, wrong hash.
- The first 64 KB match the source but several distant offsets hash identically (`de2f2560…` at 4 GB,
  8 GB and 16 GB = holes). A `pwrite`-into-one-file parallel downloader, or a `-C -` resume through a
  mirror that ignores `Range`, produces exactly this.
- `curl -O` (and `curl -sSL -o`) still exit 0 on a 404 body or a truncated stream — check bytes.

## Pattern that survives throttling

Sequential fixed-size range chunks, each verified by length before it is appended, retries from the
position actually reached, and a stall watchdog so one dead connection does not eat the whole budget:

```sh
while [ "$have" -lt "$TOTAL" ]; do
  end=$(( have + SEG - 1 )); [ "$end" -ge "$TOTAL" ] && end=$(( TOTAL - 1 ))
  curl -sSL -r "$have-$end" --speed-limit 100000 --speed-time 20 --max-time 600 -o /tmp/seg.part "$URL"
  got=$(stat -c%s /tmp/seg.part 2>/dev/null || echo 0)
  [ "$got" -eq $(( end - have + 1 )) ] && { cat /tmp/seg.part >> "$F.part"; have=$(( end + 1 )); }
  rm -f /tmp/seg.part
done
```

- 128-256 MB chunks: small enough to retry cheaply, large enough to keep throughput.
- Keep the partial file separate (`<name>.part`) and rename only after the hash matches, so an aborted run
  never leaves a plausible-looking target file behind.
- Make the loop start from `stat -c%s` of the existing partial — a re-run must resume, not restart.
- `hf download` (the CLI) can sit at a few MB for many minutes; plain `curl -L` is more predictable.
- Mirror fallback: `https://hf-mirror.com/<same path>` frequently outlives a throttled `huggingface.co`.
  Mixing sources is safe only because the final hash is checked against the repo's own oid.

## Measure throughput over a chunk, not over seconds

A file written in 256 MB appends reports 0 MB/s in any window shorter than one chunk. Sample the size with
>= 120 s between reads, or sum `bytes_received` from the socket instead.

## Find the competition before blaming the source

```sh
ss -tnpi | awk '/ESTAB/{l=$0} /bytes_received:/{match($0,/bytes_received:[0-9]+/); v=substr($0,RSTART+15,RLENGTH-15); match(l,/users:\(\("[^"]+/); print v, substr(l,RSTART+9,RLENGTH-9)}' | sort -rn | head
cat /sys/class/net/<iface>/statistics/rx_bytes   # delta over N seconds = real inbound
journalctl --user -u <unit>.service --since -5min | grep -iE 'part|stalled|EOF'
```

What this catches in practice: a Steam client silently re-downloading a game, `ollama pull` running from
another shell, an earlier agent's downloader, or a browser streaming video. On a shared uplink 10-12 MB/s
of one consumer leaves a few hundred KB/s for the rest, and no amount of chunk tuning fixes that.

Docker/ollama note: killing the `ollama pull` client does **not** stop the server-side download — progress
continues in the daemon and part files keep growing. Stop it with `systemctl --user restart ollama-<unit>`
(which aborts any in-flight generation too). Ollama keeps `-partial` parts, so a later `pull` resumes
rather than restarting, but a killed-then-restarted pull can also restart from zero — check the partial
size before assuming progress is preserved.
