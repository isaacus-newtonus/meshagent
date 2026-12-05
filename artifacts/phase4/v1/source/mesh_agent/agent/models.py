"""Model-independent LLM interfaces and an offline scripted test double."""

from abc import ABC, abstractmethod
import json
import os
from typing import Any
from urllib.request import Request, urlopen

from ..errors import ModelOutputError


class ModelClient(ABC):
    name: str

    @abstractmethod
    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class ScriptedModel(ModelClient):
    name = "scripted"

    def __init__(self, responses: list[dict[str, Any]]):
        if not responses:
            raise ValueError("ScriptedModel requires at least one response")
        self.responses = list(responses)
        self.calls = 0

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        if self.calls >= len(self.responses):
            raise ModelOutputError("Scripted model has no remaining responses")
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        if not isinstance(response, dict):
            raise ModelOutputError("Scripted model response must be an object")
        return response


class OpenAICompatibleClient(ModelClient):
    """Minimal OpenAI-compatible client for local or remote JSON-output models."""

    name = "openai-compatible"

    def __init__(self, base_url: str | None = None, model: str | None = None,
                 api_key: str | None = None, timeout_s: float = 60.0):
        self.base_url = (base_url or os.environ.get("MESHAGENT_LLM_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.model = model or os.environ.get("MESHAGENT_LLM_MODEL")
        if not self.model:
            raise ValueError("MESHAGENT_LLM_MODEL or model must be configured")
        self.api_key = api_key or os.environ.get("MESHAGENT_LLM_API_KEY")
        self.timeout_s = timeout_s

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(f"{self.base_url}/chat/completions", data=json.dumps(payload).encode("utf-8"),
                          headers=headers, method="POST")
        try:
            with urlopen(request, timeout=self.timeout_s) as response:
                data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            result = json.loads(content)
        except Exception as error:
            raise ModelOutputError(f"Model request failed: {type(error).__name__}: {error}") from error
        if not isinstance(result, dict):
            raise ModelOutputError("Model response must be a JSON object")
        return result
