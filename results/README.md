# Результаты замеров

Формат строки — `template.jsonl`, файл `results.jsonl` только дописывается.
Все замеры — `llama-bench -p 512 -n 128`, 3 прогона, медиана, образ
`ghcr.io/ggml-org/llama.cpp:full-intel` (build 6790357d4), host Bazzite 45, kernel 6.18.64,
Level Zero 1.18.40196, драйвер 26.40.40196, podman rootless с `/dev/dri`.

## Сводка

| Фаза | Движок | Модель | Квант | ctx | KV | gen tok/s | pp tok/s | VRAM | RAM-миррор | Заметки |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | llamacpp-sycl | Qwen3-4B | Q4_K_M | 4k | f16 | **102.9** | **5015** | 2.4 ГБ | — | валидация стека, медиана 3 прогонов |
| 1 | llamacpp-sycl (CPU) | Qwen3-4B | Q4_K_M | 4k | f16 | 22.7 | 1011 | — | — | контроль `-ngl 0`; GPU/CPU ×4.5 / ×5.0 |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | **54.7** | **431** | 10.9 ГБ | 21.7 ГБ | `-ngl 99 -ncmoe 20` — оптимум; 10.2 ГБ весов на GPU |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | 48.3 | 414 | 10.5 ГБ | 21.7 ГБ | `-ncmoe 21` |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | 51.6 | 398 | 9.7 ГБ | 21.7 ГБ | `-ncmoe 22` |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | 50.3 | 374 | 9.2 ГБ | 21.7 ГБ | `-ncmoe 24` |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | 40.5 | 323 | 6.4 ГБ | 21.7 ГБ | `-ncmoe 30` |
| 2 | llamacpp-sycl | Qwen3.6-35B-A3B | UD-Q4_K_XL | 4k | f16 | — | — | — | — | `-ncmoe 18/19`: веса влезают, compute-буфер 525 МБ не выделяется → граница ровно между 19 и 20 |
| 3.1 | xestrata | Qwen3.8-Flash-Next | IQ2_XS | 32k | int8 | не выполнено | | | | нужно ≥90 ГБ свободных под модели |
| 3.2 | xestrata | Qwen3.8-Flash-Next | IQ3_S | 32k | int8 | не выполнено | | | | |
| 3.3 | strata | Qwen3.8-Flash-Next | IQ3_S | 32k | int8 | не выполнено | | | | сравнение с форком |

## Выводы по фазам 1–2

- Стек на B580 рабочий: SYCL через контейнер, без установки oneAPI в хост.
- **Qwen3-4B: pp 5 015 tok/s, tg 102.9** — Xe2 считает, драйвер и Level Zero в порядке.
- **35B-A3B: 54.7 tok/s при `-ncmoe 20`** — вдвое быстрее той же модели на 890M (24.7 tok/s в
  Ollama/Vulkan на Windows). Против плана (48 tok/s для llama.cpp SYCL) — лучше на 14 %.
- `-ncmoe` — единственный рабочий регулятор: 20 слоёв экспертов на CPU дают максимум; меньше —
  упирается в VRAM (compute-буферы), больше — падает decode.
- ArcAngel (80–101 tok/s по документации движка) и XeStrata (Ф3) ещё не проверялись.

## Ф0 (диагностика)

`diag-2026-12-13-1232.log`, `diag-2026-12-13-1234.log`: карта видна, `sycl-ls` называет
`Intel(R) Arc(TM) B580`, `/dev/dri` доступен, ReBAR 16 ГБ, место под модели есть.
Скрипты: `diag.sh` (Ф0), `bench-f2-sweep.sh` (свип `-ncmoe` фазы 2).
