# Комплект моделей и размещение по картам

## Аудит инвентаря (что реально лежит и сколько занимает)

`/api/tags` даёт список и `size`, но не показывает дубли. Реальные манифесты Ollama 0.40.x —
в `~/.ollama/models/manifests-v2/**`; каталог `manifests/` содержит только часть (там остаются
старые/библиотечные теги), поэтому подсчёт по нему даёт неверный вес.

Считать по манифестам, собирая ВСЕ digest'ы рекурсивно (в новых манифестах они вложены
в конфиг/layers), и сопоставлять с `blobs/sha256-<digest>`:

```python
import json,os,glob,collections
man={}
for p in glob.glob('manifests-v2/**/*',recursive=True):
    if not os.path.isfile(p): continue
    blobs=set()
    def walk(o):
        if isinstance(o,dict):
            if isinstance(o.get('digest'),str): blobs.add(o['digest'].split(':')[-1])
            for v in o.values(): walk(v)
        elif isinstance(o,list):
            for v in o: walk(v)
    walk(json.load(open(p)))
    man[p.split('manifests-v2/')[-1]]=blobs
use=collections.Counter(b for bl in man.values() for b in bl)
```

**Дубль тега = одинаковый набор digest'ов.** Такой тег удаляется, но диска не возвращает —
не обещать освобождение места. Цифру «сколько вернёт удаление» брать как `sum(size блобов)`, а не `size` из `/api/tags`.

`/api/ps` → `size` — это загруженный буфер, а не вес модели на диске; не путать в таблицах.

## Какая карта под какую модель

| Класс модели | Куда | Замер |
|---|---|---|
| MoE 22–36 ГБ (3B активных), ctx 32–64k | iGPU (GTT 45+ ГБ) | 24 tok/s; буфер 19.9 ГиБ, KV 640 МиБ на 32k, свободно ~25 ГБ |
| dense 9B | Arc B580 | 60 tok/s (на iGPU 11) |
| dense/multimodal 12B | Arc B580 | 46 tok/s (на iGPU 8.6) |
| dense 27B | никуда: 3.9–5.4 tok/s, качество ниже 35B MoE | сносить |

Правила:
- Модель больше VRAM дискретки не «ускоряется» на ней: Ollama разложит слои в RAM, скорость как на iGPU. Ставить только туда, где влезает целиком.
- Ollama берёт одну карту по predicted size — при `OLLAMA_IGPU_ENABLE=1` 35B сама уезжает на iGPU; пин `OLLAMA_IGPU_ENABLE=0` нужен для моделей ≤ 12 ГБ.
- При двух GPU Ollama выводит vram-based default контекст (262144 при 103 ГиБ суммарно) — задавать `OLLAMA_CONTEXT_LENGTH` явно.
- Холодная загрузка 20+ ГБ ≈ 40 с → `OLLAMA_KEEP_ALIVE=30m`.

## Рабочая раскладка на два инстанса

Тяжёлый канал (Hermes/Telegram, длинный контекст) — дефолтный tray на :11434, отдаёт iGPU:

```
OLLAMA_CONTEXT_LENGTH=65536
OLLAMA_FLASH_ATTENTION=1
OLLAMA_KV_CACHE_TYPE=q8_0
OLLAMA_KEEP_ALIVE=30m
OLLAMA_MAX_LOADED_MODELS=2
```

Быстрый канал — второй процесс, пин Arc:

```
OLLAMA_HOST=0.0.0.0:11435 OLLAMA_IGPU_ENABLE=0 ollama serve
```

Алиасы агента: `local` → MoE 35B на :11434, `small` → 9B на :11435.

Держать ≤ 4 тегов + embedding-модель. Перед удалением проверять, что модель не обслуживает
алиас Hermes (`config.yaml` / `local-igpu` base_url) — иначе агент упадёт на первом запросе.

## Проверка после настройки

1. `curl -s :11434/api/ps` после одного запроса — сверить `size_vram` и `context_length`.
2. Грепнуть лог сервера: `selecting single GPU ... description=` показывает выбранную карту;
   `common_memory_breakdown_print` — буфер весов, KV и остаток GTT.
3. Замерить decode на `num_predict=128` минимум — первый токен включает прогрев.
