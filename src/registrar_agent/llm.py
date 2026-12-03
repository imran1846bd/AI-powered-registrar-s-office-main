"""Language-model client for any OpenAI-compatible chat endpoint with tool calling.

Defaults to a local Ollama server (http://localhost:11434/v1), so nothing is
sent to an outside provider unless LLM_BASE_URL points elsewhere.
"""

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol

from registrar_agent.config.settings import Settings
from registrar_agent.shared.errors import InvalidModelOutput, ModelUnavailable

logger = logging.getLogger(__name__)
THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S)
# How long Ollama keeps a model in memory after a request. Reloading a model
# from disk takes seconds, so keep it loaded between chat messages.
KEEP_ALIVE = os.getenv("LLM_KEEP_ALIVE", "30m")


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None  # None when the model sent malformed JSON


@dataclass
class ModelReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)

    def as_message(self) -> dict[str, Any]:
        """The assistant turn to append to the conversation history."""
        message: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {"id": call.id, "type": "function",
                 "function": {"name": call.name, "arguments": json.dumps(call.arguments or {})}}
                for call in self.tool_calls
            ]
        return message


def looks_like_tool_text(content: str) -> bool:
    """Never execute a function described in free text as if it were a tool call."""
    text = content.strip().removeprefix("```json").removeprefix("```").strip()
    return text.startswith(("{", "[")) and any(
        marker in text for marker in ('"arguments"', '"tool_calls"', '"function"', '"name"'))


class ChatModel(Protocol):
    """Anything that can take a conversation plus tools and return the next turn."""

    def chat(self, messages: list[dict[str, Any]],
             tools: list[dict[str, Any]] | None = None) -> ModelReply: ...


class OpenAICompatibleModel:
    """Minimal chat-completions client using only the standard library."""

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.llm_base_url.rstrip("/")
        self.model = settings.llm_model
        self.api_key = settings.llm_api_key
        self.reasoning_effort = settings.llm_reasoning_effort
        self.timeout = settings.llm_timeout
        self.num_ctx = settings.llm_num_ctx
        self.num_predict = settings.llm_num_predict

    def _request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data, headers)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def check(self) -> None:
        """Fail clearly at startup if the server is down or the model is missing."""
        try:
            models = {m["id"] for m in self._request("/models").get("data", [])}
        except (urllib.error.URLError, OSError) as error:
            raise ModelUnavailable(
                f"Cannot reach the model server at {self.base_url} ({error}). "
                "Start it (for Ollama: `ollama serve`) or set LLM_BASE_URL."
            ) from error
        if models and self.model not in models:
            raise ModelUnavailable(
                f"Model not found: {self.model}. For Ollama run `ollama pull {self.model}`, "
                "or set LLM_MODEL to one of: " + ", ".join(sorted(models))
            )

    def chat(self, messages: list[dict[str, Any]],
             tools: list[dict[str, Any]] | None = None) -> ModelReply:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if tools:
            body["tools"] = tools
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        try:
            message = self._request("/chat/completions", body)["choices"][0]["message"]
        except (urllib.error.URLError, OSError, KeyError, IndexError, ValueError) as error:
            logger.warning("Model request failed: %s", type(error).__name__)
            raise ModelUnavailable("The language model did not respond") from error

        calls = []
        for raw in message.get("tool_calls") or []:
            arguments = raw["function"].get("arguments") or "{}"
            try:
                parsed = json.loads(arguments) if isinstance(arguments, str) else arguments
            except ValueError:
                parsed = None
            calls.append(ToolCall(raw.get("id") or f"call_{len(calls)}",
                                  raw["function"]["name"],
                                  parsed if isinstance(parsed, dict) else None))
        content = THINK_BLOCK.sub("", message.get("content") or "").strip()
        if not calls and looks_like_tool_text(content):
            raise InvalidModelOutput("The model returned tool instructions as text instead of calling a tool.")
        return ModelReply(content, calls)


class OllamaModel(OpenAICompatibleModel):
    """Native Ollama agent protocol. JSON is transport, not a user-facing plan.

    Only message.tool_calls can invoke an agent or connector. Free-text JSON is
    never interpreted or dispatched. Native history retains tool names.
    """

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.base_url = settings.llm_base_url.rstrip("/").removesuffix("/v1")

    def check(self) -> None:
        try:
            models = {m["name"] for m in self._request("/api/tags").get("models", [])}
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise ModelUnavailable(f"Cannot reach Ollama at {self.base_url}. Start Ollama first.") from error
        if self.model not in models:
            raise ModelUnavailable(f"Model not found: run ollama pull {self.model}")

    def chat(self, messages: list[dict[str, Any]],
             tools: list[dict[str, Any]] | None = None) -> ModelReply:
        native = []
        names = {}
        for message in messages:
            item = {k: v for k, v in message.items() if k != "tool_call_id"}
            if item.get("tool_calls"):
                converted = []
                for call in item["tool_calls"]:
                    fn = dict(call["function"])
                    names[call["id"]] = fn["name"]
                    if isinstance(fn.get("arguments"), str):
                        fn["arguments"] = json.loads(fn["arguments"])
                    converted.append({"function": fn})
                item["tool_calls"] = converted
            if item["role"] == "tool":
                item["tool_name"] = names.get(message.get("tool_call_id"), "")
            native.append(item)
        body: dict[str, Any] = {
            "model": self.model, "messages": native, "stream": False,
            "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": self.num_predict},
            "keep_alive": KEEP_ALIVE,
        }
        if tools:
            body["tools"] = tools
        # Enable reasoning on Qwen3 only when explicitly configured. Native
        # thinking is returned separately; it is never exposed as an answer.
        if self.model.startswith("qwen3"):
            body["think"] = self.reasoning_effort not in ("", "none")
        try:
            message = self._request("/api/chat", body)["message"]
            calls = []
            for i, raw in enumerate(message.get("tool_calls") or []):
                fn = raw["function"]
                arguments = fn.get("arguments", {})
                if isinstance(arguments, str):
                    arguments = json.loads(arguments)
                calls.append(ToolCall(f"call_{i}", fn["name"],
                                      arguments if isinstance(arguments, dict) else None))
            content = THINK_BLOCK.sub("", message.get("content") or "").strip()
        except (urllib.error.URLError, OSError, KeyError, IndexError, ValueError, TypeError) as error:
            raise ModelUnavailable("Ollama did not return a valid response.") from error
        if not calls and looks_like_tool_text(content):
            raise InvalidModelOutput("Ollama returned tool instructions as text instead of a native tool call.")
        return ModelReply(content, calls)


