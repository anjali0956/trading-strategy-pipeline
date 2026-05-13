from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMResponse:
    provider: str
    model: str
    prompt: str
    content: str


class LLMClient:
    def __init__(self, provider: str | None = None, model: str | None = None) -> None:
        if provider:
            self.provider = provider
        elif os.getenv("OPENAI_API_KEY"):
            self.provider = "openai"
        else:
            self.provider = "mock"
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

    def complete_json(self, prompt: str) -> LLMResponse:
        if self.provider == "openai":
            return self._complete_openai(prompt)
        return LLMResponse(provider="mock", model="deterministic-mock", prompt=prompt, content="")

    def complete_text(self, prompt: str) -> LLMResponse:
        if self.provider == "openai":
            return self._complete_openai(prompt)
        return LLMResponse(provider="mock", model="deterministic-mock", prompt=prompt, content="")

    def _complete_openai(self, prompt: str) -> LLMResponse:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "Return exactly what the user asks for."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
        }
        request = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        return LLMResponse(provider="openai", model=self.model, prompt=prompt, content=content)
