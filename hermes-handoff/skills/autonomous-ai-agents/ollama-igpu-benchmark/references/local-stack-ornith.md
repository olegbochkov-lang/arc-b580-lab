# Итоговая локальная связка (Windows, 890M + GTX 1080)

Состояние после миграции с Qwen3.6 на Ornith-1.5. Qwen и Strata удалены полностью.

## Ollama, два сервера

| Порт | Бэкенд | Модель | Назначение | decode |
|---|---|---|---|---|
| `:11434` | Vulkan iGPU 890M | `ornith-1.5:35b` (22,6 ГБ) | основной агент, 65k | 24,1–24,7 tok/s |
| `:11435` | `OLLAMA_LLM_LIBRARY=cuda_v12` | `ornith-1.5:9b` | быстрый контур, 32k | 27,8 tok/s |

Второй сервер запускать так (первый при этом не трогать):

```bash
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_LLM_LIBRARY=cuda_v12 \
OLLAMA_MODELS="C:/Users/<user>/.ollama/models" ollama serve
```

`cuda_v12` — единственный раннер с sm_61; `cuda_v13` собран без Pascal и GTX 1080 не увидит.

## Hermes

```yaml
model:
  aliases:
    local: local-igpu/ornith-1.5:35b
    q36:   local-igpu/ornith-1.5:35b
    small: local-small/ornith-1.5:9b
providers:
  local-igpu:  { base_url: http://127.0.0.1:11434/v1, models: [ornith-1.5:35b, nomic-embed-text:latest] }
  local-small: { base_url: http://127.0.0.1:11435/v1, models: [ornith-1.5:9b] }
```

## Правила, выведенные из замеров

- Dense 9B на iGPU бессмысленна (11,4 tok/s) — медленнее 35B MoE (24). Dense оправдана только целиком в VRAM.
- 35B на 8-гиговой дискретке не ускоряется: оптимум `num_gpu=14` даёт 19,5 против 24,7 на iGPU.
- 9B на 1080 держать в 32k контекста: на 65k модель занимает 7,68 ГБ при доступных ~7,5 ГБ — на грани WDDM-свопа.
- Strata (CUDA-движок Qwen, 31,7 tok/s при 12k) потеряла смысл: +25 % decode не окупают 5× меньший контекст и привязку к одной модели.
