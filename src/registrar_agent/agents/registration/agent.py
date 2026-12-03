"""Registration agent: enroll, add/drop, and validation."""

import re

from registrar_agent.agents.base import Agent
from registrar_agent.shared.errors import RegistrarError
from registrar_agent.shared.models import RequestContext, Role

_STUDENT_ID = re.compile(r"\b[Ss]\d{4}\b")
# Wording that reports a completed change (not "already enrolled" or "can enroll").
_CLAIMS_CHANGE = re.compile(
    r"\b(?:you(?:'|’)re|you are|is|are|was|were|has been|have been)\s+(?:now\s+)?"
    r"(?:enrolled|dropped|registered|added|waitlisted|removed)\b", re.I)
_NOT_A_CHANGE = re.compile(r"\balready\s+(?:enrolled|registered|waitlisted)\b|\bnot\s+(?:enrolled|registered)\b", re.I)


class RegistrationAgent(Agent):
    name = "registration"
    title = "Registration Agent"
    description = ("Checking whether a student can take a course, why registration is blocked "
                   "(holds), enrolling (with waitlists), and dropping courses for the "
                   "registration term.")
    tools = frozenset({
        "list_sections", "get_course", "validate_enrollment", "enroll_student", "drop_student",
        "get_student_schedule", "list_terms", "get_holds",
    })

    def finalize_answer(self, answer, grounding, tool_results, tools_used):
        """A change may only be reported if the enroll/drop tool actually ran."""
        wrote = {"enroll_student", "drop_student"} & set(tools_used)
        if not wrote and _CLAIMS_CHANGE.search(answer) and not _NOT_A_CHANGE.search(answer):
            return ("No registration change has been made yet. Say exactly what to do, for "
                    "example **Add MATH 210** or **Drop CS 320**, and I will process it."), False
        return answer, True

    def grounding(self, request: str, rc: RequestContext) -> str:
        """Registration term, holds and registration-term schedule, looked up in code,
        so the model neither asks for them nor checks the wrong term."""
        settings = self.settings
        lines = [f"Registration term: {settings.registration_term} (adds, drops and enrollments "
                 f"apply to it unless another term is named). The current term "
                 f"{settings.current_term} is closed for add/drop: changes there need a course "
                 "withdrawal (W)."]
        ids = [i.upper() for i in _STUDENT_ID.findall(request)]
        student_id = rc.user.user_id if rc.user.role is Role.STUDENT else (ids[0] if ids else None)
        if student_id:
            try:
                holds = self.use(rc, "get_holds", student_id=student_id)
                lines.append(f"Holds for {student_id}: " + ("; ".join(
                    f"{h['kind']} hold: {h['description']}" for h in holds)
                    + " (a hold blocks adding courses; dropping is still allowed)"
                    if holds else "none."))
                schedule = self.use(rc, "get_student_schedule", student_id=student_id,
                                    term=settings.registration_term)
                lines.append(f"{student_id}'s {settings.registration_term} registrations: " + (", ".join(
                    f"{r['course_code']} ({r['status']}, section_id {r['section_id']})"
                    for r in schedule) or "none yet."))
            except RegistrarError as error:
                lines.append(f"Student lookup: {error}")
        return "Registration facts (looked up for this request):\n" + "\n".join(lines)
