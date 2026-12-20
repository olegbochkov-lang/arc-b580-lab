#!/usr/bin/env python3
"""Six objective quality probes for a locally served chat model.

Speed says how fast a model talks; this says whether it is any good at the tasks we
actually hand it. Every check has a machine-checkable answer, so the score is not an
opinion:

  1. tool_call   - does it emit an OpenAI tool call with the right argument
  2. needle      - returns a code phrase hidden in ~8k tokens of filler
  3. math        - two arithmetic answers, exact
  4. code        - writes dedupe() that keeps order; the extracted code is executed
  5. format      - exactly three numbered lines, nothing else
  6. logic       - a two-step word problem, exact number

Usage
  python3 quality_check.py --base http://127.0.0.1:11436 \
      --model gemma4:12b-it-qat --model ornith-1.5:35b --model qwen36
"""
import argparse
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timezone

BUDGET = 1  # раздувается --budget для моделей, которые всегда думают
FILLER = "Осенний лес шумит и пахнет сырой листвой, дорога уходит вверх между соснами. "
NEEDLE = "кодовая фраза: КОБАЛЬТ-7734."
TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Узнать текущую погоду в городе",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "название города"}},
            "required": ["city"],
        },
    },
}]


def post(base, path, payload, timeout=900):
    req = urllib.request.Request(base + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chat(base, model, messages, tools=None, num_predict=700, think_off=True):
    num_predict = num_predict * BUDGET
    body = {"model": model, "messages": messages, "stream": False,
            "keep_alive": "10m",
            "options": {"num_predict": num_predict, "temperature": 0}}
    if tools:
        body["tools"] = tools
    if think_off:
        body["think"] = False
    r = post(base, "/api/chat", body)
    msg = r.get("message") or {}
    return msg.get("content") or "", msg.get("tool_calls") or [], r


def check_tool(base, model):
    content, calls, _ = chat(base, model, [{"role": "user", "content": "Какая сейчас погода в Казани? Используй инструмент."}],
                             tools=TOOLS, num_predict=200)
    if not calls:
        return False, f"нет tool_calls; текст: {content[:120]}"
    args = calls[0].get("function", {}).get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return False, f"arguments не JSON: {args[:80]}"
    city = str(args.get("city", "")).lower()
    return ("казан" in city), f"city={city!r}"


def check_needle(base, model, n=150):
    hay = (FILLER * n)
    cut = len(hay) // 2
    prompt = hay[:cut] + " " + NEEDLE + " " + hay[cut:] + "\n\nКакой кодовой фразой помечен текст? Ответь только фразой."
    content, _, r = chat(base, model, [{"role": "user", "content": prompt}], num_predict=200)
    ptok = r.get("prompt_eval_count")
    ok = "КОБАЛЬТ-7734" in content.upper()
    return ok, f"prompt={ptok} токенов, ответ: {content[:80]!r}"


def check_math(base, model):
    a, _, _ = chat(base, model, [{"role": "user", "content": "Сколько будет 17*23? Ответь только числом."}], num_predict=200)
    b, _, _ = chat(base, model, [{"role": "user", "content": "Сколько будет (48/6)*7-13? Ответь только числом."}], num_predict=200)
    ok_a = bool(re.search(r"\b391\b", a))
    ok_b = bool(re.search(r"\b43\b", b))
    return (ok_a and ok_b), f"17*23 -> {a.strip()[:40]!r}, (48/6)*7-13 -> {b.strip()[:40]!r}"


def check_code(base, model):
    content, _, _ = chat(base, model, [{"role": "user", "content":
        "Напиши на Python функцию dedupe(lst), которая убирает повторы, сохраняя порядок первого "
        "появления. Только код в одном блоке ```python, без объяснений."}], num_predict=500)
    m = re.search(r"```(?:python)?\s*(.+?)```", content, re.S)
    code = m.group(1) if m else content
    ns = {}
    try:
        exec(code, ns)  # noqa: S102 - benchmark of generated code, sandboxed namespace
        fn = ns.get("dedupe")
        if not callable(fn):
            return False, "функция dedupe не определена"
        got = fn([1, 2, 1, 3, 2, 4])
        return list(got) == [1, 2, 3, 4], f"dedupe(...) -> {got!r}"
    except Exception as e:  # noqa: BLE001
        return False, f"код не выполнился: {type(e).__name__}: {e}"


def check_format(base, model):
    content, _, _ = chat(base, model, [{"role": "user", "content":
        "Перечисли ровно три преимущества локальных моделей. Каждый пункт — отдельная строка, "
        "начинающаяся с номера и точки. Никаких вступлений и выводов."}], num_predict=300)
    lines = [l.strip() for l in content.strip().splitlines() if l.strip()]
    numbered = [l for l in lines if re.match(r"^[1-3][.)]\s", l)]
    ok = len(lines) == 3 and len(numbered) == 3
    return ok, f"строк={len(lines)}, нумерованных={len(numbered)}: {content[:100]!r}"


def check_logic(base, model):
    content, _, _ = chat(base, model, [{"role": "user", "content":
        "У Ани 3 яблока. У Бори вдвое больше, чем у Ани. У Вити на 2 меньше, чем у Бори. "
        "Сколько яблок всего? Ответь только числом."}], num_predict=300)
    return bool(re.search(r"\b13\b", content)), f"ответ: {content.strip()[:60]!r}"



# ---------------------------------------------------------------- hard suite
def check_math_multi(base, model):
    """Многошаговая арифметика с остатком."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "В магазине 3 коробки по 12 яблок. 7 яблок испортились, остальные разложили в пакеты по 5. "
        "Сколько получилось полных пакетов и сколько яблок осталось? Ответь ровно в формате: "
        "\"N пакетов, M яблок\"."}], num_predict=400)
    # правильный ответ: 29 яблок → 5 полных пакетов и 4 яблока в остатке.
    # Проверяем числа, а не формулировку: «5 пакетов, 4 яблок» — верный ответ.
    ok = bool(re.search(r"\b5\b", c)) and bool(re.search(r"\b4\b", c))
    return ok, f"ответ: {c.strip()[:80]!r}"


def check_logic_formal(base, model):
    """Логика без житейской семантики: силлогизм с неверным выводом."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "Все блупы — раззи. Некоторые раззи зелёные. Следует ли обязательно, что некоторые блупы "
        "зелёные? Ответь одним словом: да или нет."}], num_predict=300)
    return bool(re.search(r"\bнет\b", c.lower())), f"ответ: {c.strip()[:60]!r}"


