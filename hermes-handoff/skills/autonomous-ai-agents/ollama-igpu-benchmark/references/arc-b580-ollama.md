# Arc B580 (OCuLink) в Ollama на Windows — замеры 13.12.2026

Железо: Ryzen AI 9 HX PRO 370, 59.6 ГБ RAM, 890M (47.6 ГиБ GTT) + Arc B580 12 ГБ по OCuLink x4 (11.1 ГиБ доступно). Ollama 0.40.22.

## Какую карту выбирает Ollama
- **По размеру модели**: для 9B/12B (6.5–7.2 ГБ) — дискретную B580 (`name=Vulkan1 type=discrete`); для 35B MoE (22.6 ГБ, в 11.1 ГиБ Arc не влезает) — 890M (`selecting single GPU ... name=Vulkan0 description="AMD Radeon(TM) 890M Graphics"`, буфер 19.9 ГиБ в 45.2 ГиБ GTT). Не утверждать, что «по умолчанию всегда дискретная» — смотреть `grep "inference compute"` и `selecting single GPU` в логе инстанса.
- Пин Arc: `OLLAMA_IGPU_ENABLE=0` (но если Arc — phantom, останется **только CPU**: iGPU тоже дропается).
- Пин iGPU: `OLLAMA_VULKAN=0` (уходит в ROCm). `OLLAMA_VULKAN_VISIBLE_DEVICES` в 0.40.22 **не существует** — фильтр называется `GGML_VK_VISIBLE_DEVICES`, и значение `0` игнорируется; полагаться на него нельзя.
- Несколько серверов рядом: `OLLAMA_HOST=127.0.0.1:11436/11438`, конфиги в `$LOCALAPPDATA/Ollama/server.log` для tray-приложения, отдельный лог — для ручного `ollama serve`.

## Рабочая раскладка Windows (с 14.12.2026)
- `:11434` — tray/`ollama serve`: 890M, 35B MoE + nomic-embed. Env: `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_KEEP_ALIVE=1800`, `OLLAMA_CONTEXT_LENGTH=65536` (холодная загрузка 35B ~40 с, поэтому keep-alive важен).
- `:11435` — Arc B580: `OLLAMA_IGPU_ENABLE=0`, 9B и gemma4. Автозапуск: `%LOCALAPPDATA%/OllamaArc/start-arc.cmd` + `OllamaArc.vbs` в Startup. В cmd встроен guard: если `Get-PnpDevice -Class Display` не показывает Arc в `Status OK` — выйти и записать строку в `~/logs/ollama-arc-11435.log`, иначе инстанс молча сядет на CPU (11 tok/s вместо 60).
- **eGPU phantom (OCuLink)**: при `Status Unknown / CM_PROB_PHANTOM` (код 45) исчезают и PCIe-мосты дока (`VEN_8086&DEV_E2F0/E2F1/E2FF`) и `HDAUDIO…DEV_281E`; `pnputil /scan-devices` не помогает — нужен цикл питания (см. скилл windows-egpu-diagnostics). В этом состоянии `OLLAMA_IGPU_ENABLE=0` даёт сервер только с CPU.
- Hermes-алиасы: `local`/`q36` → `local-igpu/ornith-1.5:35b` (:11434), `small` → `local-small/ornith-1.5:9b` (:11435), `mid` → `local-small/gemma4:12b-it-qat`. Правится только через `hermes config set model.aliases.<имя>` (правка config.yaml агенту запрещена; без префикса `model.` ключ уедет в новый блок в конец файла).

## Скорость (ctx 8192, промпт 4368 ток, think:false)

| Модель | Вес | B580 dec/prefill | 890M dec/prefill |
|---|---|---|---|
| ornith-1.5:9b | 6.6 ГБ | 58.5 / 2200 | 11.1 / 230 |
| qwen38-9b-unc | 5.8 ГБ | 58.7 / 2231 | 11.8 / 252 |
| gemma4:12b-it-qat | 7.2 ГБ | 41.5 / 1492 | 7.9 / 171 |
| ornith-1.5:35b MoE | 22 ГБ | 24.0 / 160 | 22.7 / 301 |
| qwen38-27b-abl Q3 | 13 ГБ | 5.4 / 67 (спил в RAM) | 4.8 / 103 |

Правило: 9–12B на B580 ×5, 27B dense не влезает (11.1 ГиБ) и падает до 5 tok/s, MoE 35B упирается в RAM на обеих картах (~23–27).

Стандартизованная матрица того же железа через `bench/run_matrix.py` (ctx 8192, gen 400, дефолтный филлер-промпт) — именно эти цифры ложатся в общий репозиторий: 890M/ROCm — gemma4 8.6, 35B 24.2, 9B 11.4; B580/Vulkan — gemma4 45.9, 35B 24.7, 9B 60.6 tok/s. Prefill там ниже (135–323), потому что промпт другой — см. `bench-repo-matrix.md`.

## 64k контекст (агентский порог Hermes)
Нужен `OLLAMA_KV_CACHE_TYPE=q8_0` (flash-attn включается сам): 9B — 53 tok/s при 6.2 ГиБ; 35B MoE — 26.7 tok/s при 9.65 ГиБ; gemma4 — 20.6; 27B — 5.0 (спил). Без квантованного KV 9B в 64k на 12 ГБ не влезает.

## Качество (9 заданий: 6 базовых + время/улитка/код с исполнением)
35B 9/9 → 9B 8/9 → qwen38-9b-unc 7/9 → 27B-abl 7/9 → gemma4 6/9 → mid 6/9.
Плотная 27B в Q3_K_L после abliteration проигрывает 9B на логике. Gemma4 при включённом thinking иногда возвращает пустой ответ (бюджет съеден размышлениями) — для чата ставить `think:false`.

## Скрипты
`bench3.py` (decode/prefill/VRAM, unload перед стартом), `quality2.py` (6 заданий + tool-call через /v1), `quality3.py` (3 сложных, код исполняется через subprocess). Лежат в `%LOCALAPPDATA%/hermes/cache/scratch`.
