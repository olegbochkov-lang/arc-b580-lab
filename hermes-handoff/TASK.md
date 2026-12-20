# Задание для Hermes на Bazzite: локальные LLM на 890M и Arc B580

Машина: Ryzen AI 9 HX PRO 370, Radeon 890M (iGPU), Intel Arc B580 12 ГБ (OCuLink),
64 ГБ DDR5, Bazzite. Это продолжение работы Hermes с Windows-стороны (срез 2026-12-20).

Приватный репозиторий `hermes-skills` без токена не читается, поэтому скиллы, задание и
сырые данные выложены публично в `olegbochkov-lang/arc-b580-lab`, каталог `hermes-handoff/`.

## 0. Что где лежит

| Путь в пакете | Что это |
|---|---|
| `skills/system/local-llm-engine-bringup/` | скилл: порядок «silicon → enumeration → fit → install → measure», движки (Ollama, llama.cpp SYCL/Vulkan, Strata, LM Studio, Magnitude, baseRT), Arc B580, общий склад моделей |
| `skills/autonomous-ai-agents/ollama-igpu-benchmark/` | методика замеров, `references/all-stands-matrix.md` — сводка по всем стендам |
| `bench/` | `PROMPT.md` (задание-методика), `README.md` (формат и правила), `COVERAGE.md` (пробелы), `RESULTS.md` (сводка), скрипты и `data/` |
| `README.md` | установка пакета и возврат результата |

## 1. Поставить пакет (токен не нужен)

```bash
git clone https://github.com/olegbochkov-lang/arc-b580-lab.git ~/arc-b580-lab
mkdir -p ~/.hermes/skills
cp -r ~/arc-b580-lab/hermes-handoff/. ~/.hermes/skills/
ls ~/.hermes/skills/system/local-llm-engine-bringup/SKILL.md ~/.hermes/skills/bench/PROMPT.md
```

Если `~/.hermes/skills` — клон приватного `hermes-skills`, скопированное станет локальными
правками этого клона: не коммить и не пуш их в `hermes-skills`, пакет живёт отдельно.

## 2. Прочитать до любых действий

1. `~/.hermes/skills/system/local-llm-engine-bringup/SKILL.md` — целиком; затем references по
   тому, что есть на машине: `intel-arc-linux-inference.md`, `intel-arc-xe2.md`,
   `magnitude-engine.md`, `strata-engine.md`, `baseRT-windows-890m.md`,
   `shared-model-store.md`, `pcie-link-diagnosis.md`.
2. `~/.hermes/skills/autonomous-ai-agents/ollama-igpu-benchmark/references/all-stands-matrix.md`
   — что уже измерено (Linux 13.12.2026 и Windows).
3. `~/.hermes/skills/bench/README.md` — правила замеров (иначе цифры несравнимы) и формат
   JSONL; `COVERAGE.md` — чего не хватает.

Числа в `RESULTS.md`/матрице на дату 2026-12-13; более поздние замеры Windows (Magnitude,
baseRT, Arc под Windows) — в references скилла `local-llm-engine-bringup`.

## 3. Данные

`~/.hermes/skills/bench/data/`:

- `bazzite-linux.jsonl` + `.host.json` — 45 строк, Linux, 890M и Arc, Ollama/SYCL/Vulkan (13.12);
- `win-ollama.jsonl` — 95 строк, Windows, 890M, разбор логов Ollama (10–13.12);
- `win-desktop.jsonl` — Windows, десктопные клиенты;
- `quality.jsonl`, `quality_hard_summary.json`, `quality_hard_3reps.json` — качество ответов.

## 4. Задание

Основное — выполнить `bench/PROMPT.md` (шаги 1–7) для этой машины, с поправками:

1. `origin` — `<hostname>-<os>`, например `bazzite-hx370`.
2. **Шаг 6 `git push` в `~/.hermes/skills` заменить**: результат положить в
   `~/arc-b580-lab/hermes-handoff/out/` — `<origin>.jsonl`, `<origin>.host.json`, `summary.md`.
   Если клонированный `~/arc-b580-lab` доступен на запись в GitHub (есть токен) — сделать
   коммит и push в ветку `main`; если нет — оставить файлы в `out/` и сообщить путь.
3. Если смонтирован общий NTFS-раздел `Models` (или внешний диск с `migrate/`) — скопировать
   `out/` туда же в `hermes-handoff-out/` и указать путь.
4. Ничего не скачивать и не устанавливать ради замера — только то, что уже на диске
   (правило `PROMPT.md`). Модель больше VRAM — только с `-ncmoe`, иначе риск Xe-hang.

Если на машине уже стоят эти движки — дополнительно зафиксировать их по тем же правилам
(без установки):

- **Ollama**: 890M и Arc B580 (Vulkan), актуальная версия и модели, `ctx 65536`;
- **Magnitude CLI**: есть ли бинарь под Linux, стартует ли на Arc/890M; сравнить с Ollama
  (Windows-числа — `references/magnitude-engine.md` и `ollama-igpu-benchmark/references/magnitude-vs-ollama.md`);
- **Strata**, **baseRT**, **llama.cpp** (SYCL/Vulkan в контейнерах) — если присутствуют.

Чего на машине нет — записать в `summary.md` как структурный пробел: «на <host> нет
<движка/модели>, замер не выполнен», без догадок и оценок.

## 5. Что вернуть

1. `~/arc-b580-lab/hermes-handoff/out/summary.md` — 5–8 строк: origin, сколько записей,
   движки/модели/устройства, что не удалось и почему.
2. Список файлов `out/` с размерами.
3. Подтверждение, что существующие файлы в `bench/data/` не изменялись (только дополнялись
   новыми `<origin>.*`).

Секретов в пакете нет. Не вставлять свои токены/ключи в файлы репозитория и не печатать их.
