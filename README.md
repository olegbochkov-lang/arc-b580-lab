# План тестирования: Intel Arc B580 12 GB на Linux Mint

Локальный инференс MoE-моделей: Qwen3.8-Flash-Next (125B-A6B), Qwen4-35B-A3B, альтернативы.
Составлен 2026-12-13 по результатам разбора железа (Windows-сторона) и документации движков.

## 0. Стенд

| Компонент | Значение |
|---|---|
| CPU | AMD Ryzen AI 9 HX PRO 370, 12C/24T, AVX-512 |
| RAM | 59,6 ГБ = 2×32 ГБ DDR5-5600, двухканал (~70 ГБ/с реальных) |
| GPU | Intel Arc B580 12 ГБ (BMG-G21), Windows-драйвер 32.0.101.9175 |
| Диск 0 | Kingston 932 ГБ: SteamOS ×2, Bazzite, ESP 1 ГБ |
| Диск 1 | Micron 954 ГБ: Windows 700 ГБ + Linux-раздел 250 ГБ (предположительно Mint) |
| ОС теста | Linux Mint (проверить ядро и версию — см. Ф0) |

Модели кладём только на раздел с **≥ 90 ГБ** свободного места (NVMe).

## 1. Гипотезы

| # | Гипотеза | Как проверяем | Порог «подтвердилась» |
|---|---|---|---|
| H1 | 125B MoE (6B активных) на 12 ГБ VRAM + 60 ГБ RAM даёт 18–22 tok/s на нативном Linux | XeStrata, IQ2_XS | ≥ 18 tok/s, промпт 74k ≥ 14 tok/s |
| H2 | XeStrata на IQ3_S даёт 25–31 tok/s, но упирается в RAM (миррор ~44 ГБ) | XeStrata, IQ3_S | ≥ 25 tok/s без OOM/свопа |
| H3 | 35B-A3B — рабочая лошадка: 50–100 tok/s | ArcAngel / inferzero / llama.cpp SYCL | ≥ 50 tok/s |
| H4 | Если аплинк B580 = x4 Gen4 (eGPU), зеркальные сценарии падают в 1,5–2×, а VRAM-рецепты — нет | `lspci` LnkSta + сравнение Ф2 и Ф3 | разница Ф2/Ф3 vs эталон |

Ключевое ограничение, из-за которого всё считается по RAM, а не по VRAM: на драйвере `xe` у Strata/XeStrata **нет SSD-тира экспертов** (`STRATA_VERIFY_NO_HOST=1`) — каждый эксперт обязан лежать в VRAM или в pinned-мирроре RAM (`STRATA_MIRROR_MIB`), иначе движок отказывается стартовать. У XeStrata есть обходной `--mmap-experts` (файловый кеш ОС), но он стоит ~2× скорости.

## 2. Фазы

### Ф0. Диагностика — GO/NO-GO (10 минут)

```bash
git clone https://github.com/olegbochkov-lang/arc-b580-lab.git ~/arc-b580-lab
cd ~/arc-b580-lab && bash diag.sh | tee diag-$(date +%F-%H%M).log
```

Пороги:

| Проверка | Годно | Плохо → что делаем |
|---|---|---|
| `uname -r` | ≥ 6.12 (драйвер `xe` для Battlemage) | 6.8 → ставим HWE-ядро 6.14+ или стоп |
| `lspci` LnkSta на B580 | x4 Gen4 и выше | x1/x2 → выкидываем Strata, остаётся ArcAngel |
| `sycl-ls` | видит `Intel(R) Arc(TM) B580` | пусто → Level Zero/IGC не встали |
| `/dev/dri/renderD*` + группа `render` | доступ есть | нет → `usermod -aG render $USER` + релог |
| ReBAR | включён (BIOS: ReBAR + Above 4G, CSM off) | выключен → BIOS, без него Arc теряет десятки % |
| `df -h` на разделе моделей | ≥ 90 ГБ | меньше → только Ф1+Ф2 (22 ГБ) |

