"""Answers stay grounded when a small local model skips delegation or drops details."""

from conftest import call, say

from registrar_agent.agents.compliance.agent import _with_source_facts
from registrar_agent.coordinator.keyword_routes import wants_a_person


def test_covered_question_goes_to_the_knowledge_base_not_memory(system, model, user):
    # The coordinator answers twice from memory; the knowledge check routes it anyway.
    model.script(say("The directory has library information."),
                 say("The directory has library information."),
                 say("The library is in Lovelace Library [Campus Services Directory › Library]."))
    response = system.coordinator.handle(user("S1001"), "where is the library")
    assert [r.agent for r in response.agent_results] == ["compliance"]
    assert "Lovelace" in response.reply


def test_off_topic_question_is_answered_directly(system, user):
    knowledge = system.agents["compliance"].tool_layer.env.knowledge
    assert knowledge.covers("can i get a campus job")
    assert not knowledge.covers("Tell me a joke") and not knowledge.covers("What's the weather today?")


def test_asking_for_a_person_opens_a_ticket_even_if_the_model_forgets(system, model, user):
    model.script(say("Sure."), say("Sure."))
    response = system.coordinator.handle(user("S1002"), "I want to talk to a person")
    assert "Staff ticket" in response.reply
    assert wants_a_person("can I speak with a real person?") and not wants_a_person("is this a person?")


def test_missing_details_are_quoted_from_the_source():
    grounding = ("Policy excerpts:\n\n[Campus Services Directory › Library] Source: x; effective: y; URL: z\n"
                 "Monday to Thursday 8:00 to midnight. Call 555-0180.\n\n[Other › X] Source: a\nmore")
    vague = _with_source_facts("The library has long hours.", grounding)
    assert "**From [Campus Services Directory › Library]:**" in vague and "555-0180" in vague
    complete = "Open 8:00 to midnight; call 555-0180."
    assert _with_source_facts(complete, grounding) == complete
