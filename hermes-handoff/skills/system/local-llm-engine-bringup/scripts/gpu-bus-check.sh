#!/bin/sh
# Read-only probe: is the discrete GPU on the PCI bus, and at what link width/speed?
# Usage: sh gpu-bus-check.sh    (no root; the root-only follow-ups are printed at the end)

echo "== vendor devices =="
lspci -nn 2>/dev/null | grep -Ei '10de|1002|vga compatible|3d controller|display controller' || echo "  none"

echo "== driver state =="
ls /dev/nvidia* 2>/dev/null || echo "  no /dev/nvidia*"
lsmod 2>/dev/null | grep -Ei 'nvidia|nouveau|amdgpu' | head -5

echo "== kernel log, ALL recorded boots (10de|nvidia) =="
echo "  matches: $(journalctl -k --no-pager 2>/dev/null | grep -icE '10de|nvidia')"

echo "== hotplug slots (adapter 0 = empty) =="
for s in /sys/bus/pci/slots/*; do
  [ -e "$s" ] || continue
  printf '  %s addr=%s adapter=%s\n' "$s" "$(cat "$s/address" 2>/dev/null)" "$(cat "$s/adapter" 2>/dev/null)"
done

echo "== link width/speed per GPU (Gen1 x4 means the link degraded) =="
for d in /sys/bus/pci/devices/*; do
  v=$(cat "$d/vendor" 2>/dev/null); c=$(cat "$d/class" 2>/dev/null)
  case "$v" in 0x10de|0x1002) ;; *) continue ;; esac
  case "$c" in 0x0300*|0x0302*|0x0380*) ;; *) continue ;; esac
  printf '  %s  link=%s x%s  max=%s x%s  power=%s\n' "$(basename "$d")" \
    "$(cat "$d/current_link_speed" 2>/dev/null)" "$(cat "$d/current_link_width" 2>/dev/null)" \
    "$(cat "$d/max_link_speed" 2>/dev/null)" "$(cat "$d/max_link_width" 2>/dev/null)" \
    "$(cat "$d/power_state" 2>/dev/null)"
done

echo "== machine identity =="
for f in sys_vendor product_name board_name bios_version; do
  printf '  %-14s %s\n' "$f" "$(cat "/sys/class/dmi/id/$f" 2>/dev/null)"
done

echo "== root-only follow-ups (hand to the user) =="
echo "  echo 1 | sudo tee /sys/bus/pci/rescan"
echo "  sudo lspci -vv -s <bdf> | grep -E 'LnkCap|LnkSta'"
echo "  sudo dmesg | grep -iE 'BAR [0-9]+ .*failed|link (up|down)|AER' | tail -20"
echo "  sudo dmidecode -t slot | grep -iE 'designation|type|current usage|bus address'"
