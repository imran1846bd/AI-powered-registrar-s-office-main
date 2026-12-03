"""Shared request, requester, action, and decision models."""

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Callable


class Role(StrEnum):
    """The three kinds of users shown in the architecture."""

    STUDENT = "student"
    FACULTY = "faculty"
    ADMIN = "admin"


@dataclass(frozen=True)
class User:
    """An authenticated requester. Identity always comes from the login session."""

    user_id: str
    role: Role
    display_name: str


@dataclass(frozen=True)
class Decision:
    """An access-control decision with the basis that justified it."""

    allowed: bool
    basis: str
    policy_ref: str = "policies/ferpa.md"


@dataclass
class TraceEvent:
    """One visible step taken while handling a request."""

    layer: str
    name: str
    detail: str
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AgentResult:
    """What a specialist agent returns to the coordinator."""

    agent: str
    request: str
    ok: bool
    message: str
    tools_used: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RequestContext:
    """Per-request state shared by the coordinator, agents, and tools."""

    user: User
    workflow_id: str | None = None
    trace: list[TraceEvent] = field(default_factory=list)
    on_event: Callable[[dict], None] | None = None
    mutation_results: dict[str, Any] = field(default_factory=dict)
    # Request-local results only: never shared across sessions or persisted here.
    shared_agent_results: list[AgentResult] = field(default_factory=list)
    handoff_reason: str | None = None
    original_message: str = ""
    history: list[dict[str, str]] = field(default_factory=list)

    def record(self, layer: str, name: str, detail: str, ok: bool = True) -> None:
        event = TraceEvent(layer, name, detail, ok)
        self.trace.append(event)
        if self.on_event:
            self.on_event(event.to_dict())


@dataclass
class ChatResponse:
    """The coordinator's reply to one natural-language request."""

    workflow_id: str | None
    reply: str
    agent_results: list[AgentResult]
    trace: list[TraceEvent]

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "reply": self.reply,
            "agent_results": [result.to_dict() for result in self.agent_results],
            "trace": [event.to_dict() for event in self.trace],
        }