class ResponsesModel(OpenAICompatibleModel):
    """Hosted model through the OpenAI Responses API (POST /responses).

    The same request as ``client.responses.create(model=..., input=...)``, sent
    with the standard library. Conversation turns and tool results are mapped
    to Responses input items; only function_call output items can run a tool.
    """

    RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.timeout = settings.llm_api_timeout

    def _post_with_retry(self, body: dict[str, Any]) -> dict[str, Any]:
        """One retry for a timeout, rate limit or server error. Asking the model
        again is safe: a model call never changes records by itself."""
        for attempt in range(2):
            try:
                return self._request("/responses", body)
            except urllib.error.HTTPError as error:
                if attempt or error.code not in self.RETRY_STATUS:
                    raise
                wait = error.headers.get("Retry-After") if error.headers else None
                logger.warning("Responses API HTTP %s; retrying once", error.code)
                time.sleep(min(float(wait), 10.0) if wait and wait.isdigit() else 1.5)
            except (TimeoutError, urllib.error.URLError) as error:
                if attempt:
                    raise
                logger.warning("Responses API %s; retrying once", type(error).__name__)
                time.sleep(1.0)
        raise AssertionError("unreachable")

    def _input(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for message in messages:
            role = message["role"]
            if role == "tool":
                items.append({"type": "function_call_output",
                              "call_id": message.get("tool_call_id") or "",
                              "output": message.get("content") or ""})
                continue
            if message.get("content"):
                items.append({"role": role, "content": message["content"]})
            for call in message.get("tool_calls") or []:
                fn = call["function"]
                arguments = fn.get("arguments") or "{}"
                items.append({"type": "function_call", "call_id": call["id"], "name": fn["name"],
                              "arguments": arguments if isinstance(arguments, str)
                              else json.dumps(arguments)})
        return items

    @staticmethod
    def _tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Responses tools are flat, and strict mode would require every
        # optional argument, so it is turned off.
        return [{"type": "function", "name": t["function"]["name"],
                 "description": t["function"].get("description", ""),
                 "parameters": t["function"].get("parameters", {"type": "object"}),
                 "strict": False}
                for t in tools]

    def chat(self, messages: list[dict[str, Any]],
             tools: list[dict[str, Any]] | None = None) -> ModelReply:
        body: dict[str, Any] = {"model": self.model, "input": self._input(messages),
                                "store": False}
        if tools:
            body["tools"] = self._tools(tools)
        if self.reasoning_effort and self.reasoning_effort != "none":
            body["reasoning"] = {"effort": self.reasoning_effort}
        try:
            output = self._post_with_retry(body)["output"]
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read() or b"{}").get("error", {}).get("code") or ""
            except ValueError:
                detail = ""
            logger.warning("Responses API error %s %s", error.code, detail)
            raise ModelUnavailable(f"The hosted model returned HTTP {error.code}") from error
        except (urllib.error.URLError, OSError, KeyError, ValueError) as error:
            logger.warning("Responses API request failed: %s", type(error).__name__)
            raise ModelUnavailable("The hosted model did not respond") from error

        texts, calls = [], []
        for item in output or []:
            if item.get("type") == "message":
                # Newer models label messages with a phase; only the final
                # answer is for the user. Commentary is the model's working note.
                if item.get("phase") not in (None, "final_answer"):
                    continue
                texts.extend(part.get("text", "") for part in item.get("content") or []
                             if part.get("type") == "output_text")
            elif item.get("type") == "function_call":
                try:
                    parsed = json.loads(item.get("arguments") or "{}")
                except ValueError:
                    parsed = None
                calls.append(ToolCall(item.get("call_id") or f"call_{len(calls)}", item["name"],
                                      parsed if isinstance(parsed, dict) else None))
        content = THINK_BLOCK.sub("", "".join(texts)).strip()
        if not calls and looks_like_tool_text(content):
            raise InvalidModelOutput("The model returned tool instructions as text instead of calling a tool.")
        return ModelReply(content, calls)


def is_local_ollama(base_url: str) -> bool:
    return base_url.startswith(("http://localhost:11434", "http://127.0.0.1:11434"))


def create_model(settings: Settings) -> OpenAICompatibleModel:
    """Pick the client for this provider.

    LLM_API_STYLE: "auto" (default) uses Ollama's native API for a local
    Ollama server, the Responses API for api.openai.com, and Chat Completions
    for any other OpenAI-compatible server. "responses" or "chat" force one.
    """
    style = (settings.llm_api_style or "auto").lower()
    if style == "responses":
        return ResponsesModel(settings)
    if style == "chat":
        return OpenAICompatibleModel(settings)
    if is_local_ollama(settings.llm_base_url):
        return OllamaModel(settings)
    if "api.openai.com" in settings.llm_base_url:
        return ResponsesModel(settings)
    return OpenAICompatibleModel(settings)
