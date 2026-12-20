# Инструкция: замеры на Windows-машине (пошагово, копировать в git-bash)

Задача: заполнить колонки `Win · 890M`, `Win · GTX 1080`, `Win · Arc B580` в `bench/COVERAGE.md`
по той же методике, что на Linux (ответы 400 токенов, один движок за раз), и прогнать качество.
Время 40–60 минут. **Ничего не скачивать и не устанавливать** — мерим только то, что уже стоит.

Всё выполняется в **git-bash** (Пуск → Git Bash). Пути с кириллицей (`.hermes`, `Олег`) в кавычках.

---

## 0. Подготовка и проверка (5 минут)

```bash
cd ~/.hermes/skills && git pull --rebase && git log --oneline -1
python --version || py -3 --version
ollama --version
```

Если `python` — заглушка Microsoft Store, дальше везде заменяй `python` на `py -3`.

Ollama должна отвечать (если нет — запусти Ollama из трея, дождись иконки):

```bash
curl -s http://127.0.0.1:11434/api/version
```

Список моделей — запомни, что реально есть:

```bash
ollama list
```

Ожидаемо на этой машине: `gemma4:12b-it-qat`, `ornith-1.5:35b`, `ornith-1.5:9b`,
возможно `qwen38-9b-unc`, `qwen38-27b-abl`. **Если модели нет — пропускай её, не качай.**

Проверка карт:

```bash
powershell -NoProfile -Command "Get-CimInstance Win32_VideoController | Select Name,DriverVersion"
powershell -NoProfile -Command "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader"
```

`nvidia-smi` падает → GTX 1080 не подключена, шаг 3 пропускаем. Arc B580 в списке есть → шаг 4
имеет смысл.

---

## 1. Паспорт машины и разбор старых логов (5 минут, ничего не грузит)

```bash
python ~/.hermes/skills/bench/collect.py --origin win-desktop --api
```

Что должно появиться: `bench/data/win-desktop.host.json` (CPU, RAM, карты, версия Ollama) и
`bench/data/win-desktop.jsonl` (замеры, вытащенные из `%LOCALAPPDATA%\Ollama\server*.log`).

Проверка:

```bash
ls -la ~/.hermes/skills/bench/data/ | grep win-desktop
```

---

## 2. Скорость: встройка Radeon 890M (15 минут)

Одна команда, 4 модели подряд. Скрипт сам выгружает модель между стендами.

```bash
python ~/.hermes/skills/bench/run_matrix.py \
  --out ~/.hermes/skills/bench/data/win-desktop.jsonl \
  --ctx 8192 --gen-tokens 400 \
  --model gemma4:12b-it-qat --model ornith-1.5:35b --model ornith-1.5:9b \
  --stand "ollama-igpu|http://127.0.0.1:11434|Radeon 890M"
```

Если каких-то моделей нет — убери их из `--model` (скрипт на отсутствующей модели просто запишет
ошибку, это не страшно, но грязнее).

Пока идёт — в втором окне git-bash полезно смотреть, что реально загрузилось:

```bash
curl -s http://127.0.0.1:11434/api/ps
```

**Ожидаемые цифры для сверки** (400 токенов, ctx 8192): ornith-1.5:35b ≈ 21–25 tok/s,
ornith-1.5:9b ≈ 11–15, gemma4:12b ≈ 10–19. Если получил 40–60 у dense-9B — это MTP-драфтер на
предсказуемом тексте, так и записывай (в данных есть поле `prompt_kind`).

---

## 3. Скорость: GTX 1080 (15 минут, если карта подключена)

Второй сервер на отдельном порту, основной не трогаем:

```bash
export OLLAMA_HOST=127.0.0.1:11435
export OLLAMA_LLM_LIBRARY=cuda_v12
export OLLAMA_MODELS="$USERPROFILE/.ollama/models"
export OLLAMA_CONTEXT_LENGTH=8192
"$LOCALAPPDATA/Programs/Ollama/ollama.exe" serve
```

`cuda_v12` — единственный раннер с sm_61; `cuda_v13` карту молча пропускает.

Проверка в другом окне, что сервер поднялся и видит карту:

```bash
curl -s http://127.0.0.1:11435/api/version
curl -s http://127.0.0.1:11435/api/ps
```

Замеры (по 2 модели, `--num-gpu 14` — оптимум для 8 ГБ):

