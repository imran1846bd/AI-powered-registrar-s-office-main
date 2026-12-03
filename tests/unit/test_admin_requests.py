"""Registrar staff requests: clear questions, no needless tickets, working tools."""

import pytest
from conftest import call, say

from registrar_agent.shared.errors import NotFound
from registrar_agent.shared.models import RequestContext


@pytest.mark.parametrize("message, expected", [
    ("Profile, GPA, grades, holds, schedule, degree audit", "Which student?"),
    ("Enroll in or drop a course for any student", "Which student and which course?"),
    ("Send a notification email to a student", "what should the message say?"),
])
def test_staff_request_without_a_student_asks_once(system, model, user, message, expected):
    response = system.coordinator.handle(user("A9001"), message)
    assert expected in response.reply
    assert model.seen == []  # answered without any model call
    assert not response.agent_results


def test_named_student_or_group_request_is_not_questioned(system, model, user):
    model.script(call("ask_records", request="List all students"),
                 call("list_students"), say("12 students."))
    response = system.coordinator.handle(user("A9001"), "List all students")
    assert "Which student" not in response.reply


def test_unrequested_staff_ticket_is_declined(system, model, user):
    model.script(call("handoff_to_person", reason="faculty list not available"),
                 call("ask_scheduling", request="List all faculty"),
                 call("list_faculty"), say("Eight faculty members."))
    response = system.coordinator.handle(user("A9001"), "list of faculty")
    assert "Staff ticket" not in response.reply
    assert [r.agent for r in response.agent_results] == ["scheduling"]
    assert not system.handoffs.recent(user("A9001"))


def test_typo_in_student_id_suggests_the_closest(system, user):
    with pytest.raises(NotFound, match="Did you mean S1001"):
        system.agents["records"].use(RequestContext(user("A9001")), "get_student_profile",
                                     student_id="S10001")


def test_registrar_can_notify_a_student(system, user):
    result = system.agents["records"].use(RequestContext(user("A9001")), "notify_student",
                                          student_id="S1004", subject="Hold",
                                          body="Please contact the Bursar's Office.")
    assert "diego" in result["sent_to"] and system.store.read_log("notifications")


def test_assistant_examples_in_history_do_not_count_as_a_student(system, model, user):
    history = [{"role": "user", "content": "Profile"},
               {"role": "assistant", "content": "Which student? You can look up any student (S1001–S1012)."}]
    response = system.coordinator.handle(user("A9001"), "Enroll in or drop a course for any student",
                                         history)
    assert "Which student and which course?" in response.reply and model.seen == []


@pytest.mark.parametrize("uid, expected", [("A9001", "enroll or drop any student"),
                                           ("F2001", "your advisees"), ("S1001", "your GPA")])
def test_what_can_i_do_lists_role_capabilities(system, model, user, uid, expected):
    response = system.coordinator.handle(user(uid), "What can I do?")
    assert expected in response.reply and model.seen == []


def test_staff_transcript_order_is_answered_from_the_access_policy(system, model, user):
    result = system.agents["records"].run("Order an official transcript for S1001",
                                          RequestContext(user("A9001")))
    assert "only at the student's own request" in result.message and model.seen == []
    assert system.store.read_log("transcript_orders") == []
