#!/usr/bin/env bash
# Ф0: диагностика стенда Intel Arc B580 + Linux Mint.
# Запуск: bash diag.sh | tee diag-$(date +%F-%H%M).log
# Ничего не устанавливает и не меняет.
set -u

line() { printf '\n===== %s =====\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }

line "система"
(. /etc/os-release 2>/dev/null && echo "OS: ${PRETTY_NAME:-?} (${ID:-?} ${VERSION_ID:-?})") || echo "OS: ?"
echo "KERNEL: $(uname -r)"
echo "ARCH: $(uname -m)"
if have apt; then
  echo "MINT: $( (apt-cache policy mint-info 2>/dev/null | sed -n 's/.*Installed: //p') )"
fi
echo "UPTIME: $(uptime -p 2>/dev/null || uptime)"
echo
echo "--- вердикт по ядру (нужно >= 6.12 для xe/BMG) ---"
kv=$(uname -r | cut -d- -f1)
mm=${kv#*.}; mm=${mm%%.*}; mj=${kv%%.*}
if [ "$mj" -gt 6 ] || { [ "$mj" -eq 6 ] && [ "$mm" -ge 12 ]; }; then
  echo "OK: ядро $kv поддерживает xe для Battlemage"
else
  echo "ПЛОХО: ядро $kv < 6.12 — нужен HWE-образ ядра 6.14+"
fi

line "GPU: PCI"
if have lspci; then
  lspci -nn | grep -Ei 'vga|3d|display'
else
  echo "нет lspci (apt install pciutils)"
fi

line "GPU: линк (LnkCap / LnkSta) и ReBAR"
if have lspci; then
  for b in $(lspci -nn | grep -Ei 'intel.*(arc|graphics)' | cut -d' ' -f1); do
    echo "--- $b ---"
    sudo -n lspci -vv -s "$b" 2>/dev/null | grep -E 'LnkCap:|LnkSta:|Region [0-9]:|Kernel driver in use|Kernel modules' || \
      lspci -vv -s "$b" 2>/dev/null | grep -E 'LnkCap:|LnkSta:|Kernel driver in use' || echo "  (нужен root для -vv)"
  done
  echo
  echo "--- Resizable BAR (в BIOS: ReBAR + Above 4G, CSM off) ---"
  (dmesg 2>/dev/null || sudo -n dmesg 2>/dev/null) | grep -iE 'resizable|rebar|BAR [0-9].*(GB|size)' | tail -10 || echo "  (нужен root)"
else
  echo "нет lspci"
fi

line "GPU: драйвер xe / i915"
lsmod 2>/dev/null | grep -E '^(xe|i915|intel_vsec|xe_gsc)' || echo "  модули xe/i915 не загружены"
echo
ls -l /dev/dri/ 2>/dev/null || echo "  нет /dev/dri"

line "GPU: Level Zero / SYCL / OpenCL"
if have sycl-ls; then sycl-ls 2>&1 | head -20; else echo "  нет sycl-ls (пакет intel-oneapi-... или xestrata)"; fi
if have clinfo; then clinfo -l 2>&1 | head -20; else echo "  нет clinfo"; fi
if have xpu-smi; then xpu-smi discovery 2>&1 | head -30; else echo "  нет xpu-smi"; fi

line "группы и права"
id
echo "render: $(getent group render 2>/dev/null || echo 'нет группы render')"
for f in /dev/dri/renderD*; do [ -e "$f" ] && ls -l "$f"; done

line "версии стека"
for p in mesa-utils libze-intel-gpu1 intel-opencl-icd intel-level-zero-gpu intel-ocloc; do
  printf '%-24s %s\n' "$p" "$(dpkg-query -W -f='${Version}' "$p" 2>/dev/null || echo '-')"
done
echo "IGC (нужен > 2.30 или обход): $(dpkg-query -W -f='${Version}' intel-igc-core 2>/dev/null || echo '-')"
echo "Mesa: $(glxinfo -B 2>/dev/null | sed -n 's/^OpenGL renderer string: //p' | head -1)"

line "память и диск"
free -h
echo
df -h | grep -Ev '^(tmpfs|udev|overlay)'
echo
echo "--- swappiness / zram ---"
cat /proc/sys/vm/swappiness
(command -v zramctl >/dev/null && zramctl) || echo "  zram: нет"

line "CPU"
grep -m1 'model name' /proc/cpuinfo
grep -m1 -oE 'avx512[a-z_]*' /proc/cpuinfo | head -5
nproc

line "итог"
echo "Скопируйте весь вывод этого файла в чат Hermes и приложите значения:"
echo "  1) uname -r       2) LnkSta (x? Gen?)   3) sycl-ls   4) df -h на разделе моделей   5) ReBAR"
