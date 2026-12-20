# Intel Arc (Xe2 / Battlemage) — локальный инференс на Linux

Проверено на Arc B580 12 ГБ (PCI 8086:e20b) + Ryzen AI 9 HX 370, 60 ГБ RAM, Linux Mint / Ubuntu 24.04–26.04.

## 1. Пять гейтов ДО любой установки

```bash
uname -r                                   # нужен >= 6.12 (драйвер xe); Mint 22.0/22.1 = 6.8 -> ставить HWE
lspci -vv -s 01:00.0 | grep -E "LnkCap|LnkSta"
ls -l /dev/dri/renderD*; id -nG              # пользователь обязан быть в группе render
sycl-ls; clinfo -l                           # Level Zero видит карту?
sudo dmesg | grep -iE "resizable|BAR 2|xe .*initialized"
df -h /                                     # модели нужны десятки ГБ
```

BIOS: **ReBAR ON + Above 4G Decoding ON + CSM off**. Без ReBAR Arc теряет десятки процентов.

Правило: сначала гейты, потом модели. Скачивать 40–70 ГБ кванта до проверки Level Zero — самая частая потеря времени на этом железе.

## 2. Питфолы, которые стоят часов

- **Windows врёт про ширину линка у Battlemage.** На эндпоинте GPU `DEVPKEY_PciDevice_CurrentLinkWidth` = 1, `MaxLinkWidth` = 1, Gen1 — это внутренний мост карты (BMG `8086:e2ff` → `e2f0` → GPU), а не аплинк. Реальную ширину даёт только `lspci ... LnkSta` на upstream-порту в Linux. Не делать выводов об x1/OCuLink по Windows-свойствам.
- **`pcie_aspm.policy=powersupersave` кирпичит BMG** на AMD root port (карта не поднимается до перезагрузки). Ставить `powersave`, не `powersupersave`.
- **IGC 2.27–2.30 из дистрибутивных репозиториев криво компилирует B-серию** (просадка decode до ~10%). Лечится Intel graphics PPA или сборкой в Podman-контейнере (`xestrata --setup` печатает нужные команды).
- **Потолок PCIe множит все ожидания.** Если карта снаружи по OCuLink Gen4 x4 (~6,5 ГБ/с), tok/s делить на 1,5–2 относительно x8/x16.
- **ReBAR/Above 4G** проверять до бенчмарков: с выключенным ReBAR результаты несравнимы с опубликованными.

## 3. Движки под Linux на Arc

| Движок | Что умеет | Скорость на B580 12 ГБ |
|---|---|---|
| **XeStrata** (форк Strata) | 4 семейства + изображения, GGUF, `--mmap-experts`, файловый кеш экспертов; OBS-пакеты Ubuntu 24.04/26.04, есть Windows-сборка `.7z` (.NET 10) | IQ3_S 125B — **31,1 tok/s** |
| **Strata upstream** | только родные family-модели (Coder / Flash-Next / 35B-A3B / Qwen4), произвольный GGUF не грузит; `linux-x86_64-sycl` | тот же IQ3_S — 10,9 tok/s |
| **ArcAngel** (itstxl) | Inkling 2 Mini, Qwen4-35B-A3B; `./install.sh`, Level Zero, всё в VRAM | **101 tok/s** Q4_K_XL, prefill ~1056 tok/s, 96k ctx |
| **inferzero** | Qwen3.5/3.6/3.8, Qwen4, DeepSeek V4.1; expert offload | Qwen4-35B-A3B IQ3_S **57,6 tok/s**; Flash-Next 11,6 (часть в RAM) |
| **llama.cpp SYCL** | любые GGUF, универсал | 35B-A3B Q4 ~48, gpt-oss-20b ~92, 9B ~40 tok/s |
| **llama.cpp Vulkan + патч «все эксперты в VRAM»** | любые GGUF, обходит слабый SYCL-путь | Qwen3.5-35B-A3B **60 tok/s** против 29 с `--n-cpu-moe` |
| **Project Maya / qwen4moe** | быстрый, но Intel-путь только Windows/WSL2 | на Linux нативно не идёт — мимо |
| **XeMaya** | GLM-5.3-Flash, DeepSeek-V4.1-Flash | Linux нативно, Arc |
| **Intel LLM Scaler / vLLM XPU** | только Pro B50/B60/B70 | **не для B580** |

