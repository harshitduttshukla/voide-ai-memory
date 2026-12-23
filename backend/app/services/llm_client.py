"""Local-only Ollama HTTP client with strict JSON schema validation and localhost enforcement."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

TModel = TypeVar("TModel", bound=BaseModel)

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LLMUnavailableError(RuntimeError):
    """Raised when local Ollama daemon is unreachable or model is unavailable."""


class InvalidLLMResponseError(RuntimeError):
    """Raised when Ollama returns invalid or unparseable JSON after retry."""


def _validate_local_url(base_url: str) -> str:
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if host not in _LOCAL_HOSTS:
        raise ValueError(
            f"Refusing non-local LLM endpoint '{base_url}'. Voide allows localhost Ollama only."
        )
    return base_url.rstrip("/")


def _extract_json_text(raw: str) -> str:
    cleaned = _THINK_RE.sub("", raw).strip()
    cleaned = _FENCE_RE.sub("", cleaned).strip()
    # If text wraps a JSON object, isolate outermost braces
    first = cleaned.find("{")
    last = cleaned.rfind("}")
    if first != -1 and last != -1 and last > first:
        return cleaned[first : last + 1]
    return cleaned


class LLMBackend(Protocol):
    async def check_health(self) -> dict[str, Any]: ...

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[TModel],
        model_name: str,
    ) -> tuple[TModel, float]: ...

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        model_name: str,
    ) -> tuple[str, float]: ...


class OllamaClient:
    """Async client communicating solely with local Ollama HTTP API."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout_sec: float = 120.0) -> None:
        self.base_url = _validate_local_url(base_url)
        self.timeout_sec = timeout_sec

    async def check_health(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                data = resp.json()
            models = [m.get("name") for m in data.get("models", []) if m.get("name")]
            return {"available": True, "models": models, "error": None}
        except Exception as exc:
            return {"available": False, "models": [], "error": str(exc)}

    async def _chat(self, payload: dict[str, Any]) -> str:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
                if resp.status_code == 404:
                    raise LLMUnavailableError(
                        f"Ollama model '{payload.get('model')}' not found. Run: ollama pull {payload.get('model')}"
                    )
                resp.raise_for_status()
                body = resp.json()
        except LLMUnavailableError:
            raise
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"Ollama unavailable at {self.base_url}: {exc}") from exc

        msg = body.get("message") or {}
        content = msg.get("content")
        if not isinstance(content, str):
            raise InvalidLLMResponseError("Ollama response missing message.content")
        return content

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[TModel],
        model_name: str,
    ) -> tuple[TModel, float]:
        schema = schema_model.model_json_schema()
        t0 = time.perf_counter()
        payload = {
            "model": model_name,
            "stream": False,
            "think": False,
            "format": schema,
            "options": {"temperature": 0.1, "num_ctx": 8192},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        raw = await self._chat(payload)
        candidate = _extract_json_text(raw)
        try:
            parsed = schema_model.model_validate_json(candidate)
            return parsed, time.perf_counter() - t0
        except (ValidationError, json.JSONDecodeError) as first_err:
            # Single repair attempt strictly enforcing schema without passing untrusted transcript again
            repair_payload = {
                "model": model_name,
                "stream": False,
                "think": False,
                "format": schema,
                "options": {"temperature": 0.0, "num_ctx": 4096},
                "messages": [
                    {
                        "role": "system",
                        "content": "Repair malformed JSON to satisfy the provided JSON schema strictly.",
                    },
                    {
                        "role": "user",
                        "content": f"Validation error: {first_err}\n\nMalformed JSON:\n{candidate}",
                    },
                ],
            }
            repaired_raw = await self._chat(repair_payload)
            repaired_candidate = _extract_json_text(repaired_raw)
            try:
                parsed = schema_model.model_validate_json(repaired_candidate)
                return parsed, time.perf_counter() - t0
            except (ValidationError, json.JSONDecodeError) as second_err:
                raise InvalidLLMResponseError(
                    f"LLM returned invalid structured JSON: {second_err}"
                ) from second_err

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        model_name: str,
    ) -> tuple[str, float]:
        t0 = time.perf_counter()
        payload = {
            "model": model_name,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.2, "num_ctx": 8192},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        raw = await self._chat(payload)
        cleaned = _THINK_RE.sub("", raw).strip()
        return cleaned, time.perf_counter() - t0
