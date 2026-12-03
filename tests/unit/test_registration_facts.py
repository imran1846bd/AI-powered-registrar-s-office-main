"""Registration and graduation answers start from facts gathered in code."""

from conftest import say

from registrar_agent.shared.models import RequestContext


def test_blocked_registration_question_sees_the_hold(system, model, user):
    model.script(say("A financial hold is blocking registration; contact the Bursar's Office."))
    result = system.agents["registration"].run("Why is my registration blocked?",
                                               RequestContext(user("S1004")))
    request = model.seen[0][0][1]["content"]
    assert "Financial hold" in request and "Registration term: SP2027" in request
    assert "financial hold" in result.message


def test_claimed_enrollment_without_the_tool_is_rejected(system, model, user):
    model.script(say("You're enrolled in MATH 210."))
    result = system.agents["registration"].run("Add MATH 210", RequestContext(user("S1002")))
    assert not result.ok and "No registration change has been made" in result.message
    assert system.store.get("enrollments", "S1002_SP2027-MATH210-01") is None


def test_graduation_question_gets_the_application_deadline(system, model, user):
    model.script(say("Submit the Graduation Application by February 1, 2027."))
    system.agents["planning"].run("What do I need to do to graduate in Spring 2027?",
                                  RequestContext(user("S1005")))
    assert "February 1, 2027" in model.seen[0][0][1]["content"]