## 4. Strata: квант выбирается по RAM, а не по VRAM

На драйвере `xe` у Strata **нет SSD-тира экспертов**: каждый эксперт должен лежать либо в VRAM, либо в pinned-мирроре RAM. Поэтому размер миррора ≈ размеру файла модели, и именно RAM (минус KV и система) задаёт потолок кванта.

| Квант 125B (Qwen3.8-Flash-Next) | Файл, ГБ | Ожидание на B580, x8 |
|---|---|---|
| Q2_0 | 37,6 | 20–22 tok/s (~13 на x4) |
| **IQ2_XS** | 39,2 | **~21 tok/s**, 17,8 на промпте 74k |
| IQ3_XXS | 47,0 | 15–18 tok/s |
| IQ3_S | 54,8 | 31,1 XeStrata / 10,9 upstream (при 64 ГБ RAM впритык) |

При 60 ГБ RAM практический потолок — IQ2_XS/Q2_0; IQ3_S оставляет 5–8 ГБ и рискует OOM/свопом.
**llama.cpp/Ollama с обычным `--n-cpu-moe` на 125B дают 1,5–3 tok/s** — это не альтернатива Strata, а её антипод.

## 5. MoE, которые реально быстры на 12 ГБ

Правило масштабирования: скорость ∝ 1/число активных параметров. MoE с ~3B активных и целиком в VRAM — 50–100 tok/s; 125B с 6B активных и миррором в RAM — 20–30; плотные 27B на этой карте непригодны (0,7–13 tok/s).

| Модель | Активных | Движок / квант | tok/s |
|---|---|---|---|
| Qwen4-35B-A3B | 3B | ArcAngel Q4_K_XL | 101 |
| Inkling 2 Mini (128 экспертов, 8/токен) | ~3B | ArcAngel | 100+ (52 при 90k ctx) |
| gpt-oss-20b | 3,6B | llama.cpp SYCL MXFP4 | 92 |
| Qwen3.5-35B-A3B | 3B | llama.cpp Vulkan + патч | 60 |
| Qwen4-35B-A3B | 3B | inferzero IQ3_S | 57,6 |
| Qwen3.6-35B-A3B | 3B | llama.cpp SYCL Q4_K_M | 48–50 |
| Bonsai 2 27B ternary | — | SYCL PTQ1_0 | 42–90 |
| Qwen3.8-Flash-Next 125B | 6B | XeStrata IQ2_XS–IQ3_S | 21–31 |

## 6. Порядок вывода на новую машину (дешёвое сначала)

1. Гейты из §1 (10 мин).
2. llama.cpp SYCL на мелкой модели 4B Q4 (~2,5 ГБ) — доказывает, что Level Zero и Xe2 считают, а не падают в CPU.
3. ArcAngel + Qwen4-35B-A3B Q4 (~20 ГБ) — практический выигрыш ~100 tok/s и 96k контекста.
4. Только потом XeStrata + IQ2_XS (68 ГБ) для 125B.

Быстрый прокси-тест без перезагрузки в Linux: Windows-сборка XeStrata на той же карте. ~20 tok/s на IQ2_XS → линк и стек в порядке, Linux — формальность; 8–10 tok/s → упёрлись в PCIe, и 68 ГБ качать незачем.

## 7. Найти уже установленный Linux с Windows-стороны

```powershell
Get-Disk | ForEach-Object { $_.Number, $_.FriendlyName, $_.PartitionStyle }
Get-Partition | ForEach-Object { $_.DiskNumber, $_.PartitionNumber, $_.GptType, $_.Size }
```

GUID-типы: `4f68bce3…` — Linux root x86-64, `4d21b016…` — Linux extended boot (systemd-boot), `0fc63daf…` — generic Linux, `933ac7e1…` — Linux /home.
Разделы **btrfs видит WinBtrfs**, поэтому SteamOS/Bazzite читаются: `X:\etc\os-release`, `X:\usr\lib\modules` (список ядер), `X:\boot`.
**ext4 Windows не читает вовсе** — отсутствие буквы у раздела НЕ значит, что системы нет: Mint на ext4 невидим из Windows, версию ядра и место на диске можно узнать только загрузившись в него.
