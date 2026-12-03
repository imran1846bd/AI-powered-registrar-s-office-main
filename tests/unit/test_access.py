import pytest

from registrar_agent.agents.compliance.access import AccessPolicy
from registrar_agent.shared.models import Role, User


class Facts:
    def advisor_of(self, student_id):
        return {"S1": "F1"}.get(student_id)

    def instructor_of(self, section_id):
        return {10: "F1"}.get(section_id)


STUDENT = User("S1", Role.STUDENT, "s")
OTHER_STUDENT = User("S2", Role.STUDENT, "s2")
ADVISOR = User("F1", Role.FACULTY, "f")
OTHER_FACULTY = User("F2", Role.FACULTY, "f2")
ADMIN = User("A1", Role.ADMIN, "a")


@pytest.mark.parametrize(
    ("user", "scope", "params", "allowed"),
    [
        (STUDENT, "student.read", {"student_id": "S1"}, True),
        (OTHER_STUDENT, "student.read", {"student_id": "S1"}, False),
        (ADVISOR, "student.read", {"student_id": "S1"}, True),
        (OTHER_FACULTY, "student.read", {"student_id": "S1"}, False),
        (ADMIN, "student.read", {"student_id": "S1"}, True),
        (STUDENT, "student.register", {"student_id": "S1"}, True),
        (ADVISOR, "student.register", {"student_id": "S1"}, False),
        (ADMIN, "student.register", {"student_id": "S1"}, True),
        (STUDENT, "student.transcript", {"student_id": "S1"}, True),
        (ADMIN, "student.transcript", {"student_id": "S1"}, False),
        (ADVISOR, "section.roster", {"section_id": 10}, True),
        (OTHER_FACULTY, "section.roster", {"section_id": 10}, False),
        (STUDENT, "section.roster", {"section_id": 10}, False),
        (ADVISOR, "faculty.self", {"faculty_id": "F1"}, True),
        (OTHER_FACULTY, "faculty.self", {"faculty_id": "F1"}, False),
        (STUDENT, "admin.read", {}, False),
        (ADMIN, "admin.read", {}, True),
        (ADMIN, "made.up.scope", {}, False),
    ],
)
def test_access_policy_table(user, scope, params, allowed):
    assert AccessPolicy(Facts()).check(user, scope, params).allowed is allowed
