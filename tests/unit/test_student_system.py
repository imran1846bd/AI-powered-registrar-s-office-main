import pytest

from registrar_agent.shared.errors import ValidationFailed
from registrar_agent.tools import catalog, student_system
from registrar_agent.tools.base import ToolEnv
from registrar_agent.tools.student_system import class_standing, compute_gpa


@pytest.fixture
def env(system):
    return ToolEnv(system.store, system.settings)


def section_id(env, code, term="SP2027", section_no="01"):
    sections = catalog.list_sections(env, term=term, course_code=code)
    return next(s["section_id"] for s in sections if s["section_no"] == section_no)


def failed_checks(validation):
    return {c["check"] for c in validation["checks"] if not c["ok"]}


def test_gpa_uses_latest_attempt_and_credit_weights():
    history = [
        {"course_code": "CS 101", "credits": 3, "grade": "F", "status": "completed"},
        {"course_code": "CS 101", "credits": 3, "grade": "B", "status": "completed"},
        {"course_code": "MATH 151", "credits": 4, "grade": "A", "status": "completed"},
        {"course_code": "CS 102", "credits": 3, "grade": None, "status": "enrolled"},
    ]
    gpa, earned = compute_gpa(history)
    assert gpa == round((3 * 3.0 + 4 * 4.0) / 7, 2)
    assert earned == 7


@pytest.mark.parametrize(("credits", "standing"),
                         [(0, "Freshman"), (30, "Sophomore"), (60, "Junior"), (90, "Senior")])
def test_class_standing_thresholds(credits, standing):
    assert class_standing(credits) == standing


def test_prerequisite_below_minimum_grade_blocks(env):
    # Chloe (S1003) earned a D in CS 220, a prerequisite of CS 450.
    validation = student_system.validate_enrollment(
        env, student_id="S1003", section_id=section_id(env, "CS 450"))
    assert "Prerequisites" in failed_checks(validation)
    assert not validation["eligible"]


def test_in_progress_prerequisite_counts_provisionally(env):
    # Ben (S1002) is taking CS 101 this term, so CS 102 next term is allowed.
    validation = student_system.validate_enrollment(
        env, student_id="S1002", section_id=section_id(env, "CS 102"))
    assert "Prerequisites" not in failed_checks(validation)


def test_registration_hold_blocks(env):
    validation = student_system.validate_enrollment(
        env, student_id="S1011", section_id=section_id(env, "PHYS 271"))
    assert "Holds" in failed_checks(validation)


def test_time_conflict_detected(env):
    # MATH 152 and MATH 210 both meet MWF 10:00 in Spring 2027.
    student_system.enroll_student(env, student_id="S1002", section_id=section_id(env, "MATH 210"))
    validation = student_system.validate_enrollment(
        env, student_id="S1002", section_id=section_id(env, "MATH 152"))
    assert failed_checks(validation) == {"Time conflicts"}


def test_cannot_register_in_a_closed_term(env):
    validation = student_system.validate_enrollment(
        env, student_id="S1002", section_id=section_id(env, "CS 102", term="FA2026"))
    assert "Registration window" in failed_checks(validation)


def test_full_section_waitlists_then_promotes_on_drop(env):
    full = section_id(env, "CS 102")  # capacity 2, already full
    result = student_system.enroll_student(env, student_id="S1002", section_id=full)
    assert result["status"] == "waitlisted"

    dropped = student_system.drop_student(env, student_id="S1008", section_id=full)
    assert dropped["promoted_student_id"] == "S1002"
    schedule = student_system.get_student_schedule(env, student_id="S1002", term="SP2027")
    assert [s["status"] for s in schedule if s["course_code"] == "CS 102"] == ["enrolled"]


def test_enroll_rejects_ineligible_student(env):
    with pytest.raises(ValidationFailed):
        student_system.enroll_student(env, student_id="S1011",
                                      section_id=section_id(env, "PHYS 271"))
