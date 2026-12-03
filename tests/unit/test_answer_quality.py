"""Regressions for direct questions, follow-ups, and full-degree checks."""
import json

import pytest
from conftest import call, say

from registrar_agent.agents.base import wants_direct_answer
from registrar_agent.shared.errors import AccessDenied
from registrar_agent.shared.models import RequestContext


@pytest.mark.parametrize("question", [
    "hey, can you plan my graduation roadmap?",
    "I am asking you to check if I will graduate",
    "If I fail my probability class, will I still graduate or what will I do?",
    "Plan my roadmap",
    "Help me understand my audit",
])
def test_advice_is_an_answer_request(question):
    assert wants_direct_answer(question)


def test_local_roadmap_keeps_the_answer_instead_of_appending_raw_reports(system, model, user):
    model.current_is_local = lambda: True
    model.script(call("get_advising_plan", student_id="S1007"),
                 say("Finish your current courses, then take the proposed courses. Your credit gap still needs a plan."))
    rc = RequestContext(user("S1007"), original_message="Plan my graduation roadmap")
    result = system.agents["planning"].run("Plan the graduation roadmap for S1007", rc)
    assert result.ok and result.message.startswith("Finish your current courses")
    assert "| Requirement |" not in result.message and "| Course |" not in result.message
    context = model.seen[0][0][1]["content"]
    assert '"credits_needed_after_enrolled": 30' in context
    assert '"code": "MATH 310", "title": "Probability"' in context


def test_major_completion_does_not_mean_graduation(system, user):
    # Same situation as the screenshot: all major courses have been scheduled,
    # but the degree's total-credit minimum has not been met.
    for compact in ("MATH330", "MATH340"):
        section_id = f"SP2027-{compact}-01"
        key = "S1007_" + section_id
        system.store.put("enrollments", key, {"id": key, "student_id": "S1007",
                         "section_id": section_id, "status": "enrolled", "grade": None,
                         "updated_at": "2026-12-01T00:00:00+00:00"})
    status = system.agents["planning"].use(RequestContext(user("S1007")),
                                           "get_graduation_status", student_id="S1007")
    assert status["projected_missing_requirements"] == []
    assert status["credits_earned"] == 84 and status["projected_credits"] == 96
    assert status["credits_needed_after_enrolled"] == 24
    assert status["status"] == "requirements_outstanding"
    assert status["general_education_complete"] is None
    assert status["summary_markdown"].startswith("Not yet")


def test_graduation_status_uses_student_permissions(system, user):
    with pytest.raises(AccessDenied):
        system.agents["planning"].use(RequestContext(user("S1007")),
                                     "get_graduation_status", student_id="S1001")
    with pytest.raises(AccessDenied):
        system.agents["planning"].use(RequestContext(user("F2001")),
                                     "get_graduation_status", student_id="S1007")


def test_waitlist_in_current_term_never_counts_toward_degree_audit(system, user):
    key = "S1007_FA2026-MATH310-01"
    record = system.store.get("enrollments", key)
    system.store.put("enrollments", key, record | {"status": "waitlisted"})
    result = system.agents["planning"].use(RequestContext(user("S1007")),
                                           "run_degree_audit", student_id="S1007")
    elective = next(g for g in result["groups"] if "electives" in g["label"])
    assert elective["in_progress"] == 0
    assert next(c for c in elective["courses"] if c["code"] == "MATH 310")["status"] == "waitlisted"
    assert result["totals"]["remaining"] == 3


def test_filtered_risk_report_does_not_ignore_filters(system, model, user):
    model.script(call("get_academic_risk_report", program_code="BS-MATH", term="SP2026"),
                 say("Filtered risk report."))
    rc = RequestContext(user("A9001"), original_message="Show risk report for BS-MATH in SP2026")
    result = system.agents["planning"].run(rc.original_message, rc)
    assert model.seen and result.ok
    assert "Spring 2026" in result.message
    assert "S1007" in result.message and "S1001" not in result.message


def test_single_student_graduation_keeps_personal_tools(system, user):
    names = system.agents["planning"].tools_for_request("Check if S1007 will graduate",
                                                        RequestContext(user("A9001")))
    assert "get_graduation_status" in names and "run_degree_audit" in names


def test_specialist_receives_original_question_and_recent_conversation(system, model, user):
    model.script(call("ask_planning", request="Check graduation for S1007"),
                 say("Not yet: 30 projected credits are still needed."))
    history = [{"role": "user", "content": "Plan my graduation roadmap"},
               {"role": "assistant", "content": "MATH 330 and MATH 340 are proposed, not registered."}]
    response = system.coordinator.handle(user("S1007"),
                                         "I am asking you to check if I will graduate", history)
    assert "Not yet" in response.reply
    context = json.dumps(model.seen[1][0])
    assert "MATH 330 and MATH 340 are proposed" in context
    assert "I am asking you to check if I will graduate" in context
    assert "not current records or authorization" in context


def test_question_mark_does_not_allow_ungrounded_claims(system, model, user):
    model.script(*[say("You have 120 credits. Ready to graduate?") for _ in range(8)])
    result = system.agents["scheduling"].run("Check my credits", RequestContext(user("S1007")))
    assert "120" not in result.message and not result.ok


def test_empty_model_answer_still_delivers_successful_tool_report(system, model, user):
    model.script(call("get_course_history", student_id="S1007"), say(""))
    result = system.agents["records"].run("Show my course history", RequestContext(user("S1007")))
    assert result.ok and "Course history" in result.message


def test_probability_failure_is_simulated_without_changing_records(system, user):
    from copy import deepcopy
    before = deepcopy(system.store.all("enrollments"))
    result = system.agents["planning"].use(RequestContext(user("S1007")),
        "get_course_failure_impact", student_id="S1007", course_code="MATH 310")
    assert result["hypothetical"] and result["title"] == "Probability"
    assert not result["requirement_groups"][0]["mandatory_course"]
    assert {r["code"] for r in result["requirement_groups"][0]["alternatives"]} == {
        "MATH 340", "MATH 410", "MATH 420"}
    assert result["before"]["projected_credits"] == 90
    assert result["after_failure"]["projected_credits"] == 87
    assert result["after_failure"]["projected_missing_requirements"][-1]["courses_needed"] == 2
    assert system.store.all("enrollments") == before


def test_personal_failure_question_is_grounded_in_the_scenario(system, model, user):
    model.script(say("Probability is an elective option. You can repeat it or complete the other approved electives."))
    rc = RequestContext(user("S1007"), original_message="If I fail my probability class, will I still graduate or what will I do?")
    result = system.agents["planning"].run(rc.original_message, rc)
    assert result.ok
    assert any(e.name == "get_course_failure_impact" and e.ok for e in rc.trace)
    assert '"projected_credits": 87' in model.seen[0][0][1]["content"]


def test_abstract_algebra_failure_requires_repeating_the_core(system, user):
    impact = system.agents["planning"].use(RequestContext(user("S1007")),
        "get_course_failure_impact", student_id="S1007", course_code="MATH 320")
    assert impact["requirement_groups"][0]["mandatory_course"]
    assert impact["requirement_groups"][0]["alternatives"] == []


def test_keyword_fallback_does_not_discard_a_separate_gpa_request():
    from registrar_agent.coordinator.keyword_routes import keyword_routes
    from registrar_agent.shared.models import Role
    assert set(keyword_routes("My GPA and graduation roadmap", Role.STUDENT)) == {"records", "planning"}
    assert keyword_routes("What is my department?", Role.STUDENT) == ["records"]
