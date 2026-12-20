# PCIe link diagnosis (OCuLink / eGPU / docked card)

For the case where the card enumerates but the link traines below what both ends support, and every
"experts streamed from system RAM" plan pays for it.

## Read what trained, not what is possible

```sh
D=/sys/bus/pci/devices/0000:c5:00.0
cat $D/current_link_speed $D/current_link_width      # trained
cat $D/max_link_speed     $D/max_link_width          # capable
cat /sys/bus/pci/devices/0000:00:03.1/current_link_speed   # the upstream port
```

- The kernel's `… available PCIe bandwidth, limited by 8.0 GT/s PCIe x4 link at 0000:00:03.1 (capable of
  126.016 Gb/s with 8.0 GT/s PCIe x16 link)` line is computed from **capability** (port ∩ card), not from the
  trained link. Never quote it as proof the link runs at Gen3 — this is the easiest way to mis-diagnose a
  Gen1 link as healthy.
- `LnkSta: Speed 2.5GT/s (downgraded), Width x4 (downgraded)` on the endpoint is the trained state; the
  `(downgraded)` marker compares against that device's own `LnkCap`.
- `lspci -vv` hides capabilities from a non-root user (`Capabilities: <access denied>`), and
  `/sys/.../config` returns only the first 64 bytes — a user-space PCIe-capability decode dies reading
  the extended cap pointer.

## Retrain probe (root, not persistent)

Link Control 2 lives at `CAP_EXP+30` (bits 3:0 = target link speed: 1 = 2.5, 2 = 5.0, 3 = 8.0 GT/s);
Link Control at `CAP_EXP+10` with bit 5 (`0x0020`) = Retrain Link.

```sh
sudo lspci -vv -s 00:03.1 | grep -E 'LnkCap:|LnkCtl:|LnkSta:'
sudo setpci -s 00:03.1 CAP_EXP+30.w=3:000f      # ask for Gen3 on the port
sudo setpci -s c5:00.0 CAP_EXP+30.w=3:000f      # and on the endpoint — set BOTH
sudo setpci -s 00:03.1 CAP_EXP+10.w=0020:0020   # retrain
sleep 3; cat /sys/bus/pci/devices/0000:c5:00.0/current_link_speed
```

Read both registers back (`setpci -s <bdf> CAP_EXP+30.w`) to prove the write landed before interpreting
the result. Then repeat the whole sequence with `=2:000f` (Gen2).

| Result | Meaning / next step |
|---|---|
| Gen3 after the retrain | The port/BIOS was defaulting low; persist with a udev rule or the BIOS Gen setting |
| Gen2 trains, Gen3 does not | Physical margin — cable/adapter, replace the cable |
| Nothing above 2.5 GT/s even at TLS=2 | Cable, connector or the dock's adapter board (a mining riser often cannot do Gen3) — **only a verdict once the vendor driver has initialised the card**, see below |
| Link fine but the device vanished | Enumeration problem: power sequencing / BIOS slot — see SKILL.md step 1 |

## Run the probe only after the vendor driver is loaded

On a boot where the card is driven by `nouveau` / the generic VGA driver (or in the first moments after
the NVIDIA driver starts), the link can sit at 2.5 GT/s and refuse every retrain attempt — and then come
up at 8.0 GT/s on its own once the proprietary driver has initialised the card, with no cable swap and
no BIOS change. Sequence that actually holds: install the vendor driver first (Atomic: rebase to the
NVIDIA image), reboot, **then** read `current_link_speed` together with
`nvidia-smi --query-gpu=pcie.link.gen.current,pcie.link.width.current`, and only if both still say Gen1
run the retrain probe. Sending the user to buy a cable on a pre-driver reading wastes their money and
their afternoon.

Two conclusions worth stating out loud instead of sending the user back to BIOS:

- Both ends asking for the same target and still training Gen1 **with the vendor driver loaded** is a
  **physical** limit, not a driver or BIOS setting; the same reading taken before the driver initialised
  the card means nothing at all.
- AER counters prove nothing here: when the platform's `_OSC` lacks AER
  (`acpi PNP0A08:00: _OSC: platform does not support [... AER ...]`), `aer_dev_correctable` reads all
  zeros whether or not errors happen.

A "port Gen1/Gen2/Gen3" BIOS entry often does not exist on mini-PC firmware; the retrain probe above is
faster than hunting for it, and it also tells you whether a BIOS setting would help at all.
