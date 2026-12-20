# hermes-handoff — пакет для Hermes на Bazzite

Публичная копия рабочих материалов Hermes на Windows (срез 2026-12-20):

- `skills/` — скиллы Hermes: `system/local-llm-engine-bringup` (как поднять и измерить
  локальную модель на конкретной карте: Ollama, llama.cpp, Strata, Magnitude, baseRT,
  Intel Arc B580, общий склад моделей) и `autonomous-ai-agents/ollama-igpu-benchmark`
  (методика замеров и сводка по всем стендам).
- `bench/` — инструменты замеров (`collect.py`, `run_matrix.py`, `quality_check.py`),
  сырые данные (`data/*.jsonl`), сводки `RESULTS.md` / `COVERAGE.md` и готовое задание
  `PROMPT.md`.
- `TASK.md` — задание для Hermes на Bazzite: что прочитать, что измерить и как вернуть
  результат.

Репозиторий публичный — токен не нужен. Секретов и ключей в пакете нет.

## Поставить на Bazzite

```bash
git clone https://github.com/olegbochkov-lang/arc-b580-lab.git ~/arc-b580-lab
mkdir -p ~/.hermes/skills
cp -r ~/arc-b580-lab/hermes-handoff/. ~/.hermes/skills/
```

Раскладка после копирования совпадает с той, на которую рассчитаны команды в `bench/*.py`
и `bench/PROMPT.md`:

```
~/.hermes/skills/
  system/local-llm-engine-bringup/SKILL.md
  autonomous-ai-agents/ollama-igpu-benchmark/SKILL.md
  bench/PROMPT.md  bench/run_matrix.py  bench/data/...
```

Проверка:

```bash
ls ~/.hermes/skills/system/local-llm-engine-bringup/SKILL.md ~/.hermes/skills/bench/PROMPT.md
```

Если `~/.hermes/skills` — это клон приватного `hermes-skills`, скопированные файлы окажутся
локальными правками этого клона. Ничего не коммить и не пуш в `hermes-skills` без разрешения
владельца — пакет живёт отдельно, в `arc-b580-lab`.

## Вернуть результат

Положить артефакты в `~/arc-b580-lab/hermes-handoff/out/`:

- `<origin>.jsonl` — замеры (формат в `bench/README.md`);
- `<origin>.host.json` — паспорт машины;
- `summary.md` — 5–8 строк: origin, сколько записей, движки/модели/устройства, что не
  удалось и почему.

Пушить в `arc-b580-lab` можно только при наличии доступа на запись; без него — оставить файлы
в `out/` и передать путь (или скопировать на общий NTFS-раздел `Models`, если он смонтирован).
