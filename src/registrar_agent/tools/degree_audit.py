"""Degree audit system connector: requirement checking and what-if analysis."""

from typing import Any

from registrar_agent.shared.errors import NotFound
from registrar_agent.tools.base import ToolEnv, tool
from registrar_agent.tools.student_system import (
    STUDENT_ID_DOC,
    Snapshot,
    _overlaps,
    validate_enrollment,
    get_student,
    latest_attempts,
    meets_grade,
)

PROGRAM_DOC = "Program code: BS-CS, BS-MATH, or BS-PHYS"


def _course_status(
    code: str, history: list[dict[str, Any]], completed: dict[str, dict[str, Any]]
) -> tuple[str, str | None]:
    if code in completed and meets_grade(completed[code]["grade"]):
        return "completed", completed[code]["grade"]
    for row in reversed(history):
        if row["course_code"] != code or row["status"] not in ("enrolled", "waitlisted"):
            continue
        if row["status"] == "waitlisted":
            return "waitlisted", None
        if row["term_status"] == "in_progress":
            return "in progress", None
        return ("registered" if row["status"] == "enrolled" else "waitlisted"), None
    if code in completed:
        return "below minimum", completed[code]["grade"]
    return "missing", None


def audit(env: ToolEnv, student_id: str, program_code: str | None = None) -> dict[str, Any]:
    student = get_student(env.store, student_id)
    program_code = (program_code or student["program"]).upper()
    program = env.store.get("programs", program_code)
    if program is None:
        raise NotFound(f"No program {program_code}")
    snapshot = Snapshot.load(env.store)
    history = snapshot.history(student_id)
    completed = latest_attempts(history)

    groups = []
    totals = {"required": 0, "completed": 0, "in_progress": 0, "planned": 0}
    for requirement in program["requirements"]:
        courses = []
        counts = {"completed": 0, "in progress": 0, "registered": 0}
        for code in requirement["courses"]:
            status, grade = _course_status(code, history, completed)
            if status in counts:
                counts[status] += 1
            courses.append({"code": code, "title": snapshot.courses[code]["title"],
                            "status": status, "grade": grade})
        required = requirement["min_count"]
        done = min(required, counts["completed"])
        in_progress = min(required - done, counts["in progress"])
        planned = min(required - done - in_progress, counts["registered"])
        groups.append({
            "label": requirement["label"],
            "required": required,
            "completed": done,
            "in_progress": in_progress,
            "planned": planned,
            "satisfied": done >= required,
            "courses": courses,
        })
        for key, value in (("required", required), ("completed", done),
                           ("in_progress", in_progress), ("planned", planned)):
            totals[key] += value

    totals["remaining"] = (
        totals["required"] - totals["completed"] - totals["in_progress"] - totals["planned"]
    )
    lines = [f"**{program['name']}**" + (" (what-if comparison)" if program_code != student["program"] else ""),
             f"{round(100 * totals['completed'] / totals['required'])}% complete: "
             f"{totals['completed']} of {totals['required']} required courses completed; "
             f"{totals['in_progress']} in progress, {totals['planned']} registered, "
             f"{totals['remaining']} still to schedule.",
             "", "| Requirement | Courses needed | Completed | In progress | Registered |",
             "| --- | ---: | ---: | ---: | ---: |"]
    details = []
    for group in groups:
        lines.append(f"| {group['label']} | {group['required']} | {group['completed']} | {group['in_progress']} | {group['planned']} |")
        if not group["satisfied"]:
            options = [f"{course['code']} ({course['status']})" for course in group["courses"]
                       if course["status"] != "completed"]
            if options:
                details.append("")
                details.append(f"{group['label']}: {', '.join(options)}. Complete {group['required'] - group['completed']} more course(s) from this group, including any in progress or registered.")
    lines += details
    lines += ["", "Counts above are courses, not credits. This audit covers the simulated program requirements."]
    return {
        "summary_markdown": "\n".join(lines),
        "student_id": student_id,
        "unit": "courses (not credits)",
        "program_code": program_code,
        "program": program["name"],
        "is_what_if": program_code != student["program"],
        "home_program": student["program"],
        "groups": groups,
        "totals": totals,
        "percent_complete": round(100 * totals["completed"] / totals["required"]),
    }


@tool("run_degree_audit",
      "Compare the student's record with program requirements (C- or better counts). "
      "Pass program_code for a what-if audit against a different major.",
      scope="student.read", args={"student_id": STUDENT_ID_DOC, "program_code": PROGRAM_DOC})