```bash
python ~/.hermes/skills/bench/run_matrix.py \
  --out ~/.hermes/skills/bench/data/win-desktop.jsonl \
  --ctx 8192 --gen-tokens 400 --num-gpu 14 \
  --model ornith-1.5:35b --model ornith-1.5:9b \
  --stand "ollama-1080|http://127.0.0.1:11435|GTX 1080"
```

И один контрольный прогон-ловушка (должно быть плохо — это и есть вывод):

```bash
python ~/.hermes/skills/bench/run_matrix.py \
  --out ~/.hermes/skills/bench/data/win-desktop.jsonl \
  --ctx 8192 --gen-tokens 400 --num-gpu 99 \
  --model ornith-1.5:35b \
  --stand "ollama-1080|http://127.0.0.1:11435|GTX 1080"
```

**Ожидаемо:** `num_gpu 14` → ~19 tok/s, `num_gpu 99` → ~2 tok/s (WDDM-своп), 9B на 1080 → ~27 tok/s.

Остановить второй сервер после шага: `Ctrl+C` в его окне.

---

## 4. Скорость: Intel Arc B580 под Windows (10 минут, если карта есть)

Третий сервер, прибитый к дискретной карте (iGPU выключаем — иначе Ollama выберет её по объёму
свободной памяти):

```bash
export OLLAMA_HOST=127.0.0.1:11436
export OLLAMA_IGPU_ENABLE=0
export OLLAMA_VULKAN=1
export OLLAMA_CONTEXT_LENGTH=8192
export OLLAMA_MODELS="$USERPROFILE/.ollama/models"
"$LOCALAPPDATA/Programs/Ollama/ollama.exe" serve
```

Проверить, что выбрана именно Arc (в выводе сервера должна быть строка с `Intel(R) Arc(tm) B580`):

```bash
curl -s http://127.0.0.1:11436/api/version
```

Замеры:

```bash
python ~/.hermes/skills/bench/run_matrix.py \
  --out ~/.hermes/skills/bench/data/win-desktop.jsonl \
  --ctx 8192 --gen-tokens 400 \
  --model gemma4:12b-it-qat --model ornith-1.5:35b --model ornith-1.5:9b \
  --stand "ollama-arc|http://127.0.0.1:11436|Intel Arc B580"
```

Если Ollama карту не видит или сервер падает — **не лечить драйверы**, просто зафиксировать в
ответе: «Arc под Windows не завелась, колонка остаётся пустой». Это тоже результат.

Остановить: `Ctrl+C`.

---

## 5. Качество (10 минут)

```bash
python ~/.hermes/skills/bench/quality_check.py --base http://127.0.0.1:11434 \
  --suite hard --model gemma4:12b-it-qat --model ornith-1.5:35b --model ornith-1.5:9b
```

Ожидаемая сверка с Linux: ornith-1.5:35b ≈ 5/8, ornith-1.5:9b ≈ 4–5/8, gemma4 ≈ 4/8. Совпадение
в пределах ±1 задачи = «карта не влияет на качество», это и надо подтвердить.

Если `gpt-oss:20b` вдруг есть в `ollama list` — добавь его отдельным вызовом с `--budget 4`.

---

## 6. Отправить в git (2 минуты)

```bash
cd ~/.hermes/skills
git add -A bench/
git commit -m "bench: замеры Windows (iGPU, 1080, Arc) + качество"
git pull --rebase
git push
git rev-parse HEAD; git ls-remote origin refs/heads/main
```

Две последние строки должны совпасть — это и есть доказательство, что данные уехали.

---

## 7. Чек-лист результата

- [ ] `bench/data/win-desktop.host.json` — паспорт с CPU/RAM/картами.
- [ ] `bench/data/win-desktop.jsonl` — строки с `engine` = `ollama-igpu`, `ollama-1080`, `ollama-arc`
      и `gen_tokens` ≈ 400 (а не 30–130, как в старых логах).
- [ ] `bench/data/quality.jsonl` — пополнился тремя моделями с `suite hard`.
- [ ] `git push` прошёл, HEAD == remote.
- [ ] В ответе — 5–8 строк: что померил, какие цифры, **чего не вышло** (нет карты, движок не
      стартовал, модели нет).

## 8. Что НЕ делать

- Не качать модели «чтобы померить» (flint, gpt-oss, qwen36 — по отдельному разрешению).
- Не мерить два больших движка одновременно — веса вытесняют друг друга.
- Не гнать 1024 токена ответа: короче 300 — числа врут.
- Не менять драйверы/BIOS ради Arc: если не завелась — фиксируем пробел и идём дальше.
- Не пушить с грязным деревом и не пушить в прерванном rebase.
