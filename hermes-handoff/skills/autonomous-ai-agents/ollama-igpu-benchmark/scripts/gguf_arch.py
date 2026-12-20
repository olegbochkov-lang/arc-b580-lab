#!/usr/bin/env python3
"""Print the real architecture metadata of Ollama models (or a GGUF path).

Why: model names lie. A model branded by vendor A can be architecture ``qwen35moe``; an engine's
kernel support is keyed on that architecture string, not on the brand. This reads it from the file.

Usage:
    python gguf_arch.py                 # every model in the local Ollama store
    python gguf_arch.py ornith-1.5:35b  # one model
    python gguf_arch.py C:/path/to.gguf # a bare GGUF file

Pitfall this exists to avoid: vision models have TWO blobs (weights + CLIP projector). The first
blob in the modelfile is often the projector, whose architecture is ``clip``. Always take the blob
whose manifest media_type is the model layer, and skip anything reporting ``clip``.
"""
import glob
import json
import os
import struct
import sys

MANIFESTS = os.path.expanduser("~/.ollama/models/manifests")
BLOBS = os.path.expanduser("~/.ollama/models/blobs")
SCALAR = {0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4),
          5: ("<i", 4), 6: ("<f", 4), 7: ("<?", 1), 10: ("<Q", 8), 11: ("<q", 8),
          12: ("<d", 8)}
WANT = ("architecture", "general.name", "general.basename", "file_type", "block_count",
        "context_length", "expert_count", "expert_used_count", "expert_feed_forward_length",
        "embedding_length")

def read_meta(path):
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            return None
        struct.unpack("<I", f.read(4))          # version
        struct.unpack("<Q", f.read(8))          # tensor count
        n_kv = struct.unpack("<Q", f.read(8))[0]
        out = {}
        for _ in range(n_kv):
            klen = struct.unpack("<Q", f.read(8))[0]
            key = f.read(klen).decode("utf-8", "replace")
            vtype = struct.unpack("<I", f.read(4))[0]
            keep = any(w in key for w in WANT)
            if vtype == 8:                       # string: seek instead of reading huge tokenizers
                slen = struct.unpack("<Q", f.read(8))[0]
                if keep:
                    out[key] = f.read(slen).decode("utf-8", "replace")
                else:
                    f.seek(slen, 1)
            elif vtype == 9:                     # array: skip wholesale unless needed
                atype = struct.unpack("<I", f.read(4))[0]
                count = struct.unpack("<Q", f.read(8))[0]
                if atype == 8:
                    for _ in range(count):
                        slen = struct.unpack("<Q", f.read(8))[0]
                        f.seek(slen, 1)
                else:
                    f.seek(SCALAR[atype][1] * count, 1)
            elif vtype in SCALAR:
                fmt, size = SCALAR[vtype]
                value = struct.unpack(fmt, f.read(size))[0]
                if keep:
                    out[key] = value
            else:
                raise ValueError(f"unknown GGUF kv type {vtype} for {key}")
        return out

def model_layer(manifest_path):
    with open(manifest_path, encoding="utf-8") as f:
        layers = json.load(f).get("layers", [])
    for layer in layers:
        mt = layer.get("mediaType", "")
        if "model" in mt or mt.endswith("image.model"):
            digest = layer["digest"].replace(":", "-")
            return os.path.join(BLOBS, digest)
    return None

def report(label, blob):
    meta = read_meta(blob)
    if not meta:
        print(f"{label}: not a GGUF")
        return
    arch = meta.get("architecture", "?")
    if arch == "clip":
        print(f"{label}: projector blob, skipped")
        return
    name = meta.get("general.name", "?")
    bits = [f"arch={arch}", f"name={name}"]
    for k, v in meta.items():
        if k in ("architecture", "general.name"):
            continue
        bits.append(f"{k.split('.', 1)[-1]}={v}")
    print(f"{label}: " + " ".join(bits))

arg = sys.argv[1] if len(sys.argv) > 1 else None
if arg and os.path.isfile(arg) and not arg.endswith(".json"):
    report(arg, arg)
else:
    targets = []
    if arg:
        name, _, tag = arg.partition(":")
        targets = glob.glob(os.path.join(MANIFESTS, "*", "*", name, tag or "latest"))
        if not targets:
            targets = glob.glob(os.path.join(MANIFESTS, "**", name, tag or "latest"), recursive=True)
        if not targets:
            sys.exit(f"no manifest for {arg}")
    else:
        targets = sorted(glob.glob(os.path.join(MANIFESTS, "**", "*"), recursive=True))
        targets = [t for t in targets if os.path.isfile(t)]
    for mf in targets:
        rel = os.path.relpath(mf, MANIFESTS).replace(os.sep, "/")
        label = "/".join(rel.split("/")[-2:])
        blob = model_layer(mf)
        if blob and os.path.exists(blob):
            report(label, blob)
        else:
            print(f"{label}: model blob not found")
