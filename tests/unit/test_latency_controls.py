"""Latency controls: no duplicate retries, early coordinator exit, small routing model."""

from conftest import ScriptedModel, call, say

from registrar_agent.model_router import ModelRouter
from registrar_agent.shared.errors import ModelUnavailable


class Client:
    """Stands in for an Ollama client: identified by model name and thinking setting."""

    def __init__(self, model, reasoning_effort="none"):
        self.model, self.reasoning_effort = model, reasoning_effort

    def chat(self, messages, tools=None):
        return self.model


def test_no_fallback_to_an_identical_model():
    router = ModelRouter(Client("qwen3:8b"), Client("qwen3:8b"), Client("qwen3:8b", "medium"),
                         "qwen3:8b", "qwen3:8b", "qwen3:8b")
    with router.request("Enroll me in CS 101"):
        assert not router.retry_with_basic("no native call")
    # Same model but different thinking setting is a genuinely different attempt.
    with router.request("Calculate my semester GPA") as decision:
        assert router.retry_with_basic("no native call")
        assert decision.tier == "basic"


def test_single_task_returns_without_a_final_coordinator_turn(system, model, user):
    model.script(call("ask_records", request="Get my grades"),
                 call("get_student_profile", student_id="S1001"),
                 say("Your GPA is 3.64."),
                 say("UNUSED coordinator summary"))
    response = system.coordinator.handle(user("S1001"), "What is my GPA?")
    assert "3.64" in response.reply
    assert [turn.content for turn in model.turns] == ["UNUSED coordinator summary"]


def test_compound_request_lets_the_coordinator_continue(system, model, user):
    model.script(call("ask_records", request="Get my grades"),
                 call("get_student_profile", student_id="S1001"),
                 say("Your GPA is 3.64."),
                 say("Done."))
    response = system.coordinator.handle(user("S1001"), "Show my GPA and then my holds")
    assert "3.64" in response.reply
    assert model.turns == []  # the coordinator was consulted after the first answer


def test_routing_model_only_routes(system, model, user):
    planner = ScriptedModel()
    planner.script(call("ask_records", request="Get my grades"))
    model.script(call("get_student_profile", student_id="S1001"), say("Your GPA is 3.64."))
    system.coordinator.planner = planner
    response = system.coordinator.handle(user("S1001"), "What is my GPA?")
    assert "3.64" in response.reply
    assert len(planner.seen) == 1
    assert all(not any(t["function"]["name"].startswith("ask_") for t in tools or [])
               for _, tools in model.seen)


def test_unavailable_routing_model_falls_back_to_request_model(system, model, user):
    class Offline:
        def chat(self, messages, tools=None):
            raise ModelUnavailable("offline")

    system.coordinator.planner = Offline()
    model.script(call("ask_records", request="Get my grades"),
                 call("get_student_profile", student_id="S1001"),
                 say("Your GPA is 3.64."))
    response = system.coordinator.handle(user("S1001"), "What is my GPA?")
    assert "3.64" in response.reply
    assert any(e.name == "fallback" for e in response.trace)


def test_routing_model_that_never_delegates_falls_back(system, model, user):
    planner = ScriptedModel()
    planner.script(*[say("Let me think about records.")
                     for _ in range(system.settings.max_agent_steps)])
    system.coordinator.planner = planner
    model.script(call("ask_records", request="Get my grades"),
                 call("get_student_profile", student_id="S1001"),
                 say("Your GPA is 3.64."))
    response = system.coordinator.handle(user("S1001"), "What is my GPA?")
    assert "3.64" in response.reply
    assert [r.agent for r in response.agent_results] == ["records"]


def test_offline_model_is_used_only_when_the_api_is_down():
    class Down:
        model, reasoning_effort = "gpt-6-luna", "low"

        def chat(self, messages, tools=None):
            raise ModelUnavailable("api down")

    events = []
    api = Down()
    router = ModelRouter(api, api, api, "gpt-6-luna", "gpt-6-luna", "gpt-6-luna",
                         offline=Client("qwen3:1.7b"), offline_name="qwen3:1.7b")
    with router.request("What is my GPA?") as decision:
        decision.on_fallback = events.append
        assert router.chat([{"role": "user", "content": "hi"}]) == "qwen3:1.7b"
        assert "offline model qwen3:1.7b" in events[0]
        # After a completed write, the offline model never takes over.
        decision.can_fallback = lambda: False
        import pytest
        with pytest.raises(ModelUnavailable):
            router.chat([{"role": "user", "content": "hi"}])


def test_hosted_outage_skips_the_api_for_a_while():
    calls = []

    class Down:
        model, reasoning_effort = "gpt-6-luna", "low"

        def chat(self, messages, tools=None):
            calls.append("api")
            raise ModelUnavailable("api down")

    api = Down()
    router = ModelRouter(api, api, api, "a", "a", "a", offline=Client("local"), offline_name="local")
    with router.request("hi"):
        assert router.chat([]) == "local" and router.chat([]) == "local"
    assert calls == ["api"]  # the second call went straight to the offline model


def test_same_model_name_at_different_providers_can_fallback():
    basic, advanced = Client("model"), Client("model")
    basic.base_url, advanced.base_url = "http://provider-one", "http://provider-two"
    router = ModelRouter(basic, advanced, advanced, "model", "model", "model")
    with router.request("Enroll me in CS 101"):
        assert router.retry_with_basic("provider unavailable")


def test_working_basic_provider_does_not_trigger_offline_outage():
    class Down(Client):
        def chat(self, messages, tools=None):
            raise ModelUnavailable("advanced down")

    router = ModelRouter(Client("basic"), Down("advanced"), Down("math"),
                         "basic", "advanced", "math", Client("offline"), "offline")
    with router.request("Enroll me in CS 101"):
        assert router.chat([]) == "basic"
        assert router.chat([]) == "basic"
    assert router._hosted_down_until == 0
