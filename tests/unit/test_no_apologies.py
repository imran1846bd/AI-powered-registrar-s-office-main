"""Replies are answers, never apologies or refusals."""

from conftest import say

from registrar_agent.shared.answer import without_apologies


def test_apologies_are_removed_and_facts_kept():
    assert without_apologies("I'm sorry, but you cannot enroll in CS 301 because the "
                             "prerequisite is missing.") == \
        "You cannot enroll in CS 301 because the prerequisite is missing."
    assert without_apologies("Sorry for the confusion. Your GPA is 3.64.") == "Your GPA is 3.64."
    assert without_apologies("Unfortunately, the section is full.") == "The section is full."
    assert without_apologies("The Sorry Course (ENG 101) is open.") == \
        "The Sorry Course (ENG 101) is open."


def test_coordinator_reply_has_no_apology(system, model, user):
    model.script(say("Sorry, I can only explain this generally: photosynthesis is how "
                     "plants make food from light."),
                 say("I'm sorry, but photosynthesis is how plants make food from light."))
    response = system.coordinator.handle(user("S1001"), "What is photosynthesis, in simple words")
    assert "sorry" not in response.reply.lower()
    assert "plants make food from light" in response.reply


def test_coordinator_generates_an_answer_when_nothing_was_delegated(system, model, user):
    # Two empty coordinator turns (the second after a nudge), then the
    # tool-free "answer now" call produces the reply.
    model.script(say(""), say(""), say("Office hours are listed on the registrar website."))
    response = system.coordinator.handle(user("S1001"), "where do I find office hours")
    assert response.reply == "Office hours are listed on the registrar website."
    assert model.turns == []
