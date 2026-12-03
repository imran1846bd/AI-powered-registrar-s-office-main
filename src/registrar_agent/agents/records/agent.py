"""Student Records agent: profiles, grades, GPA, and transcripts."""

import re

from registrar_agent.agents.base import Agent, is_bangla, wants_direct_answer
from registrar_agent.shared.errors import RegistrarError
from registrar_agent.shared.models import RequestContext, Role

# A student asking about their own record ("my GPA", "আমার GPA কত?").
_OWN_RECORD = re.compile(r"\b(?:gpa|grades?|credits?|standing|holds?|profile|advisor|program|"
                         r"major|status)\b|জিপিএ|গ্রেড|রেজাল্ট|ক্রেডিট", re.I)
# Course-by-course questions need get_course_history and the model.
_COURSE_LEVEL = re.compile(r"\b(?:grades?|transcripts?|history|courses?|classes)\b|গ্রেড|রেজাল্ট", re.I)
_STUDENT_ID = re.compile(r"\b[SFA]\d{4}\b", re.I)


class RecordsAgent(Agent):
    name = "records"
    title = "Student Records Agent"
    description = ("Student profiles, grades, GPA, class standing, holds, unofficial and "
                   "official transcripts, who accessed a record, advisee and student lists, "
                   "and sending a notification email to a student (registrar staff).")
    tools = frozenset({
        "get_student_profile", "get_course_history", "get_holds", "order_official_transcript",
        "student_disclosure_history", "list_advisees", "list_students", "notify_student",
    })

    def grounding(self, request: str, rc: RequestContext) -> str:
        """Look up a student's own profile in code, so their GPA, credits and
        holds are always real numbers, even when a small model skips the tool."""
        if rc.user.role is not Role.STUDENT or not (_OWN_RECORD.search(request)
                                                    or _STUDENT_ID.search(request)):
            return ""
        other_ids = {i.upper() for i in _STUDENT_ID.findall(request)} - {rc.user.user_id}
        if other_ids:
            # About someone else: run the real access check now, so the answer
            # rests on the permission decision (and its audit entry), not on a
            # model that may refuse without ever calling a tool.
            lines = []
            for other in sorted(other_ids):
                try:
                    self.use(rc, "get_student_profile", student_id=other)
                    lines.append(f"{other}: access allowed; use your tools for the details.")
                except RegistrarError as error:
                    lines.append(f"{other}: access denied: {error}")
            return "Access check for other students' records:\n" + "\n".join(lines)
        try:
            profile = self.use(rc, "get_student_profile", student_id=rc.user.user_id)
        except RegistrarError:
            return ""
        return ("Student record from the university database for the signed-in student (answer from these facts; "
                "use get_course_history for course-by-course grades):\n\n"
                + profile["summary_markdown"])

    def _transcript_for_someone_else(self, request: str, rc: RequestContext) -> str | None:
        """Staff or faculty asking to order a student's official transcript: the
        access policy decides, and its reason is the answer (nothing is ordered)."""
        if rc.user.role is Role.STUDENT or not re.search(r"\btranscripts?\b", request, re.I) \
                or not re.search(r"\b(?:order|send|request|mail|release)\b", request, re.I):
            return None
        ids = sorted({i.upper() for i in _STUDENT_ID.findall(request) if i.upper().startswith("S")})
        if not ids:
            return None
        decision = self.tool_layer.authorizer(rc.user, "student.transcript", {"student_id": ids[0]})
        if decision.allowed:
            return None
        rc.record("agent", self.name, f"transcript order for {ids[0]} not allowed: {decision.basis}")
        return (f"An official transcript for {ids[0]} can't be ordered from a staff or faculty "
                f"account: {decision.basis} ({decision.policy_ref}). Ask the student to order it "
                "from their own account (it costs $10 per copy), or send them a notification "
                f"asking them to, for example: **Notify {ids[0]}: please order your official "
                "transcript from the student portal.**")

    def direct_result(self, request: str, rc: RequestContext) -> str | None:
        """A student's own GPA, credits, standing, holds or advisor: the profile
        summary is the complete answer, so no model can misstate it."""
        transcript = self._transcript_for_someone_else(request, rc)
        if transcript:
            return transcript
        asked = rc.original_message or request
        if is_bangla(asked) or wants_direct_answer(asked) or not _OWN_RECORD.search(asked):
            # Bangla, a specific question ("what is my department?"), or a
            # request the coordinator reworded: the model answers it from the
            # same record, which is in its grounding.
            return None
        if (rc.user.role is not Role.STUDENT or not _OWN_RECORD.search(request)
                or _COURSE_LEVEL.search(request.split("\n\n(Answer only")[0])
                or re.search(r"\b(?:order|send)\b", request, re.I)
                or {i.upper() for i in _STUDENT_ID.findall(request)} - {rc.user.user_id}):
            return None
        return self.use(rc, "get_student_profile", student_id=rc.user.user_id)["summary_markdown"]
