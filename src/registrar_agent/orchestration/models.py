"""Workflow execution and agent handoff models."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class ExecutionState(StrEnum):
    """Lifecycle states for a workflow execution."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    WAITING_FOR_HUMAN = "waiting_for_human"
    PARTIAL = "partial"


@dataclass
class WorkflowExecution:
    """Persisted state for one multi-agent workflow execution."""

    workflow_id: str
    state: ExecutionState
    current_agent: str
    context: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    updated_at: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True)
class AgentHandoff:
    """Context passed from the current agent to the next agent."""

    from_agent: str
    to_agent: str
    context: dict[str, Any] = field(default_factory=dict)
