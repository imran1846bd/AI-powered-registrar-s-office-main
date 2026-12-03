from dataclasses import replace
from itertools import count
from typing import Any

import pytest

from registrar_agent.config.settings import load_settings
from registrar_agent.database.seed import seed_database
from registrar_agent.llm import ModelReply, ToolCall
from registrar_agent.shared.models import RequestContext, Role, User
from registrar_agent.system import RegistrarSystem, build_system

_ids = count()


def call(name: str, **arguments: Any) -> ModelReply:
    """A scripted model turn that asks for one tool."""
    return ModelReply("", [ToolCall(f"call_{next(_ids)}", name, arguments)])


def say(text: str) -> ModelReply:
    """A scripted model turn that gives a final answer."""
    return ModelReply(text)


class ScriptedModel:
    """A fake language model that replays pre-set turns and records what it was shown."""

    def __init__(self) -> None:
        self.turns: list[ModelReply] = []
        self.seen: list[tuple[list[dict[str, Any]], list[dict[str, Any]] | None]] = []

    def script(self, *turns: ModelReply) -> None:
        self.turns.extend(turns)

    def chat(self, messages, tools=None) -> ModelReply:
        self.seen.append(([dict(m) for m in messages], tools))
        if not self.turns:
            raise AssertionError("ScriptedModel ran out of scripted turns")
        return self.turns.pop(0)


@pytest.fixture
def settings(tmp_path):
    return replace(load_settings(), data_dir=tmp_path / "data", max_agent_steps=4)


@pytest.fixture
def model():
    return ScriptedModel()


@pytest.fixture
def system(settings, model) -> RegistrarSystem:
    seed_database(settings.data_dir)
    return build_system(settings, model=model)


@pytest.fixture
def user(system):
    return system.users.get


@pytest.fixture
def rc_for():
    def _rc(user_id: str, role: Role) -> RequestContext:
        return RequestContext(User(user_id, role, user_id))

    return _rc


def login_as(client, system, user_id):
    """Give a temporary test account a known password, then authenticate normally."""
    password = "Test-only-correct-password-42!"
    system.users.set_password(user_id, password)
    response = client.post("/api/login", json={"username": user_id, "password": password})
    assert response.status_code == 200
    return response
