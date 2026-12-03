"""Access control rules owned by the Policy & Compliance agent.

The rules follow policies/ferpa.md. Any scope or relationship not listed
here is denied.
"""

from typing import Any, Protocol

from registrar_agent.shared.models import Decision, Role, User

FERPA = "policies/ferpa.md"


class RelationshipFacts(Protocol):
    def advisor_of(self, student_id: str) -> str | None: ...

    def instructor_of(self, section_id: str) -> str | None: ...


class AccessPolicy:
    """Decide whether a user may use a scope on the record named in params."""

    def __init__(self, facts: RelationshipFacts) -> None:
        self.facts = facts

    def __call__(self, user: User, scope: str, params: dict[str, Any]) -> Decision:
        return self.check(user, scope, params)

    def check(self, user: User, scope: str, params: dict[str, Any]) -> Decision:
        student_id = params.get("student_id")
        is_admin = user.role is Role.ADMIN

        if scope == "student.read":
            if not student_id:
                return Decision(False, "no student specified")
            if user.role is Role.STUDENT and user.user_id == student_id:
                return Decision(True, "student viewing own record", FERPA)
            if user.role is Role.FACULTY and self.facts.advisor_of(student_id) == user.user_id:
                return Decision(True, "academic advisor (legitimate educational interest)", FERPA)
            if is_admin:
                return Decision(True, "registrar staff (legitimate educational interest)", FERPA)
            return Decision(False, "records are visible only to the student, their advisor, "
                                   "and registrar staff", FERPA)

        if scope == "student.register":
            if user.role is Role.STUDENT and user.user_id == student_id:
                return Decision(True, "student changing own registration",
                                "policies/registration.md")
            if is_admin and student_id:
                return Decision(True, "registrar staff acting on student's behalf",
                                "policies/registration.md")
            return Decision(False, "only the student or registrar staff may change a "
                                   "registration", "policies/registration.md")

        if scope == "student.transcript":
            if user.role is Role.STUDENT and user.user_id == student_id:
                return Decision(True, "student requesting own transcript", "policies/transcripts.md")
            return Decision(False, "official transcripts are released only at the student's "
                                   "own request", "policies/transcripts.md")

        if scope == "section.roster":
            section_id = params.get("section_id")
            if is_admin:
                return Decision(True, "registrar staff", FERPA)
            if user.role is Role.FACULTY and section_id is not None \
                    and self.facts.instructor_of(section_id) == user.user_id:
                return Decision(True, "instructor of record for the section", FERPA)
            return Decision(False, "rosters are visible only to the section's instructor and "
                                   "registrar staff", FERPA)

        if scope == "faculty.self":
            if is_admin or (user.role is Role.FACULTY and params.get("faculty_id") == user.user_id):
                return Decision(True, "faculty viewing own advising and teaching", FERPA)
            return Decision(False, "faculty information is visible only to that faculty member",
                            FERPA)

        if scope == "analytics.grades":
            if is_admin:
                return Decision(True, "registrar staff course statistics", FERPA)
            if user.role is Role.FACULTY and params.get("instructor_id") == user.user_id:
                return Decision(True, "instructor viewing only their own course statistics", FERPA)
            return Decision(False, "course statistics are restricted to the instructor's own teaching or registrar staff", FERPA)

        if scope == "analytics.cohort":
            if is_admin:
                return Decision(True, "registrar staff student cohort report", FERPA)
            if user.role is Role.FACULTY and params.get("advisor_id") == user.user_id:
                return Decision(True, "advisor viewing only their own advisees", FERPA)
            return Decision(False, "student cohort reports are restricted to the advisor's own advisees or registrar staff", FERPA)

        if scope == "admin.read":
            if is_admin:
                return Decision(True, "registrar staff", FERPA)
            return Decision(False, "restricted to registrar staff", FERPA)

        return Decision(False, f"unknown scope {scope!r}")
