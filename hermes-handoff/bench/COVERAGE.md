# Покрытие: какие ячейки «модель × ОС × GPU × движок» уже измерены

Задача — матрица замеров локальных LLM по всем нашим стендам: **Windows и Linux**, карты
**Intel Arc B580**, **встройка Radeon 890M**, **GTX 1080**. Скорость в git, «ум» — в
`data/quality.jsonl`.

Как читать: число = decode tok/s (детали — `../autonomous-ai-agents/ollama-igpu-benchmark/references/all-stands-matrix.md`).

Обозначения: ✅ измерено · 🟡 частично (только часть движков) · ⛔ движок не может (с причиной) ·
⬜ не измерено, есть команда · ➖ карты/движка нет на этой ОС.

## Linux (Bazzite 45, сейчас)

| Модель | 890M · Ollama | 890M · lcpp Vulkan | Arc · Ollama | Arc · lcpp SYCL | Arc · lcpp Vulkan |
|---|---|---|---|---|---|
| gemma4:12b (dense 11.9B) | ⚠️ 47.7 (драфтер) | ✅ 10.8 | ⚠️ 46.0 (драфтер) | ✅ 44.7 | ✅ 41.8 |
| ornith-1.5:35b (MoE 22.6 ГБ) | ✅ 28.4 | ✅ 27.6 | 🟡 25.2 (другой квант) | ✅ 40.7 | ✅ 34.3 |
| ornith-1.5:9b (dense 9B) | ⚠️ 59.1 (драфтер) | ✅ 15.0 | ⚠️ 60.3 (драфтер) | ✅ 43.8 | ✅ 60.7 |
| gpt-oss:20b (MoE 13.8 ГБ) | ✅ 19.6 | ✅ 20.5 | ✅ 32.3 | ⛔ `unable to allocate SYCL0 buffer` (MXFP4) | ✅ 27.8 (`-ncmoe 8`) |
| qwen36 (MoE 22.6 ГБ) | ✅ 36.1 | ✅ 29.9 | ✅ 47.6 (pp 182) | ✅ 54.7 | ✅ 33.3 |
| qwen3-4b (dense 4B) | ✅ 21.6 | ✅ 30.1 | ✅ 102.7 | ✅ 102.9 | ✅ 104.8 |
| flint (MoE 22.9 ГБ) | ➖ не качаем (решение пользователя) | | | | |
| qwen4:35b-a3b (MoE 36 ГБ) | ⬜ | ⬜ | ⛔ не влезает без `-ncmoe`, риск hang | ⬜ | ⬜ |

⛔ **Strata** на Linux: только CUDA-движок, без NVIDIA не стартует (`cudaMalloc … no CUDA-capable device`).
⛔ **ArcAngel** (контейнер есть): движок умеет только Inkling-2-Mini и Qwen4-35B-A3B — ни одна из
моделей этой таблицы им не обслуживается.
➖ **GTX 1080 в Linux** отсутствует на шине (eGPU подключён только под Windows).

## Windows (по логам и скиллам; методика другая — ответы 130–180 токенов)

| Модель | 890M · Ollama Vulkan | 890M · ROCm | 1080 · Ollama | 1080 · Strata CUDA | Arc · любой движок |
|---|---|---|---|---|---|
| gemma4:12b | ✅ 18.1–19.5 ⚠️ веса на CPU + драфтер | ➖ | ⬜ | ➖ | ⛔ не ставили |
| ornith-1.5:35b | ✅ 23.6–24.7 | ✅ 21.0 | ✅ 19.5 (`num_gpu=14`), 2.2 (`99`) | ✅ 33.4 | ⬜ |
| ornith-1.5:9b | ✅ 11.3–11.6 | ➖ | ✅ 27.7–27.8 | ➖ | ⬜ |
| gpt-oss:20b | ✅ 17.2–18.1 | ➖ | ⬜ | ⛔ arch не поддержан | ⬜ |
| flint | ✅ 27.4–28.5 | ➖ | ⬜ | ⛔ `Strata runs only that model` | ⬜ |
| qwen36 | ✅ 18.3–18.4 | ➖ | ✅ 22.1 (Ollama, 65k ctx) | ✅ 33.4 (`--kv q4_0`) | ⬜ |
| qwen3-4b | ⬜ | ⬜ | ⬜ | ➖ | ⬜ |

