"""Fallback routing when a small model will not make a native agent call."""

import pytest
from conftest import call, say

from registrar_agent.coordinator.keyword_routes import (keyword_routes, looks_like_routing_text,
                                                        strip_echo)
from registrar_agent.shared.models import Role


@pytest.mark.parametrize("message, agents", [
    ("What's my GPA?", ["records"]),
    ("Show my GPA and my current schedule", ["records", "scheduling"]),
    ("What is the withdrawal deadline and how is GPA calculated?", ["compliance"]),
    ("Can I take CS 301?", ["registration"]),
    ("What if I switched to physics?", ["planning"]),
    ("How much does an official transcript cost?", ["compliance"]),
    ("Show my advisees at academic risk", ["planning"]),
    ("Show the audit log", ["compliance"]),
    ("আমার GPA কত?", ["records"]),
    ("What's the best pizza topping?", []),
    ("What does a credit hour mean in general?", []),
])
def test_keyword_routes(message, agents):
    assert keyword_routes(message, Role.STUDENT) == agents


def test_routing_text_and_echoes_are_not_answers():
    assert looks_like_routing_text('-> ask_compliance, request "Explain the policy".', "x")
    assert looks_like_routing_text("What's my GPA?", "What's my GPA?")
    assert looks_like_routing_text("What should I take next semester?", "Can I take CS 301?")
    assert not looks_like_routing_text("A credit hour is one hour of class per week.",
                                       "What is a credit hour?")
    assert strip_echo("What is a credit hour?\n\nOne hour a week.", "What is a credit hour?") \
        == "One hour a week."


def test_model_that_echoes_is_routed_by_keyword(system, model, user):
    model.script(say("What's my GPA?"), say("What's my GPA?"),  # coordinator never delegates
                 call("get_student_profile", student_id="S1001"), say("Your GPA is 3.64."))
    response = system.coordinator.handle(user("S1001"), "What's my GPA?")
    assert "3.64" in response.reply
    assert [r.agent for r in response.agent_results] == ["records"]
    assert any(e.name == "keyword_route" for e in response.trace)
