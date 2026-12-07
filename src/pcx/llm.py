"""Small, provider-switchable LLM client (chosen by configuration, not code).

LLM_PROVIDER = openai     -> any OpenAI-compatible /chat/completions API (OpenAI, Gemini's OpenAI
                             endpoint, OpenRouter, Groq, a local Ollama ...). LLM_BASE_URL changes the host.
             = anthropic  -> Anthropic Messages API
             = mock       -> no network; returns a rule-based answer (tests, demos, no key)
Timeouts and retries with back-off are built in. Errors never contain the key.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

import httpx


class LLMError(RuntimeError):
    pass


class LLMAuthError(LLMError):
    pass


class LLMBadRequest(LLMError):
    """HTTP 400: the request itself is wrong - retrying the same request never helps."""


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    seconds: float
    model: str
    provider: str


class LLMClient:
    def __init__(self, provider: str, api_key: str | None, model: str, base_url: str | None = None,
                 timeout: float = 30, retries: int = 2, mock_fn=None):
        self.provider = (provider or "openai").lower()
        self.api_key = api_key or ""
        self.model = model
        self.base_url = base_url
        self.timeout = timeout
        self.retries = retries
        self.mock_fn = mock_fn

    @classmethod
    def from_settings(cls, s, mock_fn=None) -> "LLMClient":
        return cls(s.get("LLM_PROVIDER"), s.get("LLM_API_KEY"), s.get("LLM_MODEL"), s.get("LLM_BASE_URL"),
                   float(s.get("LLM_TIMEOUT_SECONDS", "30")), int(s.get("LLM_MAX_RETRIES", "2")), mock_fn)

    def complete(self, system: str, user: str, max_tokens: int = 1500) -> LLMResult:
        start = time.monotonic()
        if self.provider in ("mock", "none"):
            text = self.mock_fn(user) if self.mock_fn else "{}"
            return LLMResult(text, len(system + user) // 4, len(text) // 4, time.monotonic() - start, "mock", "mock")
        if not self.api_key:
            raise LLMAuthError("no AI service key configured")
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                if self.provider == "anthropic":
                    return self._anthropic(system, user, max_tokens, start)
                return self._openai(system, user, max_tokens, start)
            except (LLMAuthError, LLMBadRequest):
                raise
            except (httpx.TimeoutException, httpx.TransportError, LLMError) as exc:
                last = exc
                if attempt < self.retries:
                    time.sleep(min(2 ** attempt, 4))
        raise LLMError(f"AI service unavailable after {self.retries + 1} attempts: {type(last).__name__}: {_safe(str(last))}")

    def _post(self, url: str, headers: dict, body: dict) -> dict:
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(url, headers=headers, json=body)
        if r.status_code in (401, 403):
            raise LLMAuthError("the AI service rejected the key (401/403)")
        if r.status_code == 429 or r.status_code >= 500:
            raise LLMError(f"AI service returned HTTP {r.status_code}")
        if r.status_code >= 400:
            raise LLMBadRequest(f"AI service returned HTTP {r.status_code}: {_safe(r.text[:300])}")
        return r.json()

    def _openai(self, system, user, max_tokens, start) -> LLMResult:
        """OpenAI-compatible chat completions. Newer OpenAI models want 'max_completion_tokens' and
        may refuse 'temperature'; older/compatible APIs want 'max_tokens'. Adapt once, then remember."""
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        token_param = getattr(self, "_token_param", "max_completion_tokens")
        use_temperature = getattr(self, "_use_temperature", True)
        for _ in range(3):
            body = {"model": self.model, token_param: max_tokens,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if use_temperature:
                body["temperature"] = 0
            try:
                data = self._post(f"{base}/chat/completions", {"Authorization": f"Bearer {self.api_key}"}, body)
                break
            except LLMBadRequest as exc:
                msg = str(exc)
                if "temperature" in msg and use_temperature:
                    use_temperature = False
                elif "max_tokens" in msg or "max_completion_tokens" in msg:
                    token_param = "max_tokens" if token_param == "max_completion_tokens" else "max_completion_tokens"
                else:
                    raise
        else:
            raise LLMBadRequest("AI service rejected the request parameters")
        self._token_param, self._use_temperature = token_param, use_temperature
        usage = data.get("usage") or {}
        text = data["choices"][0]["message"].get("content") or ""
        if not text.strip():
            raise LLMError("AI service returned an empty answer (raise the token limit for reasoning models)")
        return LLMResult(text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                         time.monotonic() - start, self.model, "openai")

    def _anthropic(self, system, user, max_tokens, start) -> LLMResult:
        base = (self.base_url or "https://api.anthropic.com").rstrip("/")
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": 0, "system": system,
                "messages": [{"role": "user", "content": user}]}
        data = self._post(f"{base}/v1/messages", {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, body)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage") or {}
        return LLMResult(text, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                         time.monotonic() - start, self.model, "anthropic")

    def test_key(self) -> tuple[bool, str]:
        """One tiny request, used by the first-run pop-up's Test key button."""
        try:
            self.retries = 0
            self.complete("Reply with the word OK.", "ping", max_tokens=200)
            return True, "Key works."
        except LLMAuthError as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001 - shown to the user in plain words
            return False, f"Could not reach the AI service: {_safe(str(exc))[:200]}"


def _safe(text: str) -> str:
    """Remove anything that looks like a key from error text."""
    import re
    return re.sub(r"(sk-|key-|AIza)[A-Za-z0-9_\-]{8,}", "[redacted]", text or "")


def extract_json(text: str) -> dict:
    """Models sometimes wrap JSON in ``` fences or add a sentence; take the outermost object."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):]
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the AI answer")
    return json.loads(t[start:end + 1])
