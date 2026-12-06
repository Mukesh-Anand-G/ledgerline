"""Client for any OpenAI-compatible /chat/completions endpoint.

Works with OpenAI, Gemini's OpenAI-compatible endpoint, Groq, OpenRouter, LiteLLM, vLLM and local
Ollama (OPENAI_BASE_URL=http://localhost:11434/v1, no key needed).
"""
from __future__ import annotations

import time

import httpx

from .base import LLMResponse

_SHARED_CLIENT: httpx.Client | None = None


def _get_http_client(timeout: float) -> httpx.Client:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
        _SHARED_CLIENT = httpx.Client(timeout=timeout)
    return _SHARED_CLIENT


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        model: str,
        timeout: float = 60.0,
        fallback_model: str | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.fallback_model = fallback_model

    def _call_model(self, model_name: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        started = time.monotonic()
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        client = _get_http_client(self.timeout)
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    timeout=self.timeout,
                    json={
                        "model": model_name,
                        "max_tokens": max_tokens,
                        "temperature": 0.0,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": prompt},
                        ],
                    },
                )
                if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                response.raise_for_status()
                body = response.json()
                usage = body.get("usage") or {}
                return LLMResponse(
                    text=body["choices"][0]["message"]["content"] or "",
                    model=model_name,
                    input_tokens=usage.get("prompt_tokens", 0),
                    output_tokens=usage.get("completion_tokens", 0),
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(0.5 * (2**attempt))
        assert last_err is not None
        raise last_err

    def complete(self, system: str, prompt: str, max_tokens: int = 2000) -> LLMResponse:
        try:
            return self._call_model(self.model, system, prompt, max_tokens)
        except Exception:
            if self.fallback_model and self.fallback_model != self.model:
                return self._call_model(self.fallback_model, system, prompt, max_tokens)
            raise