### Ф1. Валидация стека (20–30 минут)

Цель: убедиться, что Xe2 считает вообще, до скачивания 68 ГБ.

- llama.cpp с SYCL-бэкендом (`cmake -DGGML_SYCL=ON`, компилятор `icpx`), либо готовый пакет;
- модель: Qwen3-4B Q4_K_M (~2,5 ГБ), `llama-bench -p 512 -n 128`;
- для контроля: тот же прогон на CPU (`-ngl 0`).

Ожидание: **pp ≥ 800 tok/s, tg ≥ 35 tok/s**. Если tg < 15 — проблема в драйвере, дальше идти нет смысла.

### Ф2. Рабочая лошадка: Qwen4-35B-A3B (1–2 часа, ~20 ГБ)

Три кандидата, в этом порядке:

| Движок | Квант | Ожидание на B580 | Команда входа |
|---|---|---|---|
| ArcAngel | Q4_K_XL (рецепт на 12 ГБ) | **80–101 tok/s**, ctx 32–96k | `git clone https://github.com/itstxl/arcangel && cd arcangel && ./install.sh` |
| inferzero | IQ3_S | 57 tok/s | релизы проекта, `bin/runz` |
| llama.cpp SYCL | Q4_K_M + `-ncmoe 22` | 48 tok/s | собрать как в Ф1 |

Фиксируем: gen tok/s, pp tok/s, max ctx без OOM, VRAM.

### Ф3. Главный эксперимент: Qwen3.8-Flash-Next 125B (3–5 часов, 68 ГБ)

| Шаг | Квант | Размер | RAM+VRAM | Ожидание |
|---|---|---|---|---|
| 3.1 | IQ2_XS | 68 ГБ файл | 39,2 ГБ | **18–22 tok/s**, ctx 32–64k |
| 3.2 | IQ3_S (если RAM позволяет) | 76 ГБ | 54,8 ГБ | 25–31 tok/s, риск OOM |
| 3.3 | для сравнения: upstream Strata 0.2.x | тот же IQ3_S | — | ~11 tok/s (эталон PC Watch) |

Установка: XeStrata — OBS-репозиторий `home:MistVVKs:xestrata`, пакет `xestrata-free`, затем `xestrata --setup`. Дистрибутив Mint в списке OBS нет — ставим пакет для базы Ubuntu (noble для Mint 22.x, resolute для Mint 23) или Podman-контейнер.

Настройки, которые решают:
- KV: `int8`, контекст 32k → 64k → 128k, замер после каждого шага;
- RAM-бюджет (миррор экспертов): оставить системе 8 ГБ, остальное отдать миррору;
- если IGC 2.27–2.30 (коробочный в Ubuntu 26.04/Debian 13) — включить обход (`xestrata --setup` печатает команды) или Intel graphics PPA, иначе −10 % decode.

### Ф4. Опционально: альтернативные MoE

| Модель | Движок | Ожидание |
|---|---|---|
| gpt-oss-20b (3,6B активных, MXFP4) | llama.cpp SYCL | ~92 tok/s |
| Inkling 2 Mini (128 экспертов) | ArcAngel | 100+ tok/s, 52 при 90k ctx |
| Bonsai 2 27B ternary | SYCL-ветка | 42–90 tok/s |

## 3. Методика замеров (одна на все фазы)

1. Промпты: **A** — короткий (19 токенов), **B** — ~2 000 токенов, **C** — ~74 000 токенов.
2. 256 токенов, `temperature 0`, один и тот же текст-затравка.
3. Три прогона, берём медиану; первый — на холодном кеше ОС.
4. Пишем в `results/results.jsonl` (шаблон `results/template.jsonl`):

