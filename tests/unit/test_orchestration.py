from registrar_agent.database import JsonCollectionStore, JsonStore
from registrar_agent.orchestration import (
    AgentHandoff,
    ExecutionState,
    WorkflowManager,
)


def test_workflow_handoff_and_state_are_persisted(tmp_path) -> None:
    store = JsonCollectionStore(JsonStore(tmp_path), "workflows")
    manager = WorkflowManager(store)

    manager.start("request-1", "registration", {"student_id": "123"})
    handed_off = manager.handoff(
        "request-1",
        AgentHandoff("registration", "records", {"reason": "transcript request"}),
    )

    assert handed_off.current_agent == "records"
    assert handed_off.context == {
        "student_id": "123",
        "reason": "transcript request",
    }

    restarted_manager = WorkflowManager(JsonCollectionStore(JsonStore(tmp_path), "workflows"))
    persisted = restarted_manager.get("request-1")
    assert persisted.current_agent == "records"
    assert persisted.context["reason"] == "transcript request"

    completed = restarted_manager.complete("request-1")
    assert completed.state is ExecutionState.COMPLETED
    assert [w.workflow_id for w in restarted_manager.recent("request-")] == ["request-1"]


def test_handoff_rejects_non_current_agent(tmp_path) -> None:
    manager = WorkflowManager(JsonCollectionStore(JsonStore(tmp_path), "workflows"))
    manager.start("request-2", "registration")

    try:
        manager.handoff("request-2", AgentHandoff("records", "grades"))
    except ValueError as error:
        assert "not 'records'" in str(error)
    else:
        raise AssertionError("Expected handoff from a non-current agent to fail")