## Как закрыть ⬜ на Windows (одна сессия, ~40 минут)

На Windows-загрузке, из git-bash:

```bash
git -C ~/.hermes/skills pull --rebase
# 1) паспорт + разбор логов (ничего не грузит):
python ~/.hermes/skills/bench/collect.py --origin win-<host> --api
# 2) живой замер на встройке (Ollama на :11434) и на 1080 (:11435, OLLAMA_LLM_LIBRARY=cuda_v12):
python ~/.hermes/skills/bench/run_matrix.py --out ~/.hermes/skills/bench/data/win-<host>.jsonl \
  --ctx 8192 --gen-tokens 400 \
  --model gemma4:12b-it-qat --model ornith-1.5:35b --model gpt-oss:20b --model qwen36 \
  --stand "ollama-igpu|http://127.0.0.1:11434|Radeon 890M" \
  --stand "ollama-1080|http://127.0.0.1:11435|GTX 1080"
# 3) качество (6 задач): 
python ~/.hermes/skills/bench/quality_check.py --base http://127.0.0.1:11434 \
  --model gemma4:12b-it-qat --model ornith-1.5:35b --model gpt-oss:20b --model qwen36
```

Полное задание для агента на другой машине — `PROMPT.md`.

## Что уже доказано замерами

1. **Dense, которая влезает в 12 ГБ → Arc, ×3.5–3.9 к встройке** — но только по честной паре
   (llama.cpp Vulkan без драфтера): gemma4 41.8 против 10.8, Qwen3-4B 104.8 против 30.1.
   Ollama-числа так сравнивать нельзя: её MTP-драфтер снимает упор в пропускную способность и даёт
   gemma4 47.7 на встройке и 46.0 на Arc — паритет, хотя без драфтера там 10.8 против 41.8.
2. **MoE 22 ГБ → llama.cpp SYCL на Arc с `-ncmoe 20`** (ornith 40.7, qwen36 54.7): Ollama на Arc
   для такой модели даёт prefill 170 против 636 у встройки — частичная выгрузка душит prefill.
   По драфтер-независимой паре Vulkan Arc/890M выигрыш Arc на MoE всего ×1.1–1.24, а на dense — ×3.5–3.9.
3. **На встройке llama.cpp Vulkan ≈ Ollama** на MoE (27.6 против 28.4); на dense Ollama-числа
   драфтерные (47.7 с драфтером против 10.8 через Vulkan), поэтому честная цифра — Vulkan.
4. **gpt-oss:20b не идёт через SYCL** (MXFP4 не тянет буфер 8.8 ГБ) — на Arc только Ollama.
5. **Качество:** gpt-oss 6/6, qwen36 5/6, gemma4 5/6, ornith 4/6 (6 задач, один прогон).
   Скрипт — `quality_check.py`, сырое — `data/quality.jsonl`.
6. **Короткие ответы врут в 3–4 раза** (MTP-драфтер): decode только с ≥300 токенов.
   И наоборот: на *предсказуемом* тексте (список пунктов) MTP раздувает и длинные ответы —
   ornith-1.5:9b показал 59–60 tok/s через Ollama на обеих картах — а тот же GGUF через llama.cpp
   Vulkan на 890M даёт **15.0**, то есть ровно предел DDR5 для dense 9B. Разница в 4 раза — это
   MTP-драфтер Ollama, а не железо. Для честного сравнения нужен ещё промпт с низкой
   предсказуемостью (код/рассуждение).
7. **Под тяжёлым SYCL-прогоном машина ловит Xe-hang** (TLB invalidation + AMD-Vi IOTLB) —
   один GPU-клиент за раз, модель больше VRAM только с `-ncmoe`.