```json
{"date":"2026-12-14","phase":"3.1","engine":"xestrata","engine_ver":"0.2.23","model":"Qwen3.8-Flash-Next","quant":"IQ2_XS","ctx":32768,"kv":"int8","prompt":"A","gen_tok_s":21.0,"pp_tok_s":690,"ttft_ms":420,"vram_gb":11.2,"mirror_gb":28.4,"notes":""}
```

5. Каждый замер: `xpu-smi`/GUI движка для VRAM, `free -g` для RAM, `dmesg | tail` на device loss.

## 4. Бюджет

| Ресурс | Ф1 | Ф2 | Ф3 | Итого |
|---|---|---|---|---|
| Диск | 2,5 ГБ | 20 ГБ | 68 + 76 (опц.) | 90–170 ГБ |
| Время | 0,5 ч | 1–2 ч | 3–5 ч | 5–8 ч |
| Скачивание | 2,5 ГБ | 20 ГБ | 68–144 ГБ | ~90–165 ГБ |

## 5. Стоп-условия и известные грабли

| Симптом | Причина | Действие |
|---|---|---|
| B580 не видна, `xe` не грузится | ядро < 6.12 | HWE-ядро, иначе стоп |
| Карта есть, но `sycl-ls` пуст | нет Level Zero/IGC, не в группе `render` | `intel-opencl-icd libze1 libze-intel-gpu1`, `usermod -aG render` |
| Движок стартует, но «N experts are neither in VRAM nor mirrored» | миррор не покрывает модель | меньше квант (IQ2_XS/Q2_0) или `--max-context` вниз |
| Decode 5–10 tok/s вместо 20 | эксперты идут с SSD, а не из миррора | поднять `STRATA_MIRROR_MIB`, оставить системе 8 ГБ |
| −10 % decode | IGC 2.27–2.30 мисскомпилирует код для B-серии | Intel graphics PPA или Podman-сборка |
| Карта пропала после ребута | `pcie_aspm.policy=powersupersave` (кирпичит BMG на AMD root port) | `powersave` или `performance`, никогда `powersupersave` |
| `device loss` в dmesg | известный баг порта (issue #423) | зафиксировать, снизить ctx/квант |

## 6. Порядок и решение

- Ф0–Ф1 — **обязательно**; если любой порог Ф0 не проходит, 125B не трогаем.
- Ф2 — берём в работу победителя (ArcAngel, если встанет) как повседневную модель.
- Ф3 — только после Ф2: если x4-линк и IQ3_S не влезает, останавливаемся на IQ2_XS.
- Итог: таблица «движок × модель × квант → tok/s» в `results/README.md`.

## 7. Hermes на Mint

Репозиторий публичный, клонируется без авторизации:

```bash
git clone https://github.com/olegbochkov-lang/arc-b580-lab.git ~/arc-b580-lab
```

- `diag.sh` — диагностика (Ф0);
- `results/template.jsonl` — формат замеров;
- чтобы пушить результаты обратно: `gh auth login` (scope `repo`) либо прислать JSONL текстом.

## Источники цифр

- llamaperf, отчёт по B580 12 GB: Qwen3.8-Flash-Next IQ2_XS — 21,0 tok/s, 17,8 tok/s на 74 213 токенах промпта (Strata 0.1.40.4, INT8 KV, 256K ctx);
- PC Watch / Notebookcheck, октябрь 2026: B580 12 GB, IQ3_S — XeStrata 31,1 tok/s против Strata 0.2.1 10,9 tok/s;
- llamaperf, B580: Qwen4-35B-A3B — ArcAngel Q4_K_XL 101 tok/s, inferzero IQ3_S 57 tok/s, llama.cpp SYCL Q4_K_M 48 tok/s, LM Studio IQ4_XS 12,9 tok/s;
- документация Strata/XeStrata (`docs/INTEL.md`, `docs/DETAILS.md`): отсутствие SSD-тира на `xe`, RAM-миррор, IGC-обход.
