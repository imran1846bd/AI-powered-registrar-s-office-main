"""Analytic ground truth, empty data, forecasts, advising and role boundaries."""
from copy import deepcopy
import pytest
from registrar_agent.shared.errors import AccessDenied, NotFound
from registrar_agent.shared.models import RequestContext
from registrar_agent.tools.student_system import Snapshot, _overlaps


def invoke(system, uid, name, **kwargs):
    agent = "scheduling" if name == "get_grade_statistics" else "planning"
    return system.agents[agent].use(RequestContext(system.users.get(uid)), name, **kwargs)


def put_grade(system, sid, section, grade, status="completed"):
    if system.store.get("sections", section) is None:
        compact = section.split("-")[1]
        source = next(row for row in system.store.all("sections") if row["course_code"].replace(" ", "") == compact)
        system.store.put("sections", section, source | {"id": section, "term": section.split("-")[0]})
    key = sid + "_" + section
    system.store.put("enrollments", key, {"id": key, "student_id": sid, "section_id": section,
                     "status": status, "grade": grade, "updated_at": "2026-01-01T00:00:00+00:00"})


def test_grade_distribution_counts_and_exclusions(system):
    section = "SP2026-CS101-01"
    for row in system.store.all("enrollments"):
        if row["section_id"] == section:
            system.store.delete("enrollments", row["id"])
    for sid, grade, status in [("S1001","A","completed"),("S1002","B","completed"),
        ("S1003","F","completed"),("S1004","P","completed"),("S1005",None,"enrolled"),
        ("S1006","F","waitlisted"),("S1007","F","dropped")]:
        put_grade(system,sid,section,grade,status)
    report = invoke(system,"A9001","get_grade_statistics",term="SP2026",course_code="cs101")
    assert report["distribution"]["A"] == report["distribution"]["B"] == report["distribution"]["F"] == 1
    assert report["graded_attempts"] == 3 and report["average_gpa"] == 2.33
    assert report["failure_rate"] == 33.3 and report["pending"] == report["non_gpa_results"] == 1
    assert len(report["courses"]) == 1 and report["courses"][0]["graded_attempts"] == 3


def test_repeated_attempts_count_individually_in_grade_distribution(system):
    snapshot=Snapshot.load(system.store)
    for row in system.store.all("enrollments"):
        if snapshot.sections[row["section_id"]]["course_code"] == "CS 101":
            system.store.delete("enrollments",row["id"])
    put_grade(system,"S1001","FA2023-CS101-01","A")
    put_grade(system,"S1001","SP2024-CS101-01","F")
    report=invoke(system,"A9001","get_grade_statistics",course_code="CS 101")
    assert report["graded_attempts"]==2 and report["average_gpa"]==2.0
    assert report["failure_rate"]==50.0


def test_empty_and_invalid_grade_filters(system):
    report=invoke(system,"A9001","get_grade_statistics",term="SP2027")
    assert report["graded_attempts"] == 0
    assert report["average_gpa"] is None and report["failure_rate"] is None
    assert report["pending"]>0
    with pytest.raises(NotFound):
        invoke(system,"A9001","get_grade_statistics",dept="UNKNOWN")
    with pytest.raises(NotFound):
        invoke(system,"A9001","get_grade_statistics",term="BAD")


def test_faculty_statistics_cannot_widen_to_other_teachers(system):
    report=invoke(system,"F2001","get_grade_statistics")
    assert report["filters"]["instructor_id"] == "F2001"
    own={row["course_code"] for row in system.store.all("sections") if row["instructor_id"]=="F2001"}
    assert {row["course_code"] for row in report["courses"]} <= own
    with pytest.raises(AccessDenied):
        invoke(system,"F2001","get_grade_statistics",instructor_id="F2002")
    with pytest.raises(AccessDenied):
        invoke(system,"S1001","get_grade_statistics")


@pytest.mark.parametrize("name",["get_graduation_report","get_academic_risk_report","get_advisor_report"])
def test_cohort_reports_are_scoped_and_audited(system,name):
    report=invoke(system,"F2001",name)
    assert {row["student_id"] for row in report["students"]} == {"S1001","S1004"}
    assert system.audit.recent(student_id="S1004")[0]["tool"] == name
    with pytest.raises(AccessDenied):
        invoke(system,"F2001",name,advisor_id="F2002")
    with pytest.raises(AccessDenied):
        invoke(system,"S1001",name)
    filtered=invoke(system,"A9001",name,program_code="BS-MATH")
    assert all(row["program_code"]=="BS-MATH" for row in filtered["students"])


def test_graduation_requires_recorded_general_education_and_final_grades(system):
    student=system.store.get("students","S1001")
    system.store.put("students","S1001",student|{"general_education_complete":True})
    rows=invoke(system,"A9001","get_graduation_report")["students"]
    assert next(row for row in rows if row["student_id"]=="S1001")["status"]=="on_track_pending_grades"
    put_grade(system,"S1001","FA2026-CS450-01","A")
    def row():
        return next(row for row in invoke(system,"A9001","get_graduation_report")["students"] if row["student_id"]=="S1001")
    assert row()["status"]=="ready_for_review"
    system.store.put("students","S1001",student)
    assert row()["status"]=="verification_required"
    system.store.put("students","S1001",student|{"general_education_complete":False})
    assert row()["status"]=="requirements_outstanding"


