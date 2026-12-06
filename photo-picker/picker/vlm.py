"""LM Studio (OpenAI 相容 API) 視覺模型評分。

Phase A: response_format json_schema（400/422 → 降級 json_object）；
穩定 vlm_prompt_hash（PROMPT + schema）；文字 JSON 仍可 parse_reply。
"""
from __future__ import annotations

import base64
import hashlib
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

# Canonical JSON Schema for chat/completions response_format (and prompt_hash material).
SCORE_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "score": {"type": "number"},
        "people": {"type": "integer"},
        "smiling": {"type": "boolean"},
        "eyes_closed": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["score", "people", "smiling", "eyes_closed", "reason"],
    "additionalProperties": False,
}

_RESPONSE_FORMAT_JSON_SCHEMA: dict = {
    "type": "json_schema",
    "json_schema": {
        "name": "photo_score",
        "schema": SCORE_JSON_SCHEMA,
        "strict": True,
    },
}

_RESPONSE_FORMAT_JSON_OBJECT: dict = {"type": "json_object"}


def vlm_prompt_hash() -> str:
    """SHA-256 of prompt template + schema; first 12 hex chars (stable cache key)."""
    material = PROMPT + "\n" + json.dumps(SCORE_JSON_SCHEMA, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]


class VLM:
    def __init__(self, cfg: dict):
        c = cfg["lmstudio"]
        self.url = c["url"].rstrip("/")
        self.default_model = c["model"]
        self.client = httpx.Client(timeout=httpx.Timeout(c["timeout"], connect=5))
        self.prompt_hash = vlm_prompt_hash()

    def models(self) -> list[str]:
        r = self.client.get(f"{self.url}/models", timeout=5)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if "embed" not in m["id"].lower()]

    def score(self, model: str, jpg_bytes: bytes) -> tuple[float, dict]:
        b64 = base64.b64encode(jpg_bytes).decode()
        base_payload = {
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
        # Prefer json_schema; on 400/422 degrade to json_object; then bare (text JSON).
        # Format unsupported is handled inside this method — caller must not burn vlm_tries for it.
        text = self._chat_completions(base_payload)
        return parse_reply(text)

    def _chat_completions(self, base_payload: dict) -> str:
        attempts = (
            {**base_payload, "response_format": _RESPONSE_FORMAT_JSON_SCHEMA},
            {**base_payload, "response_format": _RESPONSE_FORMAT_JSON_OBJECT},
            base_payload,  # text-only JSON via PROMPT
        )
        last: httpx.Response | None = None
        for i, payload in enumerate(attempts):
            r = self.client.post(f"{self.url}/chat/completions", json=payload)
            last = r
            if r.status_code in (400, 422) and i < len(attempts) - 1:
                # Unsupported response_format — try next; do not surface as hard failure yet.
                continue
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        assert last is not None
        last.raise_for_status()
        return last.json()["choices"][0]["message"]["content"]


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
