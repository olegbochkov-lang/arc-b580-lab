# Матрица замеров через общий bench-репозиторий

Каталог репозитория на Windows: `%LOCALAPPDATA%\hermes\skills` (git), скрипты в `bench/`, данные в `bench/data/`. На Linux-машине тот же репозиторий под `~/.hermes/skills`. Данные копятся в общий набор, чтобы колонки разных машин были сопоставимы — поэтому замеры делать штатными скриптами, а не самописными.

## Порядок
1. `cd "$LOCALAPPDATA/hermes/skills" && git pull --rebase && git log --oneline -1` — перед работой; `pull --rebase` откажется, если в других каталогах скиллов есть незакоммиченные правки: тогда сначала `git stash`/коммит, либо просто не делать pull, если `git rev-list --count HEAD..origin/main` = 0.
2. Паспорт + разбор старых логов: `python bench/collect.py --origin <tag> --api` → `bench/data/<tag>.host.json` и `<tag>.jsonl`.
3. Поднять стенд под конкретную карту на отдельном порту (штатный `:11434` не трогать) и дождаться в его логе строки `inference compute` **плюс** ответа `/api/version`. Только после этого запускать матрицу.
4. `python bench/run_matrix.py --out bench/data/<tag>.jsonl --ctx 8192 --gen-tokens 400 --model A --model B --stand "<engine>|http://127.0.0.1:PORT|<человеческая метка>"` — фоновым процессом с notify, длина прогона на 3 моделях ~10 мин.
5. Качество: `python bench/quality_check.py --base http://127.0.0.1:PORT --suite hard --model A --model B` → дописывает строки в `bench/data/quality.jsonl`.
6. Погасить стенд, `git add bench/ && git commit`, затем `git push origin HEAD:main`; проверить `git rev-parse HEAD` == `git ls-remote origin refs/heads/main`.

## Стенды на одной машине
- Поле `engine` в JSONL берётся из `--stand`: `<engine>|<url>|<label>`. Одно железо — разные engine-метки (например `ollama-arc`, `ollama-igpu`), иначе строки не отличить.
- Дискретная карта: `OLLAMA_HOST=127.0.0.1:11436 OLLAMA_IGPU_ENABLE=0 OLLAMA_VULKAN=1 OLLAMA_CONTEXT_LENGTH=8192`.
- iGPU через ROCm: `OLLAMA_HOST=127.0.0.1:11437 OLLAMA_VULKAN=0 OLLAMA_CONTEXT_LENGTH=8192`.
- Порт `:11434` с tray-приложением на этой машине отдаёт **дискретную** карту, поэтому «iGPU-стенд на 11434» молча мерит Arc. Всегда отдельный сервер под iGPU.

## Подводные камни
- **Prefill из `run_matrix.py` нельзя сравнивать с разовым замером.** Длинный промпт там — повторяющийся филлер, и `pp_tok_s` выходит в разы ниже, чем на связной прозе того же объёма (Arc 9B: 320 против 2200 tok/s). Decode сопоставим, prefill — только внутри одной методики.
- `quality.jsonl` пишется без полей `origin`/`device`/`suite` — есть только `base`, `score`, `out_of`, `collect_at`. При нескольких машинах в одном файле привязку к железу фиксировать в тексте коммита.
- Обрыв прогона оставляет частичный JSONL: строки только дописываются, поэтому продолжать надо запуском с теми же `--stand` и только недостающими `--model`, а не с нуля.
- Пропавшая карта выглядит как PnP-устройство `Unknown` (призрак) при том, что в `Win32_VideoController` её нет, а `nvidia-smi` требует прав. Вывод — карта не подключена, колонку пропустить, драйверы не лечить: это результат замера, а не сбой.
- Просят «выключи комп» после ночного прогона — команду `shutdown` агент выполнить не может (жёсткий блоклист, обходов нет). Не искать обходной путь: погасить серверы, отдать итог и сказать пользователю выполнить `shutdown /s /t 0` самому.