def test_waitlisted_course_does_not_count_as_projected_graduation(system):
    put_grade(system,"S1001","FA2026-CS450-01",None,"waitlisted")
    row=next(row for row in invoke(system,"A9001","get_graduation_report")["students"] if row["student_id"]=="S1001")
    assert row["status"]=="requirements_outstanding"
    assert row["projected_missing_requirements"]


def test_risk_flags_distinguish_no_grades_low_terms_and_probation(system):
    report=invoke(system,"A9001","get_academic_risk_report")
    assert next(row for row in report["students"] if row["student_id"]=="S1002")["status"]=="no_graded_history"
    snapshot=Snapshot.load(system.store)
    for enrollment in system.store.all("enrollments"):
        if enrollment["student_id"]=="S1001" and snapshot.sections[enrollment["section_id"]]["term"]=="SP2026":
            put_grade(system,"S1001",enrollment["section_id"],"F")
    watched=next(row for row in invoke(system,"A9001","get_academic_risk_report")["students"] if row["student_id"]=="S1001")
    assert watched["gpa"]>=2 and watched["status"]=="advising_watch"
    historical=next(row for row in invoke(system,"A9001","get_academic_risk_report",term="FA2025")["students"] if row["student_id"]=="S1001")
    assert historical["status"]=="good_standing"
    for enrollment in system.store.all("enrollments"):
        if enrollment["student_id"]=="S1001" and enrollment["status"]=="completed":
            put_grade(system,"S1001",enrollment["section_id"],"F")
    risk=next(row for row in invoke(system,"A9001","get_academic_risk_report")["students"] if row["student_id"]=="S1001")
    assert risk["status"]=="priority_review" and risk["review_required"]
    assert risk["dismissal_decision"]=="not_determined"


def test_gpa_boundary_two_is_not_probation(system):
    for enrollment in system.store.all("enrollments"):
        if enrollment["student_id"]=="S1002":
            system.store.delete("enrollments",enrollment["id"])
    put_grade(system,"S1002","SP2026-CS101-01","C")
    row=next(row for row in invoke(system,"A9001","get_academic_risk_report")["students"] if row["student_id"]=="S1002")
    assert row["gpa"]==2.0 and row["status"]=="good_standing"


def test_advising_proposal_is_jointly_feasible_and_read_only(system):
    before=deepcopy(system.store.all("enrollments"))
    plan=invoke(system,"F2001","get_advising_plan",student_id="S1004")
    assert plan["proposed_total_credits"]<=system.settings.max_credits
    for i,first in enumerate(plan["selected_courses"]):
        assert all(not _overlaps(first,second) for second in plan["selected_courses"][i+1:])
    assert system.store.all("enrollments")==before
    assert "No registration has been changed" in plan["summary_markdown"]
    with pytest.raises(AccessDenied):
        invoke(system,"F2001","get_advising_plan",student_id="S1005")
    own=invoke(system,"S1002","get_advising_plan",student_id="S1002")
    assert own["student_id"]=="S1002"


def test_cross_course_average_is_credit_weighted(system):
    snapshot=Snapshot.load(system.store)
    for row in system.store.all("enrollments"):
        if snapshot.sections[row["section_id"]]["term"]=="SP2026":
            system.store.delete("enrollments",row["id"])
    put_grade(system,"S1001","SP2026-CS101-01","A")
    put_grade(system,"S1002","SP2026-MATH151-01","F")
    report=invoke(system,"A9001","get_grade_statistics",term="SP2026")
    assert report["graded_attempts"]==2 and report["average_gpa"]==1.71
    assert report["failure_rate"]==50.0


def test_advising_joint_credit_limit_and_conflicts(system):
    from dataclasses import replace
    before=deepcopy(system.store.all("enrollments"))
    plan=invoke(system,"A9001","get_advising_plan",student_id="S1003")
    assert len(plan["selected_courses"])>=2
    assert not _overlaps(*plan["selected_courses"][:2])
    system.tools.env=replace(system.tools.env,settings=replace(system.settings,max_credits=4))
    limited=invoke(system,"A9001","get_advising_plan",student_id="S1003")
    assert limited["proposed_total_credits"]<=4 and limited["blocked_courses"]
    assert system.store.all("enrollments")==before
    fresh=invoke(system,"A9001","get_advising_plan",student_id="S1002")
    assert all(course["course_code"]!="CS 102" for course in fresh["selected_courses"])


def test_optional_model_null_placeholders_preserve_faculty_scope(system):
    report=invoke(system,"F2001","get_graduation_report",program_code="ALL",advisor_id="<NIL>",term="null")
    assert {row["student_id"] for row in report["students"]}=={"S1001","S1004"}
    assert report["term"]==system.settings.current_term
