"""Questions get answers; only report requests get the full report."""

import pytest
from conftest import call, say

from registrar_agent.agents.base import wants_direct_answer
from registrar_agent.shared.models import RequestContext


@pytest.mark.parametrize("message, request_text, expected", [
    ("so i am cs student why show mathemadietes", "", True),
    ("when i get pass", "", True),
    ("how many cosue i need to pass for graduation", "", True),
    ("so what is the dept name", "", True),
    ("Who accessed my record?", "", True),
    ("for me", "Explain how many courses S1002 still needs", True),
    ("for me", "Plan my graduation roadmap", True),
    ("Run my degree audit", "Run degree audit", False),
    ("show my audit", "", False),
])
def test_wants_direct_answer(message, request_text, expected):
    assert wants_direct_answer(message, request_text) is expected


def test_why_question_gets_the_explanation_not_the_audit_table(system, model, user):
    model.script(call("run_degree_audit", student_id="S1002"),
                 say("Math cognates are required because CS courses build on them."))
    rc = RequestContext(user("S1002"), original_message="so i am cs student why show mathemadietes")
    result = system.agents["planning"].run("Explain why math cognates are required", rc)
    assert result.message == "Math cognates are required because CS courses build on them."


def test_profile_includes_department(system, user):
    profile = system.agents["records"].use(RequestContext(user("S1002")), "get_student_profile",
                                           student_id="S1002")
    assert profile["department"] == "Computer Science"
    assert "Department: Computer Science (Turing Hall)" in profile["summary_markdown"]


def test_recommendations_report_full_sections_and_clashes(system, user):
    rc = RequestContext(user("S1002"))
    picks = {p["code"]: p for p in system.agents["planning"].use(
        rc, "recommend_courses", student_id="S1002", term="SP2027")}
    assert picks["CS 102"]["status"] == "full" and "waitlist" in picks["CS 102"]["note"]
    assert "MATH 210" in picks["MATH 152"]["note"] and "MATH 152" in picks["MATH 210"]["note"]
    # Courses that can be registered now are listed first.
    assert list(picks)[-1] == "CS 102"
    plan = system.agents["planning"].use(rc, "get_advising_plan", student_id="S1002")
    assert [c["course_code"] for c in plan["selected_courses"]] == ["MATH 152"]


def test_faculty_can_be_found_by_research_topic_even_with_typos(system, user):
    rc = RequestContext(user("S1002"))
    rows = system.agents["scheduling"].use(rc, "list_faculty", topic="cyber scueity")
    assert [r["name"] for r in rows] == ["Alan Okafor", "Priya Raman"]
    assert "Cybersecurity" in rows[0]["matches"]["research_areas"]
    assert "CS 330 Computer Networks" in rows[0]["courses_taught"]
    ml = system.agents["scheduling"].use(rc, "list_faculty", topic="machine learning")
    assert [r["name"] for r in ml] == ["Grace Liu"]


def test_faculty_rows_include_department_office_contact(system, user):
    rows = system.agents["scheduling"].use(RequestContext(user("S1002")), "list_faculty", dept="CS")
    liu = next(r for r in rows if r["name"] == "Grace Liu")
    assert liu["email"] and "555-0300" in liu["department_office"]
