"""Prove a local multimodal model actually sees, instead of trusting its card.

Generates a deterministic two-shape image (blue rectangle + red ellipse), posts it to
Ollama's /api/generate as base64, prints decode speed and the answer, and fails if the
answer does not name both shapes.

Usage: python vision_probe.py [model] [base_url]
"""
import base64
import json
import pathlib
import sys
import urllib.request

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen4:35b-a3b"
BASE = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:11434"
PNG = pathlib.Path(__file__).with_name("shapes_control.png")
PROMPT = "Name the shapes you see and their colours. Two sentences, no preamble."


def make_image() -> None:
    if PNG.exists():
        return
    from PIL import Image, ImageDraw  # pillow only when the image must be built

    img = Image.new("RGB", (640, 320), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 280, 280], fill=(0, 90, 200))
    d.ellipse([340, 60, 600, 300], fill=(220, 40, 40))
    img.save(PNG)


def main() -> int:
    make_image()
    b64 = base64.b64encode(PNG.read_bytes()).decode()
    body = json.dumps({
        "model": MODEL,
        "prompt": PROMPT,
        "images": [b64],
        "stream": False,
        "keep_alive": "10m",
        "options": {"num_ctx": 32768, "num_predict": 200, "temperature": 0.2},
    }).encode()
    req = urllib.request.Request(BASE + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=900).read())

    n_eval = r.get("eval_count") or 0
    dur = (r.get("eval_duration") or 1) / 1e9
    answer = (r.get("response") or "").strip()
    print(f"model={MODEL} decode={n_eval / dur:.1f} tok/s tokens={n_eval} "
          f"load={(r.get('load_duration') or 0) / 1e9:.1f}s")
    print(f"answer: {answer[:600]}")

    low = answer.lower()
    ok = ("rectangle" in low or "square" in low) and ("ellipse" in low or "circle" in low or "oval" in low)
    ok = ok and ("blue" in low or "синий" in low) and ("red" in low or "красн" in low)
    print("VERDICT:", "sees the image" if ok else "NOT a real vision result — treat as text-only")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
