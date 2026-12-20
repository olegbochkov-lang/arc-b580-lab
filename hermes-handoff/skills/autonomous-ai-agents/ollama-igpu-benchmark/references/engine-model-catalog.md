# What a vendor engine can run, and how big — without downloading it

Answers "which other models does this engine support, and which of them fit this machine?" from
the engine's own metadata. A wrong guess costs 10-60 GB of download and an hour of placement.

## 1. Ask the control package, not the README

- `strata.cmd --help` exposes `models`, `install`, `split-engine`, `components`, `update`;
  installed pack data sits under `%LOCALAPPDATA%\Strata\Strata-data\packs`.
- The control package's `setup.py --help` enumerates the model families it can install (one slug
  per family). Grep that file for family names before hunting the docs tree — `docs/` often has no
  model list at all.
- `grep -aoiE 'qwen[0-9a-z_.-]*|gemma|glm|inkling|ornith|hy4|swift|coder' <engine>.exe` gives the
  arch/tensor names the binary really knows; a family absent from the binary cannot be loaded no
  matter what the feed advertises.

## 2. Read the fit modules for footprints

The control package carries per-family fit logic as importable modules
(`strata_control/inkling_fit.py`, `strata_control/hy4_fit.py`, one per family). They hold the
numbers the installer uses to decide whether a build fits:

| Symbol | Meaning |
|---|---|
| `ORDER`, `STRATA_ORDER`, `GGUF_ORDER` | quant/size ladder, cheapest first |
| `BUILDS[<name>]['footprint_gb']`, `BUILD_ABOUT` | RAM+VRAM footprint per build |
| `MAX_CONTEXT`, `DEFAULT_CONTEXT`, `CONTEXTS` | context menu and its ceiling |
| `VRAM_DRIVER_GB`, `VRAM_SAFETY_GB`, `KV_CARD_HEADROOM_GB` | what to reserve before the model |
| `VRAM_HYBRID_WORKSPACE_GB` | extra VRAM a host-RAM-expert hybrid needs |
| `VISION_GB`, `SLOT_BACKENDS_FULL_CTX`, `DEFAULT_PARALLEL` | multimodal / per-slot backend / slots |
| `IGPU_SQ10_ARCHS`, `BIG_UMA_ARCHS`, `Q8_DENSE_SMS` | arch allow-lists per path |

Print them with the bundle's own interpreter from a scratch `.py` file (an inline `python -c`
risks the approval gate): `import strata_control.<family>_fit as f` then dump `f.ORDER` and
`{k: v['footprint_gb'] for k, v in f.BUILDS.items()}`. Quote those footprints as vendor
numbers, never as measured ones.

## 3. Fit rules the modules encode

- A build fits a card when `footprint_gb` ≤ free VRAM − (`VRAM_DRIVER_GB` + `VRAM_SAFETY_GB`);
  a hybrid that keeps experts in host RAM additionally needs `VRAM_HYBRID_WORKSPACE_GB`.
- The KV cache is sized after the model loads, so the context that fits is whatever survives
  that reserve — see the engine's own refusal (`its conversation memory needs X GiB and only Y
  GiB is free`) for the real ceiling instead of trusting `MAX_CONTEXT`.
- An arch allow-list per *path* is not per-family support: a family can list `gfx1150` under
  `IGPU_SQ10_ARCHS` while its dense path needs one of `Q8_DENSE_SMS`. Confirm with that family's
  device probe or the engine's own `--help`, not with the table.

## 4. Families and footprints observed on this box's feed

Vendor numbers, not benchmarks. Sizes are RAM+VRAM footprint per build.

| Family | Builds | Note |
|---|---|---|
| Qwen3.6-35B-A3B (`qwen35moe`) | UD-Q4_K_XL 32 · UD-Q6_K_XL 44 · Q8_0 52 | the one measured here; needs the MTP block present |
| Ornith-1.5-35B-A3B | Q4_K_M 21.7 · Q5_K_M 25.3 · Q6_K 29.2 | same arch family as Qwen3.6, so the same engine/flags apply |
| Inkling-2-Mini 26.4B-A3.4B | SQ-10 10.5 · SQ-15 14.3 · SQ-20 19.4 · UD-Q4_K_XL 17.6 | vision, DFlash2 drafter, 1-64 slots, contexts up to 262k |
| Hy4-Flash 220B-A12B | SQ-64 61.8 · SQ-96 89 · SQ-128 113 | 12B active; needs RAM+SSD streaming on a 64 GB box |
| Swift 1.5 / Coder / Gyro / NVFP4 | 38-114 GB | the same large model in different wrappers |

## 5. Reporting

Order candidates by fit first (footprint against free RAM/VRAM), then by active parameters, then
say plainly which figures you verified by running and which are vendor estimates. Each family may
ship as its own engine component, so a working run on one family proves nothing about the next;
state that before recommending the download.
