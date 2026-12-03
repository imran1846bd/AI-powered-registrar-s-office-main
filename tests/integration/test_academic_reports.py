from fastapi.testclient import TestClient
from conftest import call, say, login_as
from registrar_agent.channels.portal_chat import create_app


def test_analytics_api_auth_filters_and_faculty_boundaries(system):
    client=TestClient(create_app(system))
    assert client.get("/api/analytics/grades").status_code==401
    login_as(client,system,"S1001")
    assert client.get("/api/analytics/grades").status_code==403
    assert client.get("/api/dashboard").json()["advising_plan"]["student_id"]=="S1001"
    login_as(client,system,"F2001")
    faculty=client.get("/api/dashboard").json()
    for kind in ["graduation","risk","advising"]:
        assert {row["student_id"] for row in faculty["analytics"][kind]["students"]}=={"S1001","S1004"}
    grades=client.get("/api/analytics/grades?term=SP2026&dept=CS").json()
    assert grades["filters"]["instructor_id"]=="F2001"
    assert client.get("/api/analytics/grades?term=BAD").status_code==400
    # Unexpected query parameters cannot widen the server-derived teaching scope.
    scoped=client.get("/api/analytics/grades?instructor_id=F2002").json()
    assert scoped["filters"]["instructor_id"]=="F2001"
    login_as(client,system,"A9001")
    assert client.get("/api/analytics/graduation?program_code=BS-MATH").json()["total_students"]==4
    assert client.get("/api/analytics/risk").json()["total_students"]==12
    assert client.get("/api/analytics/unknown").status_code==404


def test_coordinator_can_delegate_grade_and_student_cohort_reports(system,model,user):
    model.script(call("ask_scheduling",request="Grade distribution for CS in SP2026"),
                 call("get_grade_statistics",dept="CS",term="SP2026"),say("Here are the results."),
                 call("ask_planning",request="Graduation readiness for current term"),
                 # The planning agent builds this staff report in code: no model turns.
                 say("Reports complete."))
    result=system.coordinator.handle(user("A9001"),"Show CS grade statistics for SP2026 and graduation readiness")
    assert [row.agent for row in result.agent_results]==["scheduling","planning"]
    assert "Course grade statistics" in result.reply and "Graduation readiness" in result.reply
    assert "verification" in result.reply.lower()
