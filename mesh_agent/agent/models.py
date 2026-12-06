"""Model-independent LLM interfaces and an offline scripted test double."""

from abc import ABC, abstractmethod
import http.client
import json
import os
import time
from typing import Any
from urllib.error import HTTPError, URLError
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
        self.last_response: dict[str, Any] | None = None

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        if self.calls >= len(self.responses):
            raise ModelOutputError("Scripted model has no remaining responses")
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        if not isinstance(response, dict):
            raise ModelOutputError("Scripted model response must be an object")
        self.last_response = response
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
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.last_response: dict[str, Any] | None = None

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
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
        last_error = None
        for attempt in range(3):
            try:
                with urlopen(request, timeout=self.timeout_s) as response:
                    data = json.loads(response.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                result = json.loads(content)
                usage = data.get("usage", {})
                self.prompt_tokens += int(usage.get("prompt_tokens", 0))
                self.completion_tokens += int(usage.get("completion_tokens", 0))
                break
            except HTTPError as error:
                last_error = error
                if error.code not in {502, 503, 504} or attempt == 2:
                    raise ModelOutputError(
                        f"Model request failed: {type(error).__name__}: {error}"
                    ) from error
            except (URLError, TimeoutError) as error:
                last_error = error
                if attempt == 2:
                    raise ModelOutputError(
                        f"Model request failed: {type(error).__name__}: {error}"
                    ) from error
            time.sleep(1.5 * (attempt + 1))
        else:
            raise ModelOutputError(f"Model request failed: {type(last_error).__name__}: {last_error}")
        if not isinstance(result, dict):
            raise ModelOutputError("Model response must be a JSON object")
        self.last_response = result
        return result


class OllamaClient(ModelClient):
    """Native Ollama chat client with structured JSON output."""

    name = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None,
                 timeout_s: float = 180.0, num_ctx: int | None = None):
        base_url = base_url or os.environ.get("MESHAGENT_LLM_BASE_URL", "http://localhost:11434")
        self.base_url = base_url.rstrip("/").removesuffix("/v1")
        self.model = model or os.environ.get("MESHAGENT_LLM_MODEL")
        if not self.model:
            raise ValueError("MESHAGENT_LLM_MODEL or model must be configured")
        self.timeout_s = timeout_s
        self.num_ctx = num_ctx or int(os.environ.get("OLLAMA_CONTEXT_LENGTH", "16384"))
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.last_response: dict[str, Any] | None = None

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": response_schema,
            "think": False,
            "options": {"num_ctx": self.num_ctx, "temperature": 0},
        }
        parsed = http.client.urlsplit(self.base_url)
        connection_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(parsed.hostname, parsed.port, timeout=self.timeout_s)
        base_path = parsed.path.rstrip("/")
        last_error = None
        for attempt in range(3):
            try:
                connection.request(
                    "POST", f"{base_path}/api/chat",
                    body=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                body = response.read()
                if response.status in {502, 503, 504}:
                    raise HTTPError(
                        f"{self.base_url}/api/chat", response.status,
                        f"Ollama HTTP {response.status}", None, None,
                    )
                if response.status != 200:
                    raise ModelOutputError(f"Ollama HTTP {response.status}: {body[:500]!r}")
                data = json.loads(body.decode("utf-8"))
                content = data["message"]["content"]
                result = json.loads(content)
                self.prompt_tokens += int(data.get("prompt_eval_count", 0))
                self.completion_tokens += int(data.get("eval_count", 0))
                break
            except HTTPError as error:
                last_error = error
                if error.code not in {502, 503, 504} or attempt == 2:
                    raise ModelOutputError(
                        f"Ollama request failed: {type(error).__name__}: {error}"
                    ) from error
            except (URLError, TimeoutError) as error:
                last_error = error
                if attempt == 2:
                    raise ModelOutputError(
                        f"Ollama request failed: {type(error).__name__}: {error}"
                    ) from error
            connection.close()
            time.sleep(1.5 * (attempt + 1))
            connection = connection_type(parsed.hostname, parsed.port, timeout=self.timeout_s)
        else:
            raise ModelOutputError(f"Ollama request failed: {type(last_error).__name__}: {last_error}")
        connection.close()
        if not isinstance(result, dict):
            raise ModelOutputError("Ollama response must be a JSON object")
        self.last_response = result
        return result
