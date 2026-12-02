from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import httpx

from ..config import Settings, settings


class LLMProvider(ABC):
    """Abstract interface for LLM completion providers."""

    @abstractmethod
    def complete(self, system: str, user: str) -> str:
        """Generate a completion for the given system and user prompts."""
        pass

    def complete_with_tools(
        self,
        system: str,
        user: str,
        tools: list[dict[str, Any]],
        tool_executor: Callable[[str, dict[str, Any]], str],
        max_steps: int = 4,
    ) -> str:
        """Bounded tool-calling loop; subclasses may override for native tool calling."""
        return self.complete(system, user)


class OpenAICompatibleProvider(LLMProvider):
    """Calls any OpenAI-compatible /chat/completions endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError(
                "LLM API key is required for OpenAICompatibleProvider (set MI_LLM_API_KEY)"
            )
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key.strip()
        self.timeout = timeout
        self._client = client

    def complete(self, system: str, user: str) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.0,
        }

        import time

        response: httpx.Response | None = None
        for attempt in range(3):
            if self._client is not None:
                response = self._client.post(url, headers=headers, json=payload)
            else:
                with httpx.Client(timeout=self.timeout) as client:
                    response = client.post(url, headers=headers, json=payload)
            if response.status_code not in (429, 503) or attempt == 2:
                break
            retry_after = response.headers.get("Retry-After")
            delay = float(2**attempt)
            if retry_after:
                try:
                    delay = min(10.0, max(0.0, float(retry_after)))
                except ValueError:
                    pass
            time.sleep(min(10.0, delay))

        assert response is not None
        if response.status_code != 200:
            raise RuntimeError(
                f"LLM API request failed with status {response.status_code}: {response.text}"
            )

        data = response.json()
        try:
            content = data["choices"][0]["message"]["content"]
            if content is None:
                return ""
            return content.strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Malformed LLM response format: {data}") from exc

    def complete_with_tools(
        self,
        system: str,
        user: str,
        tools: list[dict[str, Any]],
        tool_executor: Callable[[str, dict[str, Any]], str],
        max_steps: int = 4,
    ) -> str:
        import json
        import time

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        for _ in range(max(1, max_steps)):
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "tools": tools,
                "temperature": 0.0,
            }
            response: httpx.Response | None = None
            for attempt in range(3):
                if self._client is not None:
                    response = self._client.post(url, headers=headers, json=payload)
                else:
                    with httpx.Client(timeout=self.timeout) as client:
                        response = client.post(url, headers=headers, json=payload)
                if response.status_code not in (429, 503) or attempt == 2:
                    break
                time.sleep(float(2**attempt))
            assert response is not None
            if response.status_code != 200:
                raise RuntimeError(
                    f"LLM API request failed with status {response.status_code}: {response.text}"
                )
            msg = response.json()["choices"][0]["message"]
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                return str(msg.get("content") or "")
            messages.append(msg)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                result_str = tool_executor(name, args)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or ""),
                        "content": result_str,
                    }
                )
        return ""


class FakeProvider(LLMProvider):
    """Returns canned responses for offline unit tests without network calls."""

    def __init__(self, canned_response: str | Callable[[str, str], str] = "{}") -> None:
        self.canned_response = canned_response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if callable(self.canned_response):
            return self.canned_response(system, user)
        return self.canned_response


def get_llm_provider(settings_obj: Settings | None = None) -> LLMProvider:
    """Factory that instantiates an LLMProvider based on application settings."""
    cfg = settings_obj or settings
    provider_type = cfg.llm_provider.strip().lower()

    if provider_type in ("fake", "mock", "test"):
        return FakeProvider()

    if provider_type in ("real", "openai", "openai-compatible"):
        return OpenAICompatibleProvider(
            base_url=cfg.llm_base_url,
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
            timeout=cfg.llm_timeout_seconds,
        )

    raise ValueError(f"Unknown LLM provider configured: '{cfg.llm_provider}'")
