# Judging a rival engine before installing it

Applies when the user asks "will engine X be faster / worth trying" for a model already running
under Ollama. Answer from the machine and from the engine's own source, then decide.

## 1. Prove what is actually installed

Manifests, not memory, not the model name:

```bash
find "$HOME/.ollama/models/manifests" -type f | sed 's|.*/manifests/||'
```

This is the cheap, accepted proof when the user says "we deleted that model" — if there is no
manifest for it, it is gone, and the remaining entries are the only real candidates. Pair it with
`scripts/gguf_arch.py` so the architecture of each survivor is on the table too.

## 2. Identify the architecture, then map it to engine support

The engine's "family" is the GGUF `general.architecture` string (e.g. `qwen35moe`), not the
brand or the repo name. To check support without installing anything, read the engine's source for
its architecture table instead of trusting the marketing list:

```bash
curl -s "https://api.github.com/repos/<owner>/<repo>/contents/<path>/families"   # family dirs
curl -s https://raw.githubusercontent.com/<owner>/<repo>/main/<path>/families/<fam>/src/lib.rs | grep -n -E '"[a-z0-9]+" =>|FAMILY_IDS'
```

A match means the model passes the kernel gate. For Magnitude the families live under
`inference/engine/families/` and each `src/lib.rs` maps literal architecture strings to
Dense/Routed variants.

## 3. Ask what the engine's headline feature does for THIS machine

- **Resident models get nothing from tiered streaming.** If weights fit in RAM/VRAM (check total
  RAM against the model size), the GPU/RAM/SSD tiering is dead code — only kernels and speculative
  decoding remain as sources of gain.
- **Speculative decoding needs a drafter that exists.** Check the model's own Hugging Face repo for
  a drafter/assistant repo before promising a gain; a drafter trained for a *different*
  architecture will not bind. Magnitude's order: drafter in the model repo → drafter of the
  matching recommended model → built-in MTP heads → none.
- **Multi-GPU splitting is usually not shipped.** Verify in the release notes, not in the roadmap or
  an open PR; a second GPU that cannot be bound is not an argument for installing.
- **An old discrete GPU can be a net loss** when the model exceeds its VRAM: streaming over PCIe
  (~15 GB/s on Gen3 x16) is slower than dual-channel DDR5 read bandwidth.

## 4. Bound the promise with bandwidth arithmetic

Decode on an iGPU is memory-bound. Estimate bytes read per token from active parameters and bit
width, then divide the observed tok/s back into an effective bandwidth figure:

```
bytes/token ≈ (active_params / total_params) * model_size_bytes      # MoE
observed_bw = bytes/token * tok/s
```

If `observed_bw` is already near the machine's real (not peak) DDR5 throughput, kernels alone
cannot buy much — say decode is capped at ~1.0-1.5x and point the expected gain at **prefill**,
which is compute-bound and where hand-tuned kernels actually pay.

## 5. Reporting rule

Never transfer the engine's published benchmarks to the user's chip: they are published on Macs,
RTX 5090/3090 and DGX Spark, and there are no rows for AMD iGPUs. If a number for their exact GPU
is missing, say so and offer the measurement instead of quoting a neighbouring device.
