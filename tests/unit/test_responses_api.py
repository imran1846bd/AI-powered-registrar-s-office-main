"""Hosted Responses API client and mixing local and API model tiers."""

import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from registrar_agent.llm import (OllamaModel, OpenAICompatibleModel, ResponsesModel,
                                 create_model)
from registrar_agent.shared.errors import ModelUnavailable
from registrar_agent.system import _tier_settings


@pytest.fixture
def fake_api():
    """A local stand-in for POST /v1/responses that records each request body."""
    state = {"bodies": [], "replies": [], "headers": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["bodies"].append(body)
            state["headers"].append(dict(self.headers))
            status, reply = state["replies"].pop(0)
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}/v1"
    yield state
    server.shutdown()


def api_model(settings, url):
    return ResponsesModel(replace(settings, llm_base_url=url, llm_model="gpt-6.2-sol",
                                  llm_api_key="test-key", llm_reasoning_effort="none"))


def test_tool_call_and_answer_round_trip(settings, fake_api):
    fake_api["replies"] += [
        (200, {"output": [{"type": "reasoning", "summary": []},
                          {"type": "function_call", "call_id": "fc_1", "name": "get_holds",
                           "arguments": "{\"student_id\": \"S1001\"}"}]}),
        (200, {"output": [{"type": "message", "role": "assistant",
                           "content": [{"type": "output_text", "text": "No holds."}]}]}),
    ]
    model = api_model(settings, fake_api["url"])
    tools = [{"type": "function", "function": {"name": "get_holds", "description": "Holds",
                                               "parameters": {"type": "object"}}}]
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "holds?"}]
    first = model.chat(messages, tools)
    assert first.tool_calls[0].name == "get_holds"
    assert first.tool_calls[0].arguments == {"student_id": "S1001"}

    messages += [first.as_message(),
                 {"role": "tool", "tool_call_id": "fc_1", "content": "[]"}]
    second = model.chat(messages, tools)
    assert second.content == "No holds." and not second.tool_calls

    sent = fake_api["bodies"][1]
    assert sent["model"] == "gpt-6.2-sol" and sent["store"] is False
    assert "reasoning" not in sent  # "none" is not sent to the hosted API
    assert sent["tools"][0] == {"type": "function", "name": "get_holds", "description": "Holds",
                                "parameters": {"type": "object"}, "strict": False}
    assert {"type": "function_call", "call_id": "fc_1", "name": "get_holds",
            "arguments": "{\"student_id\": \"S1001\"}"} in sent["input"]
    assert {"type": "function_call_output", "call_id": "fc_1", "output": "[]"} in sent["input"]
    assert fake_api["headers"][0]["Authorization"] == "Bearer test-key"


def test_api_error_becomes_model_unavailable(settings, fake_api):
    fake_api["replies"].append((429, {"error": {"message": "rate limited"}}))
    with pytest.raises(ModelUnavailable):
        api_model(settings, fake_api["url"]).chat([{"role": "user", "content": "hi"}])


def test_provider_detection(settings):
    def client(url, style="auto"):
        return type(create_model(replace(settings, llm_base_url=url, llm_api_style=style)))

    assert client("http://localhost:11434/v1") is OllamaModel
    assert client("https://api.openai.com/v1") is ResponsesModel
    assert client("https://example.com/v1") is OpenAICompatibleModel
    assert client("https://example.com/v1", "responses") is ResponsesModel


def test_hosted_tier_with_local_basic_keeps_keys_apart(settings, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "hosted-key")
    local = replace(settings, llm_base_url="http://localhost:11434/v1", llm_api_key="")
    hosted = _tier_settings(local, "gpt-6.2-sol", "https://api.openai.com/v1", "", "none")
    assert hosted.llm_api_key == "hosted-key"
    assert isinstance(create_model(hosted), ResponsesModel)
    # Same provider as basic: only the model name changes.
    same = _tier_settings(local, "qwen3:8b", "", "", "none")
    assert same.llm_base_url == local.llm_base_url and isinstance(create_model(same), OllamaModel)


def test_server_error_is_retried_once(settings, fake_api, monkeypatch):
    monkeypatch.setattr("registrar_agent.llm.time.sleep", lambda _: None)
    fake_api["replies"] += [
        (503, {"error": {"message": "overloaded"}}),
        (200, {"output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}]}),
    ]
    reply = api_model(settings, fake_api["url"]).chat([{"role": "user", "content": "hi"}])
    assert reply.content == "OK" and len(fake_api["bodies"]) == 2


def test_second_failure_gives_up(settings, fake_api, monkeypatch):
    monkeypatch.setattr("registrar_agent.llm.time.sleep", lambda _: None)
    fake_api["replies"] += [(503, {}), (503, {})]
    with pytest.raises(ModelUnavailable):
        api_model(settings, fake_api["url"]).chat([{"role": "user", "content": "hi"}])
    assert len(fake_api["bodies"]) == 2


def test_hosted_calls_use_the_api_timeout(settings):
    model = ResponsesModel(replace(settings, llm_timeout=300, llm_api_timeout=45))
    assert model.timeout == 45


def test_commentary_messages_are_not_shown(settings, fake_api):
    fake_api["replies"].append((200, {"output": [
        {"type": "message", "phase": "commentary",
         "content": [{"type": "output_text", "text": "~87 tokens? Need tool commentary."}]},
        {"type": "message", "phase": "final_answer",
         "content": [{"type": "output_text", "text": "Your department is Computer Science."}]}]}))
    reply = api_model(settings, fake_api["url"]).chat([{"role": "user", "content": "dept?"}])
    assert reply.content == "Your department is Computer Science."