def run_degree_audit(
    env: ToolEnv, student_id: str, program_code: str | None = None
) -> dict[str, Any]:
    return audit(env, student_id, program_code)


@tool("recommend_courses",
      "Unmet requirement courses the student is eligible for (prerequisites met) and that "
      "have sections in the given term. Each has a status (available, full, not eligible) "
      "and a note on seats or time clashes; only 'available' courses can be registered now.",
      scope="student.read",
      args={"student_id": STUDENT_ID_DOC, "term": "Term code, usually SP2027"})
def recommend_courses(env: ToolEnv, student_id: str, term: str) -> list[dict[str, Any]]:
    report = audit(env, student_id)
    snapshot = Snapshot.load(env.store)
    history = snapshot.history(student_id)
    completed = latest_attempts(history)
    in_progress = {r["course_code"] for r in history
                   if r["term_status"] == "in_progress" and r["status"] == "enrolled"}
    offered: dict[str, int] = {}
    for section in snapshot.sections.values():
        if section["term"] == term:
            offered[section["course_code"]] = offered.get(section["course_code"], 0) + 1

    def prereqs_met(code: str) -> bool:
        return all(
            (p["course"] in completed and meets_grade(completed[p["course"]]["grade"],
                                                      p["min_grade"]))
            or p["course"] in in_progress
            for p in snapshot.courses[code]["prerequisites"]
        )

    picks = []
    for group in report["groups"]:
        if group["required"] - group["completed"] - group["in_progress"] - group["planned"] <= 0:
            continue
        for course in group["courses"]:
            code = course["code"]
            if course["status"] in ("missing", "below minimum") and code in offered \
                    and prereqs_met(code):
                picks.append({"code": code, "title": course["title"],
                              "credits": snapshot.courses[code]["credits"],
                              "requirement": group["label"], "sections": offered[code]})
    picks.sort(key=lambda p: int(p["code"].split()[1]))
    return _check_availability(env, snapshot, student_id, term, picks)


def _check_availability(env: ToolEnv, snapshot: Snapshot, student_id: str, term: str,
                        picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mark each recommendation with what registration would say: open, full or
    conflicting, using the same checks as enrollment. Also flag recommended
    courses whose open sections all meet at the same time as another's."""
    open_sections: dict[str, list[dict[str, Any]]] = {}
    for pick in picks:
        sections = [snapshot.section_view(sec) for sec in snapshot.sections.values()
                    if sec["term"] == term and sec["course_code"] == pick["code"]]
        reasons, usable, waitlist = [], [], False
        for section in sections:
            result = validate_enrollment(env, student_id, section["section_id"])
            if result["eligible"] and result["seats_available"]:
                usable.append(section)
            elif result["eligible"]:
                waitlist = True
            else:
                reasons += [c["detail"] for c in result["checks"]
                            if not c["ok"] and c["check"] != "Seats"]
        open_sections[pick["code"]] = usable
        if usable:
            pick["status"] = "available"
            pick["open_sections"] = [s["section_id"] for s in usable]
            pick["note"] = ""
        elif waitlist:
            pick["status"] = "full"
            pick["open_sections"] = []
            pick["note"] = "All sections are full; you can request a waitlist spot."
        else:
            pick["status"] = "not eligible"
            pick["open_sections"] = []
            pick["note"] = "; ".join(dict.fromkeys(reasons)) or "No section can be taken."
    available = [p for p in picks if p["status"] == "available"]
    for i, a in enumerate(available):
        for b in available[i + 1:]:
            if all(_overlaps(x, y) for x in open_sections[a["code"]] for y in open_sections[b["code"]]):
                for one, other in ((a, b), (b, a)):
                    clash = f"Meets at the same time as {other['code']}; you can take only one of them."
                    one["note"] = (one["note"] + " " + clash).strip()
    # Courses you can actually take come first.
    order = {"available": 0, "full": 1, "not eligible": 2}
    picks.sort(key=lambda p: (order[p["status"]], int(p["code"].split()[1])))
    return picks


@tool("list_programs", "Degree programs offered and their requirement groups.")
def list_programs(env: ToolEnv) -> list[dict[str, Any]]:
    return [{k: p[k] for k in ("code", "name", "requirements")}
            for p in env.store.all("programs")]
