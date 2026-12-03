"""Workflow lifecycle and task handoff management."""

from datetime import datetime, timezone
from typing import Any, Protocol

from registrar_agent.orchestration.models import (
    AgentHandoff,
    ExecutionState,
    WorkflowExecution,
)


class ExecutionStore(Protocol):
    """Persistence interface required by the workflow manager."""

    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, value: dict[str, Any]) -> None: ...

    def values(self, prefix: str = "") -> list[dict[str, Any]]: ...


class WorkflowManager:
    """Manage workflow state using an injected persistent execution store."""

    def __init__(self, store: ExecutionStore) -> None:
        self.store = store

    def start(
        self, workflow_id: str, initial_agent: str, context: dict[str, Any] | None = None
    ) -> WorkflowExecution:
        """Create and persist a workflow in the running state."""
        if self.store.get(workflow_id) is not None:
            raise ValueError(f"Workflow {workflow_id!r} already exists")
        execution = WorkflowExecution(
            workflow_id=workflow_id,
            state=ExecutionState.RUNNING,
            current_agent=initial_agent,
            context=context or {},
            updated_at=datetime.now(timezone.utc),
        )
        self._save(execution)
        return execution

    def get(self, workflow_id: str) -> WorkflowExecution:
        """Return persisted workflow state or raise KeyError if it is missing."""
        stored = self.store.get(workflow_id)
        if stored is None:
            raise KeyError(f"Workflow {workflow_id!r} does not exist")
        return self._deserialize(stored)

    def handoff(self, workflow_id: str, handoff: AgentHandoff) -> WorkflowExecution:
        """Transfer control and context to another agent in a running workflow."""
        execution = self._require_running(workflow_id)
        if execution.current_agent != handoff.from_agent:
            raise ValueError(
                f"Workflow is assigned to {execution.current_agent!r}, "
                f"not {handoff.from_agent!r}"
            )
        execution.current_agent = handoff.to_agent
        execution.context.update(handoff.context)
        execution.updated_at = datetime.now(timezone.utc)
        self._save(execution)
        return execution

    def recent(self, prefix: str = "", limit: int = 20) -> list[WorkflowExecution]:
        """Return the most recently updated workflows, newest first."""
        executions = [self._deserialize(value) for value in self.store.values(prefix)]
        executions.sort(key=lambda execution: execution.updated_at, reverse=True)
        return executions[:limit]

    def complete(
        self, workflow_id: str, context: dict[str, Any] | None = None
    ) -> WorkflowExecution:
        """Mark a running workflow as completed, optionally adding final context."""
        execution = self._require_running(workflow_id)
        execution.context.update(context or {})
        execution.state = ExecutionState.COMPLETED
        execution.updated_at = datetime.now(timezone.utc)
        self._save(execution)
        return execution

    def record_trace(self, workflow_id: str, trace: list[dict]) -> None:
        execution = self.get(workflow_id)
        execution.context["trace"] = trace
        execution.updated_at = datetime.now(timezone.utc)
        self._save(execution)

    def finish(self, workflow_id: str, state: ExecutionState, context: dict) -> WorkflowExecution:
        execution = self._require_running(workflow_id)
        execution.state = state
        execution.context.update(context)
        execution.updated_at = datetime.now(timezone.utc)
        self._save(execution)
        return execution

    def fail(self, workflow_id: str, reason: str) -> WorkflowExecution:
        """Mark a running workflow as failed with an explicit reason."""
        execution = self._require_running(workflow_id)
        execution.state = ExecutionState.FAILED
        execution.error = reason
        execution.updated_at = datetime.now(timezone.utc)
        self._save(execution)
        return execution

    def _require_running(self, workflow_id: str) -> WorkflowExecution:
        execution = self.get(workflow_id)
        if execution.state is not ExecutionState.RUNNING:
            raise ValueError(
                f"Workflow {workflow_id!r} is {execution.state.value}, not running"
            )
        return execution

    def _save(self, execution: WorkflowExecution) -> None:
        self.store.put(
            execution.workflow_id,
            {
                "workflow_id": execution.workflow_id,
                "state": execution.state.value,
                "current_agent": execution.current_agent,
                "context": execution.context,
                "error": execution.error,
                "updated_at": execution.updated_at.isoformat(),
            },
        )

    @staticmethod
    def _deserialize(stored: dict[str, Any]) -> WorkflowExecution:
        return WorkflowExecution(
            workflow_id=stored["workflow_id"],
            state=ExecutionState(stored["state"]),
            current_agent=stored["current_agent"],
            context=stored["context"],
            error=stored["error"],
            updated_at=datetime.fromisoformat(stored["updated_at"]),
        )
