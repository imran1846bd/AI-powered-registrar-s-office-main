"""Regression checks for actual dispatch boundaries and mutation safety."""
from dataclasses import replace
import pytest
from conftest import call, say, login_as
from registrar_agent.llm import OllamaModel, create_model
from registrar_agent.shared.errors import InvalidModelOutput
from registrar_agent.shared.models import RequestContext, Role
from registrar_agent.orchestration import ExecutionState
from fastapi.testclient import TestClient
from registrar_agent.channels.portal_chat import create_app


def test_native_ollama_dispatch_and_tool_history(settings, monkeypatch):
    model = create_model(replace(settings, llm_base_url="http://localhost:11434/v1"))
    assert isinstance(model, OllamaModel)
    seen = []
    def request(path, body=None):
        seen.append((path, body))
        return {"message": {"content": "", "tool_calls": [{"function": {
            "name": "ask_records", "arguments": {"request": "my GPA"}}}]}}
    monkeypatch.setattr(model, "_request", request)
    reply = model.chat([{"role": "user", "content": "my GPA"}], [{"type": "function"}])
    assert reply.tool_calls[0].name == "ask_records"
    model.chat([reply.as_message(), {"role": "tool", "tool_call_id": "call_0", "content": "done"}])
    assert seen[-1][1]["messages"][-1]["tool_name"] == "ask_records"
    assert seen[-1][1]["messages"][0]["tool_calls"][0]["function"]["arguments"] == {"request": "my GPA"}


def test_free_text_json_is_never_executed(settings, monkeypatch):
    model = OllamaModel(settings)
    monkeypatch.setattr(model, "_request", lambda *args: {"message": {
        "content": '{"name":"enroll_student","arguments":{"student_id":"S1001"}}'}})
    with pytest.raises(InvalidModelOutput):
        model.chat([{"role": "user", "content": "hi"}])


def test_audit_disk_failure_blocks_write(system, user, monkeypatch):
    def unavailable(**kwargs):
        raise OSError("audit disk unavailable")
    monkeypatch.setattr(system.audit, "record", unavailable)
    with pytest.raises(OSError):
        system.agents["records"].use(RequestContext(user("S1001")), "order_official_transcript",
                                     student_id="S1001", recipient="hr@example.com")
    assert system.store.read_log("transcript_orders") == []


def test_repeated_model_write_does_not_repeat_external_order(system, user):
    rc = RequestContext(user("S1001"), "req-test")
    records = system.agents["records"]
    first = records.use(rc, "order_official_transcript", student_id="S1001", recipient="hr@example.com")
    second = records.use(rc, "order_official_transcript", student_id="S1001", recipient="hr@example.com")
    assert first == second and len(system.store.read_log("transcript_orders")) == 1
    assert system.audit.recent()[0]["workflow_id"] == "req-test"


def test_bulk_disclosures_appear_in_each_student_history(system, user):
    system.agents["records"].use(RequestContext(user("A9001")), "list_students")
    assert system.audit.recent(student_id="S1001")[0]["tool"] == "list_students"
    assert system.audit.recent(student_id="S1005")[0]["tool"] == "list_students"


def test_handoff_creates_durable_staff_ticket_and_waiting_state(system, model, user):
    model.script(call("handoff_to_person", reason="student asks for staff"), say("Staff can help."))
    response = system.coordinator.handle(user("S1001"), "I want a person")
    assert system.workflows.get(response.workflow_id).state is ExecutionState.WAITING_FOR_HUMAN
    tickets = system.handoffs.recent(user("A9001"))
    assert len(tickets) == 1 and tickets[0]["request"] == "I want a person"
    assert tickets[0]["id"] in response.reply
    from registrar_agent.shared.errors import AccessDenied, ValidationFailed
    with pytest.raises(AccessDenied):
        system.handoffs.resolve(user("S1001"), tickets[0]["id"], "done")
    system.handoffs.resolve(user("A9001"), tickets[0]["id"], "Contacted the student")
    with pytest.raises(ValidationFailed):
        system.handoffs.resolve(user("A9001"), tickets[0]["id"], "again")


def test_stream_sends_real_agent_and_tool_events(system, model):
    model.script(call("ask_records", request="Grades for S1001"),
                 call("get_student_profile", student_id="S1001"),
                 say("Your GPA is 3.64."), say("Your GPA is 3.64."))
    client = TestClient(create_app(system))
    login_as(client, system, "S1001")
    with client.stream("POST", "/api/chat/stream", json={"message": "my GPA"}) as response:
        text = response.read().decode()
    assert "event: trace" in text and "get_student_profile" in text
    assert "event: result" in text and "3.64" in text


def test_multi_agent_request_invokes_two_specialists(system, model, user):
    model.script(call("ask_records", request="Grades for S1001"),
                 call("get_student_profile", student_id="S1001"), say("GPA 3.64"),
                 call("ask_scheduling", request="Schedule S1001 FA2026"),
                 call("get_student_schedule", student_id="S1001", term="FA2026"),
                 say("Here is your schedule."), say("GPA 3.64. Here is your schedule."))
    result = system.coordinator.handle(user("S1001"), "my GPA and schedule")
    assert [a.agent for a in result.agent_results] == ["records", "scheduling"]
    assert system.workflows.get(result.workflow_id).state is ExecutionState.COMPLETED


def test_failed_mutation_cannot_be_reported_as_success(system, model, user):
    model.script(call("ask_registration", request="Enroll S1002 in MATH 210"),
                 call("enroll_student", student_id="S1002", section_id="MATH 210-01"),
                 say("You are enrolled!"), say("Done, you are enrolled!"))
    response = system.coordinator.handle(user("S1002"), "Enroll me in MATH 210")
    assert "Not completed" in response.reply
    assert "You are enrolled" not in response.reply
    assert not response.agent_results[0].ok
    assert system.workflows.get(response.workflow_id).state is ExecutionState.PARTIAL
    assert system.store.get("enrollments", "S1002_SP2027-MATH210-01") is None


def test_malformed_delegation_object_is_rejected(system, user):
    result = system.coordinator.router.delegate("ask_records", {"request": {"type": "string"}},
                                                 RequestContext(user("S1001")))
    assert not result.ok


def test_unrequested_what_if_cannot_replace_the_actual_degree_audit(system, user):
    rc = RequestContext(user("S1001"), original_message="Run my degree audit")
    result = system.agents["planning"].use(rc, "run_degree_audit", student_id="S1001", program_code="BS-MATH")
    assert result["program_code"] == "BS-CS" and not result["is_what_if"]
    assert "courses, not credits" in result["summary_markdown"]
    rc = RequestContext(user("S1001"), original_message="What if I switched to math?")
    result = system.agents["planning"].use(rc, "run_degree_audit", student_id="S1001", program_code="BS-MATH")
    assert result["program_code"] == "BS-MATH" and result["is_what_if"]
