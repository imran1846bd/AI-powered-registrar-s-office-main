"""Parallel specialists and tools, and answers instead of refusals."""

import threading
import time

from conftest import call, say

from registrar_agent.llm import ModelReply, ToolCall
from registrar_agent.shared.models import RequestContext

DELAY = 0.3


class ConcurrentModel:
    """Thread-safe fake model that answers by who is asking, and tracks overlap."""

    def __init__(self, coordinator_turns, specialist_turns):
        self.coordinator_turns = list(coordinator_turns)
        self.specialist_turns = {k: list(v) for k, v in specialist_turns.items()}
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def chat(self, messages, tools=None):
        system = messages[0]["content"]
        with self.lock:
            if "Coordinator" in system:
                return self.coordinator_turns.pop(0)
            name = next(k for k in self.specialist_turns if k in system)
            reply = self.specialist_turns[name].pop(0)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(DELAY)
        with self.lock:
            self.active -= 1
        return reply


def two_calls(*calls):
    return ModelReply("", [ToolCall(f"p{i}", name, args) for i, (name, args) in enumerate(calls)])


def use(system, model):
    system.coordinator.model = model
    for agent in system.agents.values():
        agent.model = model


def test_independent_specialists_run_in_parallel(system, user):
    model = ConcurrentModel(
        [two_calls(("ask_records", {"request": "Get my grades"}),
                   ("ask_scheduling", {"request": "Get my current schedule"})),
         say("unused")],
        {"Student Records specialist": [call("get_student_profile", student_id="S1001"), say("GPA 3.64")],
         "Course & Scheduling specialist": [call("get_student_schedule", student_id="S1001", term="FA2026"),
                                 say("Here is your schedule.")]})
    use(system, model)
    start = time.monotonic()
    response = system.coordinator.handle(user("S1001"), "my GPA and my schedule")
    elapsed = time.monotonic() - start
    assert [r.agent for r in response.agent_results] == ["records", "scheduling"]
    assert "3.64" in response.reply and "Here is your schedule." in response.reply
    assert model.max_active == 2
    assert elapsed < 4 * DELAY  # sequential would take 4 delays
    assert any(e.name == "parallel" for e in response.trace)
    workflow = system.workflows.get(response.workflow_id)
    assert workflow.current_agent == "coordinator"


def test_requests_that_change_records_stay_sequential(system, user):
    model = ConcurrentModel(
        [two_calls(("ask_registration", {"request": "Add MATH 210"}),
                   ("ask_scheduling", {"request": "Show my schedule"})),
         say("unused")],
        {"Registration specialist": [say("Which section? MATH 210-01?")],
         "Course & Scheduling specialist": [call("get_student_schedule", student_id="S1002", term="SP2027"),
                                 say("Here is your schedule.")]})
    use(system, model)
    response = system.coordinator.handle(user("S1002"), "Add MATH 210 and show my schedule")
    assert model.max_active == 1
    assert not any(e.name == "parallel" for e in response.trace)


def test_read_only_tool_calls_in_one_turn_run_in_parallel(system, model, user):
    calls = []
    original = system.tools.call

    def slow_call(*args, **kwargs):
        calls.append(time.monotonic())
        time.sleep(DELAY)
        return original(*args, **kwargs)

    system.tools.call = slow_call
    model.script(two_calls(("get_student_profile", {"student_id": "S1001"}),
                           ("get_holds", {"student_id": "S1001"})),
                 say("GPA 3.64, no holds."))
    start = time.monotonic()
    result = system.agents["records"].run("show my grades and holds", RequestContext(user("S1001")))
    assert result.ok and "Holds: None" in result.message
    # One up-front profile lookup (grounding), then the two calls together.
    assert len(calls) == 3
    assert abs(calls[1] - calls[2]) < DELAY
    assert time.monotonic() - start < 3 * DELAY


def test_policy_answer_without_citation_tags_is_kept(system, model, user):
    model.script(say("An official transcript costs $10 per copy."))
    result = system.agents["compliance"].run("how much does an official transcript cost",
                                             RequestContext(user("S1001")))
    assert result.ok
    assert "costs $10" in result.message and "Sources: [Transcript Policy" in result.message


def test_general_guidance_gets_no_unrelated_sources(system, model, user):
    model.script(say("Ask the IT help desk; there is no shared password."))
    result = system.agents["compliance"].run("what is the campus wifi password",
                                             RequestContext(user("S1001")))
    assert result.ok and "Sources:" not in result.message


def test_general_question_is_answered_after_one_nudge(system, model, user):
    model.script(say("Photosynthesis is how plants make food from light."),
                 say("Photosynthesis is how plants make food from light."))
    response = system.coordinator.handle(user("S1001"), "What is photosynthesis, in simple words")
    assert "plants make food from light" in response.reply
    assert model.turns == []
