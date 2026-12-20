# bench/ — замеры локальных LLM: скорость, качество, покрытие

Один набор инструментов на все машины (Windows, Bazzite, Mint, macOS), чтобы цифры были
сравнимы: одинаковые промпты, одинаковый `num_predict`, один GPU-клиент за раз, всё пишется в
JSONL и едет в git. Каталог живёт в репозитории `hermes-skills`: любая машина после `git pull`
видит чужие замеры, после `push` делится своими.

Человекочитаемая сводка по стендам — `autonomous-ai-agents/ollama-igpu-benchmark/references/all-stands-matrix.md`;
что уже измерено и чего не хватает — `COVERAGE.md` рядом.

## Что здесь есть

| Файл | Что делает |
|---|---|
| `collect.py` | **паспорт машины + разбор логов** уже сделанных прогонов (Ollama `server*.log`, LM Studio, Strata). Ничего не грузит и не качает. |
| `run_matrix.py` | **скорость**: один набор промптов (`short` + ~2k) по нескольким «стендам» (engine+GPU), либо `llama-bench` в контейнере. Пишет `data/<origin>.jsonl`. |
| `quality_check.py` | **качество**: 6 задач с машинной проверкой (tool call, «иголка» в ~3.7k токенов, арифметика, код — исполняется и проверяется, формат, логика). Пишет `data/quality.jsonl`. |
| `COVERAGE.md` | сетка «модель × ОС × GPU × движок» со статусами и командами для пустых клеток. |
| `PROMPT.md` | готовое задание для агента на другой машине (копируется в чат как есть). |
| `data/` | `<origin>.jsonl` + `<origin>.host.json` (паспорт), `data/quality.jsonl`. |

## Быстрый старт на новой машине

```bash
git -C ~/.hermes/skills pull --rebase
python3 ~/.hermes/skills/bench/collect.py --origin <host>-<os> --api      # паспорт + логи
python3 ~/.hermes/skills/bench/run_matrix.py --out ~/.hermes/skills/bench/data/<host>-<os>.jsonl \
    --ctx 8192 --gen-tokens 400 --model <model> \
    --stand "ollama-igpu|http://127.0.0.1:11434|Radeon 890M"
python3 ~/.hermes/skills/bench/quality_check.py --base http://127.0.0.1:11434 --model <model>
git -C ~/.hermes/skills add -A bench/ && git -C ~/.hermes/skills commit -m "bench: <host>" && \
  git -C ~/.hermes/skills pull --rebase && git -C ~/.hermes/skills push
```

На Windows те же скрипты (stdlib, py3.8+). Для 1080 поднимается второй сервер:
`OLLAMA_HOST=127.0.0.1:11435 OLLAMA_LLM_LIBRARY=cuda_v12 ollama serve`.

## Правила (иначе цифры несравнимы)

- **Ничего не скачивать и не устанавливать** ради замера — только то, что уже на диске.
- **decode только с ответов ≥300 токенов** (лучше 400): MTP-драфтер Ollama раздувает короткие
  ответы в 3–4 раза — ornith-1.5:9b на одном и том же iGPU даёт 59.1 с драфтером и 15.0 через
  Vulkan, gemma4 — 47.7 и 10.8.
- **Сравнивать карты — только одним движком и без драфтера** (llama.cpp Vulkan/SYCL). Ollama-числа
  годятся для «как оно в жизни», но не для ответа «какая карта быстрее».
- **Один GPU-клиент за раз, `/api/ps` пуст перед замером.** Иначе Ollama грузит новую модель
  частично в CPU (`size_vram` 0.3–2.7 ГБ вместо 9.5) и числа падают в 2–4 раза.
- **Модель больше VRAM — только с `-ncmoe`.** Иначе ловится Xe-hang: `TLB invalidation fence
  timeout` + `AMD-Vi IOTLB_INV_TIMEOUT device=0000:c7:00.0`, машина уходит в чёрный экран.
  Между шагами: `journalctl -k --since -3min | grep -iE 'TLB invalidation|IOTLB_INV'`.
- **Prefill отдельно от decode** и с длиной промпта: короткий промпт врёт в разы.
- **`size_vram` на iGPU = GTT**, не выделенная память; у Ollama есть ещё `CPU_Mapped`, которого в
  `size_vram` не видно — смотреть лог (`load_tensors`, `offloaded N/N`).
- **Провенанс не подменять**: отчёт вендора, документация движка и собственный замер — три разных
  `source`.

## Формат

`data/<origin>.jsonl` — одна строка на замер, файл только дополняется.

```json
{"origin":"win-ollama","engine":"ollama","model":"ornith-1.5:35b","arch":"qwen35moe",
 "params":"35.5B","size_gb":21.7,"ctx":65536,"device":"Vulkan0","offload":"42/42 layers",
 "gen_tok_s":23.6,"gen_tokens":250,"pp_tok_s":536.0,"pp_tokens":2100,
 "source":"log:server-2.log"}
```

Поля: `origin`, `engine` (`ollama|ollama-arc|ollama-igpu|lcpp-sycl|lcpp-vulkan|lms|strata|arcangel`),
`model`, `arch`/`params`/`quant`, `size_gb`, `ctx`, `kv`, `device`, `offload`, `prompt_kind`
(`list|code`), `gen_tok_s`, `gen_tokens`, `pp_tok_s`, `pp_tokens`, `load_s`,
`source` (`log:` / `api:` / `manual:`), `notes`.

## Контейнеры llama.cpp (Arc и 890M)

```bash
ghcr.io/ggml-org/llama.cpp:full-intel    # только SYCL + CPU: Arc, без oneAPI в хосте
ghcr.io/ggml-org/llama.cpp:full-vulkan   # Arc и 890M; для MXFP4 (gpt-oss) — единственный путь
```

Обязательно `-v <dir>:/models:ro,z` (SELinux) и `-dev Vulkan0|Vulkan1` при двух картах:
`Vulkan0` — Arc, `Vulkan1` — 890M (проверять `--list-devices`). Symlink'и на Ollama-блобы
резолвятся в реальный путь — иначе внутри контейнера их не видно.

## Чья цифра

- `source: api:generate` / `api:tags` — живой замер, идёт в сравнительные таблицы;
- `source: log:<файл>` — разбор чужого лога другой методикой — в таблицы со сноской;
- `source: manual:estimate` — оценка, в сравнение не берётся.

## Состояние на 2026-12-13 (вечер)

| origin | что | записи |
|---|---|---|
| `win-ollama` | Windows, Ollama Vulkan/ROCm, 890M; разбор `server*.log` 10–13.12.2026 | 95 |
| `bazzite-linux` | Linux: 890M и Arc B580 × Ollama / SYCL / Vulkan, промпты «список» и «код» | 45 |
| `quality.jsonl` | 4 модели × 6 задач | 4 |

Пробелы — в `COVERAGE.md`: Arc под Windows, GTX 1080 под Windows (Linux её не видит на шине),
flint (не качаем), qwen4 (36 ГБ, риск hang), macOS.