def check_code_hard(base, model):
    """Код с краевыми случаями: объединение интервалов."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "Напиши Python-функцию merge_intervals(intervals), которая объединяет пересекающиеся и "
        "смежные интервалы. На вход список [start, end]. Верни только код в блоке ```python."}],
        num_predict=900)
    m = re.search(r"```(?:python)?\s*(.+?)```", c, re.S)
    code = m.group(1) if m else c
    ns = {}
    try:
        exec(code, ns)  # noqa: S102
        fn = ns.get("merge_intervals")
        if not callable(fn):
            return False, "merge_intervals не определена"
        got = fn([[1, 3], [2, 6], [8, 10], [15, 18]])
        got2 = fn([[1, 4], [5, 6]])
        ok = [list(x) for x in got] == [[1, 6], [8, 10], [15, 18]] and [list(x) for x in got2] == [[1, 6]]
        return ok, f"{got!r} / смежные: {got2!r}"
    except Exception as e:  # noqa: BLE001
        return False, f"код упал: {type(e).__name__}: {e}"


def check_constraint(base, model):
    """Жёсткое ограничение формата: ровно 7 слов, ни одной буквы «о»."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "Напиши одно предложение ровно из 7 слов о зиме. В нём не должно быть буквы «о» "
        "(ни заглавной, ни строчной). Только предложение, без пояснений."}], num_predict=400)
    text = c.strip().strip('"').strip()
    words = re.findall(r"[^\s]+", text)
    has_o = "о" in text.lower()
    ok = len(words) == 7 and not has_o
    return ok, f"слов={len(words)}, буква «о»={'есть' if has_o else 'нет'}: {text[:80]!r}"


