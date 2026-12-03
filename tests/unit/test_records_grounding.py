"""Facts come from tools or grounding, never from a model's memory."""

from conftest import call, say

from registrar_agent.shared.models import RequestContext


def test_own_gpa_is_answered_from_the_record_without_the_model(system, model, user):
    result = system.agents["records"].run("What's my GPA?", RequestContext(user("S1001")))
    assert result.ok and "Cumulative GPA: **3.64**" in result.message
    assert model.seen == []


def test_own_grades_use_the_model_with_the_profile_as_grounding(system, model, user):
    model.script(call("get_course_history", student_id="S1001"), say("Here are your grades."))
    system.agents["records"].run("Show my grades", RequestContext(user("S1001")))
    assert "Cumulative GPA: **3.64**" in model.seen[0][0][1]["content"]


def test_specialist_without_facts_cannot_invent_them(system, model, user):
    # The model keeps answering from memory and never calls a tool.
    model.script(*[say("Fall classes start on September 1.") for _ in range(10)])
    result = system.agents["scheduling"].run("when do classes start", RequestContext(user("S1001")))
    assert "September 1" not in result.message and not result.ok
    assert "Registrar's Office" in result.message and "couldn't" not in result.message


def test_no_data_guidance_without_numbers_is_used(system, model, user):
    model.script(*[say("Office hours are not something I hold.") for _ in range(4)],
                 say("Office hours are listed on the course syllabus; the department office can confirm them."))
    rc = RequestContext(user("S1001"))
    result = system.agents["scheduling"].run("office hours of Dr. Liu", rc)
    assert result.ok and "syllabus" in result.message
    assert rc.handoff_reason is None  # no staff ticket for a simple unknown


def test_faculty_risk_report_is_built_without_the_model(system, model, user):
    result = system.agents["planning"].run("Show my advisees at academic risk",
                                           RequestContext(user("F2001")))
    assert result.ok and model.seen == []  # no model call at all
    assert result.message == system.agents["planning"].use(
        RequestContext(user("F2001")), "get_academic_risk_report")["summary_markdown"]


def test_faculty_risk_question_offers_only_the_risk_report(system, model, user):
    tools = system.agents["planning"].tools_for_request("advisees at academic risk",
                                                        RequestContext(user("F2001")))
    assert tools == frozenset({"get_academic_risk_report"})


def test_other_students_record_is_checked_by_the_access_policy(system, model, user):
    # The model refuses without calling any tool; the code-run access check
    # still lets that answer through, grounded in the real decision.
    model.script(say("You don't have access to S1002's grades."))
    result = system.agents["records"].run("Show me S1002's grades", RequestContext(user("S1001")))
    assert result.ok and "access" in result.message
    assert "access denied" in model.seen[0][0][1]["content"]
    assert system.audit.recent(student_id="S1002")[0]["outcome"] == "denied"


def test_bangla_question_is_answered_in_bangla_from_the_record(system, model, user):
    model.script(say("আপনার GPA **3.64**।"))
    rc = RequestContext(user("S1001"), original_message="আমার GPA কত?")
    result = system.agents["records"].run("আমার GPA কত?", rc)
    assert "3.64" in result.message and "আপনার" in result.message
    system_prompt, request = model.seen[0][0][0]["content"], model.seen[0][0][1]["content"]
    assert "answer in Bangla" in system_prompt and "Cumulative GPA: **3.64**" in request


def test_bangla_answer_is_kept_when_a_tool_has_its_own_summary(system, model, user):
    model.script(call("get_student_profile", student_id="S1001"), say("আপনার GPA **3.64**, কোনো hold নেই।"))
    rc = RequestContext(user("S1001"), original_message="আমার GPA কত আর কোনো hold আছে?")
    result = system.agents["records"].run("Get GPA and holds for S1001", rc)
    assert result.message == "আপনার GPA **3.64**, কোনো hold নেই।"
