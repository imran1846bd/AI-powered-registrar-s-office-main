"""Academic Planning agent: degree audit, what-if analysis, and course recommendations."""

import re

import json

from registrar_agent.agents.base import Agent, is_bangla, wants_direct_answer
from registrar_agent.shared.errors import RegistrarError
from registrar_agent.shared.models import Role


class PlanningAgent(Agent):
    name = "planning"
    title = "Academic Planning Agent"
    description = ("Arithmetic expressions, degree audits, progress toward graduation, what-if analysis for "
                   "switching majors, next-term course plans, graduation readiness cohorts, and academic risk / probation / dismissal-review reports.")
    tools = frozenset({
        "calculate_expression", "run_degree_audit", "recommend_courses", "list_programs", "list_sections", "get_course",
        "get_graduation_report", "get_academic_risk_report", "get_advising_plan", "get_advisor_report",
        "get_student_profile",
        "get_graduation_status",
        "get_course_failure_impact",
    })

    def tools_for_request(self, request, rc):
        # Group requests have no single student identity. Keep cohort tools in
        # the native model interface rather than inviting invented student IDs.
        text = request.casefold()
        single_student = bool(re.search(r"\bs\d{4,6}\b", text))
        if not single_student and ("advisees" in text or "all my students" in text
                                   or rc.user.role is not Role.STUDENT):
            # A group report: offer only the report the question names, so a
            # small model cannot pick the wrong one.
            if re.search(r"risk|probation|dismissal", text):
                return frozenset({"get_academic_risk_report"})
            if re.search(r"graduat", text):
                return frozenset({"get_graduation_report"})
            if "advisees" in text or "all my students" in text:
                return frozenset({"get_advisor_report", "get_graduation_report",
                                  "get_academic_risk_report", "list_programs"})
        return self.tools

    def grounding(self, request, rc):
        """Graduation questions need the policy (application and deadline) as well
        as the audit numbers: retrieve it in code."""
        knowledge = getattr(self.tool_layer.env, "knowledge", None)
        if knowledge is None:
            return ""
        queries = []
        if re.search(r"honou?rs?|laude|dean'?s list", request, re.I):
            queries.append("Latin honors cum laude Dean's List GPA")
        if re.search(r"graduat|commencement|finish (?:my )?degree|roadmap|road map", request, re.I):
            queries.append("graduation application deadline apply to graduate degree requirements")
        if re.search(r"\b(?:fail\w*|retake|repeat\w*|redo|low grade|grade below|d grade|f grade)\b",
                     request, re.I):
            queries.append("repeating a course minimum grades for major requirements")
        hits, seen = [], set()
        for query in queries:
            for hit in knowledge.search(query, limit=3):
                if hit.chunk.citation not in seen:
                    seen.add(hit.chunk.citation)
                    hits.append(hit)
        parts = []
        if rc.user.role is Role.STUDENT:
            # The student's own GPA and credits, for honors, standing and
            # graduation questions the audit alone cannot answer.
            try:
                profile = self.use(rc, "get_student_profile", student_id=rc.user.user_id)
                parts.append("Student record (from the university database, not supplied by the user):\n"
                             + profile["summary_markdown"])
            except Exception:  # noqa: BLE001 - grounding is best effort
                pass
        # Personal graduation advice requires more than a major-only audit.
        # Fetch the audit and the credit/GPA/verification checks even when the
        # model would otherwise answer from just the profile or a generic policy.
        personal_graduation = re.search(
            r"graduat|finish (?:my )?degree|road\s?map|\bfail\w*\b|গ্র্যাজু", request, re.I)
        ids = re.findall(r"\bs\d{4,6}\b", request, re.I)
        student_id = rc.user.user_id if rc.user.role is Role.STUDENT else (
            ids[0].upper() if len(set(i.upper() for i in ids)) == 1 else None)
        if personal_graduation and student_id:
            audit_result = None
            lookups = ["run_degree_audit", "get_graduation_status"]
            if re.search(r"road\s?map|\bplan\b", request, re.I):
                lookups.append("get_advising_plan")
            for tool_name in lookups:
                try:
                    result = self.use(rc, tool_name, student_id=student_id)
                    if tool_name == "run_degree_audit":
                        audit_result = result
                    parts.append(f"Verified {tool_name} result (actual records, not a hypothetical):\n" +
                                 json.dumps(result, ensure_ascii=False))
                except RegistrarError as error:
                    parts.append(f"{tool_name}: {error}")
            if audit_result and re.search(r"\bfail\w*\b", request, re.I):
                matches = {course["code"] for group in audit_result["groups"]
                           for course in group["courses"]
                           if re.search(r"\b" + re.escape(course["title"]) + r"\b", request, re.I)
                           or re.search(r"\b" + re.escape(course["code"]).replace(r"\ ", r"\s*") +
                                        r"\b", request, re.I)}
                if len(matches) == 1:
                    try:
                        impact = self.use(rc, "get_course_failure_impact", student_id=student_id,
                                          course_code=matches.pop())
                        parts.append("Verified hypothetical failure scenario (no records changed):\n" +
                                     json.dumps(impact, ensure_ascii=False))
                    except RegistrarError as error:
                        parts.append(f"Failure scenario unavailable: {error}")
        if hits:
            parts.append("Relevant policy (cite it when you use it):\n\n" + "\n\n".join(
                f"[{h.chunk.citation}]\n{h.chunk.text}" for h in hits))
        return "\n\n".join(parts)

    def direct_result(self, request, rc):
        """Group reports for faculty and staff need no model: run the one the
        question names and return its formatted summary. Access checks apply."""
        if rc.user.role is Role.STUDENT:
            return None
        text = request.casefold()
        # Specific questions and filters need the model's exact tool arguments;
        # the broad deterministic report must not silently drop them.
        asked = rc.original_message or request
        if (is_bangla(asked) or wants_direct_answer(asked, request)
                or re.search(r"\b(?:[sfa]\d{4,6}|(?:fa|sp|su)\d{4}|bs-(?:cs|math|phys))\b",
                             request, re.I)
                or re.search(r"\b(?:computer science|mathematics|math|physics|cs|phys|spring|fall|summer|next term)\b",
                             request, re.I)):
            return None
        if re.search(r"risk|probation|dismissal", text):
            report = self.use(rc, "get_academic_risk_report")
        elif re.search(r"graduat", text) and not re.search(r"\b[SA]\d{4}\b", request):
            report = self.use(rc, "get_graduation_report")
        else:
            return None
        return report.get("summary_markdown") if isinstance(report, dict) else None