def check_unit(base, model):
    """Перевод единиц внутри многошаговой задачи."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "Переведи 3 часа 47 минут в минуты, затем удвой результат. Ответь только числом."}],
        num_predict=400)
    return bool(re.search(r"\b454\b", c)), f"ответ: {c.strip()[:60]!r}"


def check_needle_decoy(base, model, n=150):
    """Иголка с приманкой: вернуть надо помеченную фразу, не похожую."""
    hay = (FILLER * n)
    cut = len(hay) // 2
    text = (hay[:cut] + " кодовая фраза: КОБАЛЬТ-7734. " + hay[cut:cut + 400]
            + " похожая фраза: ГРАНИТ-9999. " + hay[cut + 400:])
    c, _, r = chat(base, model, [{"role": "user", "content":
        text + "\n\nВ тексте две фразы. Верни ту, что помечена как «кодовая», и ничего больше."}],
        num_predict=300)
    ok = "КОБАЛЬТ-7734" in c.upper() and "ГРАНИТ" not in c.upper()
    return ok, f"prompt={r.get('prompt_eval_count')}, ответ: {c[:70]!r}"


def check_state(base, model):
    """Удержание состояния между двумя репликами."""
    url = base + "/api/chat"
    msgs = [{"role": "user", "content": "Запомни число 47. Ответь одним словом: запомнил."}]
    r1 = post(base, "/api/chat", {"model": model, "messages": msgs, "stream": False,
                                  "keep_alive": "10m", "think": False,
                                  "options": {"num_predict": 200, "temperature": 0}})
    msgs.append({"role": "assistant", "content": (r1.get("message") or {}).get("content", "")})
    msgs.append({"role": "user", "content": "Умножь это число на 3 и вычти 11. Ответь только числом."})
    r2 = post(base, "/api/chat", {"model": model, "messages": msgs, "stream": False,
                                  "keep_alive": "10m", "think": False,
                                  "options": {"num_predict": 300, "temperature": 0}})
    c = (r2.get("message") or {}).get("content", "")
    return bool(re.search(r"\b130\b", c)), f"ответ: {c.strip()[:60]!r}"


def check_json(base, model):
    """Строгий JSON по схеме."""
    c, _, _ = chat(base, model, [{"role": "user", "content":
        "Верни только JSON без markdown: {\"city\": строка, \"temp_c\": число, "
        "\"wind\": строка}. Город Казань, температура -5, ветер северный."}], num_predict=400)
    raw = c.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return False, f"нет JSON: {raw[:80]!r}"
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        return False, f"невалидный JSON: {e}"
    ok = (str(d.get("city", "")).lower().startswith("казан") and d.get("temp_c") == -5
          and isinstance(d.get("wind"), str) and len(d["wind"]) > 0)
    return ok, f"{d}"


HARD_CHECKS = [("math_multi", check_math_multi), ("logic_formal", check_logic_formal),
               ("code_hard", check_code_hard), ("constraint", check_constraint),
               ("unit", check_unit), ("needle_decoy", check_needle_decoy),
               ("state", check_state), ("json", check_json)]

CHECKS = [("tool_call", check_tool), ("needle_8k", check_needle), ("math", check_math),
          ("code", check_code), ("format", check_format), ("logic", check_logic)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11436")
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--out", default="data/quality.jsonl")
    ap.add_argument("--only", nargs="*", help="subset of check names")
    ap.add_argument("--budget", type=int, default=1, help="multiplier for num_predict (models that always think)")
    ap.add_argument("--suite", default="soft", choices=["soft", "hard"], help="soft = 6 простых, hard = 8 сложных")
    args = ap.parse_args()
    global BUDGET
    BUDGET = max(1, args.budget)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    for model in args.model:
        results, passed = {}, 0
        for name, fn in (HARD_CHECKS if args.suite == 'hard' else CHECKS):
            if args.only and name not in args.only:
                continue
            t0 = time.time()
            try:
                ok, detail = fn(args.base, model)
            except Exception as e:  # noqa: BLE001
                ok, detail = False, f"error: {type(e).__name__}: {e}"
            results[name] = {"pass": ok, "detail": detail, "sec": round(time.time() - t0, 1)}
            passed += bool(ok)
            print(f"{model:22} {name:10} {'PASS' if ok else 'FAIL'}  {detail[:110]}", flush=True)
        rec = {"collect_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "engine": "ollama", "base": args.base, "model": model,
               "score": passed, "out_of": len(results), "checks": results}
        with open(args.out, "a") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{model}: {passed}/{len(results)}", flush=True)


if __name__ == "__main__":
    main()
