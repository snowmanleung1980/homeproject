"""LM Studio (OpenAI 相容 API) 視覺模型評分。"""
import base64
import json
import re

import httpx

PROMPT = (
    "You are helping a family choose the best photos from their phone albums. "
    "Look at this photo and rate it from 0 to 10.\n"
    "Good: people clearly visible, natural smiles, eyes open, nice composition and light, "
    "meaningful family moments (group shots, kids, celebrations, trips, nice scenery).\n"
    "Bad: blurry, eyes closed, awkward expressions, cluttered, too dark, screenshots, documents, receipts, "
    "random objects with no meaning.\n"
    "Reply with ONLY a JSON object, no other text:\n"
    '{"score": <number 0-10>, "people": <int>, "smiling": <true|false>, '
    '"eyes_closed": <true|false>, "reason": "<max 15 words>"}'
)


class VLM:
    def __init__(self, cfg: dict):
        c = cfg["lmstudio"]
        self.url = c["url"].rstrip("/")
        self.default_model = c["model"]
        self.client = httpx.Client(timeout=httpx.Timeout(c["timeout"], connect=5))

    def models(self) -> list[str]:
        r = self.client.get(f"{self.url}/models", timeout=5)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if "embed" not in m["id"].lower()]

    def score(self, model: str, jpg_bytes: bytes) -> tuple[float, dict]:
        b64 = base64.b64encode(jpg_bytes).decode()
        payload = {
            "model": model or self.default_model,
            "temperature": 0,
            "max_tokens": 200,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }
            ],
        }
        r = self.client.post(f"{self.url}/chat/completions", json=payload)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
        return parse_reply(text)


def parse_reply(text: str) -> tuple[float, dict]:
    text = text.strip()
    data = None
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            data = None
    if data is None:
        m2 = re.search(r'"?score"?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)', text)
        if not m2:
            raise ValueError(f"無法解析模型回覆: {text[:120]}")
        data = {"score": float(m2.group(1))}
    score = float(data["score"])
    return max(0.0, min(10.0, score)), data
