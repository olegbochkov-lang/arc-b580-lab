# Результаты замеров

Формат строки — `template.jsonl`, файл `results.jsonl` только дописывается.

## Сводка (заполнять по мере прогонов)

| Фаза | Движок | Модель | Квант | ctx | KV | gen tok/s | pp tok/s | VRAM | RAM-миррор | Заметки |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | llamacpp-sycl | Qwen3-4B | Q4_K_M | 4k | f16 | | | | — | валидация стека |
| 1 | llamacpp-sycl (CPU) | Qwen3-4B | Q4_K_M | 4k | f16 | | | — | — | контроль |
| 2 | | Qwen4-35B-A3B | | | | | | | | |
| 3.1 | xestrata | Qwen3.8-Flash-Next | IQ2_XS | 32k | int8 | | | | | |
| 3.2 | xestrata | Qwen3.8-Flash-Next | IQ3_S | 32k | int8 | | | | | |
| 3.3 | strata | Qwen3.8-Flash-Next | IQ3_S | 32k | int8 | | | | | сравнение с форком |
