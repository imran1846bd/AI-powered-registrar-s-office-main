"""Student information system connector over the simulated JSON records.

Everything with a right answer — GPA, class standing, prerequisite and
enrollment validation — is computed here in code, never by a language model.
"""

from dataclasses import dataclass
from typing import Any

from registrar_agent.database.store import JsonStore, now
from registrar_agent.shared.errors import NotFound, ValidationFailed
from registrar_agent.tools.base import ToolEnv, tool

GRADE_POINTS = {
    "A": 4.0, "A-": 3.7, "B+": 3.3, "B": 3.0, "B-": 2.7, "C+": 2.3,
    "C": 2.0, "C-": 1.7, "D+": 1.3, "D": 1.0, "F": 0.0,
}
MIN_PASSING_FOR_PREREQ = "C-"
STUDENT_ID_DOC = "Student ID such as S1001"
SECTION_ID_DOC = "Section ID such as SP2027-CS102-01 (from list_sections)"


def meets_grade(grade: str | None, minimum: str = MIN_PASSING_FOR_PREREQ) -> bool:
    return grade in GRADE_POINTS and GRADE_POINTS[grade] >= GRADE_POINTS[minimum]


def class_standing(credits: int) -> str:
    if credits < 30:
        return "Freshman"
    if credits < 60:
        return "Sophomore"
    if credits < 90:
        return "Junior"
    return "Senior"


@dataclass
class Snapshot:
    """The reference records most queries need, loaded once per tool call."""

    terms: dict[str, dict[str, Any]]
    courses: dict[str, dict[str, Any]]
    sections: dict[str, dict[str, Any]]
    faculty: dict[str, dict[str, Any]]
    enrollments: list[dict[str, Any]]

    @classmethod
    def load(cls, store: JsonStore) -> "Snapshot":
        return cls(
            terms={t["code"]: t for t in store.all("terms")},
            courses={c["code"]: c for c in store.all("courses")},
            sections={s["id"]: s for s in store.all("sections")},
            faculty={f["id"]: f for f in store.all("faculty")},
            enrollments=store.all("enrollments"),
        )

    def section_view(self, section: dict[str, Any]) -> dict[str, Any]:
        course = self.courses[section["course_code"]]
        term = self.terms[section["term"]]
        roster = [e for e in self.enrollments if e["section_id"] == section["id"]]
        return {
            "section_id": section["id"],
            "course_code": section["course_code"],
            "section_no": section["section_no"],
            "term": section["term"],
            "term_name": term["name"],
            "term_status": term["status"],
            "title": course["title"],
            "credits": course["credits"],
            "days": section["days"],
            "start_time": section["start_time"],
            "end_time": section["end_time"],
            "room": section["room"],
            "capacity": section["capacity"],
            "instructor_id": section["instructor_id"],
            "instructor": self.faculty[section["instructor_id"]]["name"],
            "enrolled": sum(e["status"] in ("enrolled", "completed") for e in roster),
            "waitlisted": sum(e["status"] == "waitlisted" for e in roster),
        }

    def history(self, student_id: str) -> list[dict[str, Any]]:
        """Every non-dropped enrollment for a student, oldest term first."""
        rows = []
        for e in self.enrollments:
            if e["student_id"] != student_id or e["status"] == "dropped":
                continue
            view = self.section_view(self.sections[e["section_id"]])
            rows.append(view | {"status": e["status"], "grade": e["grade"],
                                "updated_at": e["updated_at"],
                                "sort_order": self.terms[view["term"]]["sort_order"]})
        rows.sort(key=lambda r: (r["sort_order"], r["course_code"]))
        return rows


def latest_attempts(history: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The most recent completed attempt of each course (repeat policy)."""
    latest: dict[str, dict[str, Any]] = {}
    for row in history:
        if row["status"] == "completed":
            latest[row["course_code"]] = row
    return latest


def compute_gpa(history: list[dict[str, Any]]) -> tuple[float | None, int]:
    """Return (GPA, earned credits) from completed courses."""
    points = attempted = earned = 0.0
    for row in latest_attempts(history).values():
        if row["grade"] in GRADE_POINTS:
            points += GRADE_POINTS[row["grade"]] * row["credits"]
            attempted += row["credits"]
            if row["grade"] != "F":
                earned += row["credits"]
    gpa = round(points / attempted, 2) if attempted else None
    return gpa, int(earned)


def get_student(store: JsonStore, student_id: str) -> dict[str, Any]:
    student = store.get("students", student_id)
    if student is None:
        import difflib

        ids = [s["id"] for s in store.all("students")]
        close = difflib.get_close_matches(str(student_id).upper(), ids, n=1, cutoff=0.6)
        hint = f" Did you mean {close[0]}?" if close else (
            f" Student IDs look like S1001 (S followed by four digits)." if ids else "")
        raise NotFound(f"No student with ID {student_id}.{hint}")
    return student


def summary(store: JsonStore, snapshot: Snapshot, student_id: str) -> dict[str, Any]:
    student = get_student(store, student_id)
    program = store.get("programs", student["program"])
    advisor = snapshot.faculty.get(student["advisor_id"], {})
    gpa, major_credits = compute_gpa(snapshot.history(student_id))
    total_credits = major_credits + student["gen_ed_credits"]
    return {
        "student_id": student["id"],
        "name": f"{student['first_name']} {student['last_name']}",
        "email": student["email"],
        "program_code": student["program"],
        "program": program["name"],
        "department": (store.get("departments", program.get("dept", "")) or {}).get("name"),
        "department_building": (store.get("departments", program.get("dept", "")) or {}).get("building"),
        "catalog_year": student["catalog_year"],
        "advisor": advisor.get("name"),
        "advisor_email": advisor.get("email"),
        "gpa": gpa,
        "credits_earned": total_credits,
        "standing": class_standing(total_credits),
        "academic_status": "Good standing" if gpa is None or gpa >= 2.0 else "Academic probation",
        "directory_opt_out": student["directory_opt_out"],
        "holds": student["holds"],
    }


# --- Relationship facts used by the access policy (not agent tools) -------------


class StudentSystemFacts:
    """Read-only relationship lookups the compliance access policy needs."""

    def __init__(self, store: JsonStore) -> None:
        self.store = store

    def advisor_of(self, student_id: str) -> str | None:
        student = self.store.get("students", student_id)
        return student["advisor_id"] if student else None

    def instructor_of(self, section_id: str) -> str | None:
        section = self.store.get("sections", section_id)
        return section["instructor_id"] if section else None


# --- Read tools -----------------------------------------------------------------


@tool("get_student_profile", "Profile, program, advisor, GPA, class standing, and holds.",
      scope="student.read", args={"student_id": STUDENT_ID_DOC})
def get_student_profile(env: ToolEnv, student_id: str) -> dict[str, Any]:
    result = summary(env.store, Snapshot.load(env.store), student_id)
    gpa = f"{result['gpa']:.2f}" if result["gpa"] is not None else "not yet available"
    holds = "; ".join(f"{hold['kind']}: {hold['description']}" for hold in result["holds"]) or "None"
    result["summary_markdown"] = (f"**{result['name']} ({student_id})**\n\n"
        f"Cumulative GPA: **{gpa}**. Credits earned: **{result['credits_earned']}**. "
        f"Class standing: {result['standing']}. Academic status: {result['academic_status']}.\n\n"
        f"Program: {result['program']} (catalog {result['catalog_year']}). "
        f"Department: {result['department'] or 'not recorded'}"
        f"{' (' + result['department_building'] + ')' if result['department_building'] else ''}. "
        f"Advisor: {result['advisor']}.\n\n"
        f"Holds: {holds}.")
    return result


@tool("get_course_history",
      "All courses the student has taken or is taking, with term, credits, and grade.",
      scope="student.read", args={"student_id": STUDENT_ID_DOC})
def get_course_history(env: ToolEnv, student_id: str) -> dict[str, Any]:
    get_student(env.store, student_id)
    history = Snapshot.load(env.store).history(student_id)
    gpa, earned = compute_gpa(history)
    lines = ["**Course history / unofficial transcript (all terms)**", "",
             "| Term | Course | Credits | Grade / status |", "| --- | --- | ---: | --- |"]
    for row in history:
        lines.append(f"| {row['term_name']} | {row['course_code']} — {row['title']} | {row['credits']} | {row['grade'] or row['status']} |")
    lines += ["", f"Cumulative GPA: {gpa if gpa is not None else 'not yet available'}. "
              f"Program credits earned: {earned}."]
    return {
        "summary_markdown": "\n".join(lines),
        "cumulative_gpa": gpa,
        "major_credits_earned": earned,
        "courses": [{key: row[key] for key in ("term_name", "course_code", "title", "credits",
                                               "status", "grade")} for row in history],
    }


@tool("get_holds", "Holds on the student's record and what they block.",
      scope="student.read", args={"student_id": STUDENT_ID_DOC})
def get_holds(env: ToolEnv, student_id: str) -> list[dict[str, Any]]:
    return get_student(env.store, student_id)["holds"]


@tool("get_student_schedule", "The student's enrolled and waitlisted sections for a term.",
      scope="student.read",
      args={"student_id": STUDENT_ID_DOC, "term": "Term code such as FA2026 or SP2027"})
def get_student_schedule(env: ToolEnv, student_id: str, term: str) -> list[dict[str, Any]]:
    get_student(env.store, student_id)
    snapshot = Snapshot.load(env.store)
    rows = [r for r in snapshot.history(student_id)
            if r["term"] == term and r["status"] in ("enrolled", "waitlisted")]
    for row in rows:
        if row["status"] == "waitlisted":
            queue = sorted((e for e in snapshot.enrollments
                            if e["section_id"] == row["section_id"]
                            and e["status"] == "waitlisted"),
                           key=lambda e: e["updated_at"])
            row["waitlist_position"] = 1 + [e["student_id"] for e in queue].index(student_id)
    rows.sort(key=lambda r: (r["days"], r["start_time"]))
    return rows


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"check": name, "ok": ok, "detail": detail}


def _overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    # Meeting patterns are either MWF or TTh, which never share a day.
    return (
        a["days"] == b["days"]
        and a["start_time"] < b["end_time"]
        and b["start_time"] < a["end_time"]
    )


def _validate(env: ToolEnv, student_id: str, section_id: str) -> dict[str, Any]:
    student = get_student(env.store, student_id)
    snapshot = Snapshot.load(env.store)
    if section_id not in snapshot.sections:
        raise NotFound(f"No section with ID {section_id}")
    section = snapshot.section_view(snapshot.sections[section_id])
    history = snapshot.history(student_id)
    checks = []

    is_open = section["term_status"] == "registration_open"
    checks.append(_check(
        "Registration window", is_open,
        f"Registration is open for {section['term_name']}." if is_open
        else f"Registration is not open for {section['term_name']}.",
    ))

    blocking = [h for h in student["holds"] if h["blocks_registration"]]
    checks.append(_check(
        "Holds", not blocking,
        "No registration holds." if not blocking
        else "; ".join(f"{h['kind']} hold: {h['description']}" for h in blocking),
    ))

    same_term = [r for r in history if r["term"] == section["term"]
                 and r["status"] in ("enrolled", "waitlisted")]
    already = next((r for r in same_term if r["course_code"] == section["course_code"]), None)
    completed = latest_attempts(history)
    passed = completed.get(section["course_code"])
    if already:
        checks.append(_check("Duplicate", False,
                             f"Already {already['status']} in {section['course_code']} "
                             f"for {section['term_name']}."))
    elif passed and meets_grade(passed["grade"]):
        checks.append(_check("Duplicate", False,
                             f"Already completed {section['course_code']} with a "
                             f"{passed['grade']} in {passed['term_name']}."))
    else:
        checks.append(_check("Duplicate", True, "Not already taken or registered."))

    prereqs = snapshot.courses[section["course_code"]]["prerequisites"]
    in_progress = {r["course_code"] for r in history
                   if r["term_status"] == "in_progress" and r["status"] == "enrolled"}
    missing = []
    for prereq in prereqs:
        code, minimum = prereq["course"], prereq["min_grade"]
        if (code in completed and meets_grade(completed[code]["grade"], minimum)) \
                or code in in_progress:
            continue
        if code in completed:
            missing.append(f"{code} (earned {completed[code]['grade']}, needs {minimum} or better)")
        else:
            missing.append(code)
    if not prereqs:
        detail = "No prerequisites."
    elif missing:
        detail = "Missing: " + ", ".join(missing)
    else:
        detail = "Met: " + ", ".join(p["course"] for p in prereqs) + (
            " (in-progress courses count provisionally)"
            if any(p["course"] in in_progress for p in prereqs) else ""
        )
    checks.append(_check("Prerequisites", not missing, detail))

    conflicts = [
        f"{r['course_code']}-{r['section_no']} ({r['days']} {r['start_time']}-{r['end_time']})"
        for r in same_term
        if r["status"] == "enrolled" and r["section_id"] != section_id and _overlaps(r, section)
    ]
    checks.append(_check(
        "Time conflicts", not conflicts,
        "No conflicts." if not conflicts else "Overlaps with " + ", ".join(conflicts),
    ))

    term_credits = sum(r["credits"] for r in same_term if r["status"] == "enrolled")
    new_total = term_credits + section["credits"]
    limit = env.settings.max_credits
    checks.append(_check(
        "Credit limit", new_total <= limit,
        f"{new_total} of {limit} credits." if new_total <= limit
        else f"Would be {new_total} credits; the limit is {limit} without an overload petition.",
    ))

    seats_left = section["capacity"] - section["enrolled"]
    checks.append(_check(
        "Seats", seats_left > 0,
        f"{seats_left} of {section['capacity']} seats open." if seats_left > 0
        else f"Section is full ({section['capacity']} seats); a waitlist spot is available.",
    ))

    return {
        "section_id": section_id,
        "course_code": section["course_code"],
        "section_no": section["section_no"],
        "title": section["title"],
        "term_name": section["term_name"],
        "schedule": f"{section['days']} {section['start_time']}-{section['end_time']}",
        "checks": checks,
        "eligible": all(c["ok"] for c in checks if c["check"] != "Seats"),
        "seats_available": seats_left > 0,
    }


@tool("validate_enrollment",
      "Check holds, prerequisites, time conflicts, credit limit, and seats for one section "
      "WITHOUT enrolling.",
      scope="student.read", args={"student_id": STUDENT_ID_DOC, "section_id": SECTION_ID_DOC})
def validate_enrollment(env: ToolEnv, student_id: str, section_id: str) -> dict[str, Any]:
    return _validate(env, student_id, section_id)


# --- Write tools ----------------------------------------------------------------


def _confirm(store: JsonStore, student_id: str, subject: str, body: str) -> None:
    """Registration confirmations are system actions, so the SIS sends them itself."""
    store.append("notifications", {"created_at": now(),
                                   "to_address": get_student(store, student_id)["email"],
                                   "subject": subject, "body": body})


def _write_enrollment(store: JsonStore, student_id: str, section_id: str, status: str) -> None:
    key = f"{student_id}_{section_id}"
    store.put("enrollments", key, {"id": key, "student_id": student_id, "section_id": section_id,
                                   "status": status, "grade": None, "updated_at": now()})


def _student_label(store: JsonStore, student_id: str) -> str:
    student = store.get("students", student_id) or {}
    name = f"{student.get('first_name', '')} {student.get('last_name', '')}".strip()
    return f"{name} ({student_id})" if name else student_id


@tool("enroll_student",
      "Enroll the student in a section of the registration term (waitlists them if it is "
      "full) and email a confirmation. Only use when the user clearly asked to register.",
      scope="student.register", writes=True,
      args={"student_id": STUDENT_ID_DOC, "section_id": SECTION_ID_DOC})
def enroll_student(env: ToolEnv, student_id: str, section_id: str) -> dict[str, Any]:
    with env.store.lock("enrollments"):
        validation = _validate(env, student_id, section_id)
        if not validation["eligible"]:
            failed = [c["detail"] for c in validation["checks"]
                      if not c["ok"] and c["check"] != "Seats"]
            raise ValidationFailed("Registration refused: " + " ".join(failed))
        status = "enrolled" if validation["seats_available"] else "waitlisted"
        _write_enrollment(env.store, student_id, section_id, status)
    _confirm(env.store, student_id, f"Registration update: {section_id}",
             f"You are {status} in {validation['course_code']}-{validation['section_no']} "
             f"for {validation['term_name']}.")
    # The chat receipt names the student: an advisor or registrar may be the one asking.
    return {**validation, "status": status,
            "message": f"{_student_label(env.store, student_id)} is {status} in "
                       f"{validation['course_code']}-{validation['section_no']} for "
                       f"{validation['term_name']}. A confirmation was queued."}


@tool("drop_student",
      "Drop the student from a section in the registration term and promote the first "
      "waitlisted student. Only use when the user clearly asked to drop.",
      scope="student.register", writes=True,
      args={"student_id": STUDENT_ID_DOC, "section_id": SECTION_ID_DOC})
def drop_student(env: ToolEnv, student_id: str, section_id: str) -> dict[str, Any]:
    store = env.store
    with store.lock("enrollments"):
        record = store.get("enrollments", f"{student_id}_{section_id}")
        if record is None or record["status"] not in ("enrolled", "waitlisted"):
            raise NotFound("The student is not registered in that section.")
        section = store.get("sections", section_id)
        term = store.get("terms", section["term"])
        if term["status"] != "registration_open":
            raise ValidationFailed(
                f"The add/drop period for {term['name']} has ended; "
                "a course withdrawal (W) form is required instead."
            )
        store.put("enrollments", record["id"], record | {"status": "dropped",
                                                          "updated_at": now()})
        promoted = None
        if record["status"] == "enrolled":
            waiting = sorted((e for e in store.all("enrollments")
                              if e["section_id"] == section_id and e["status"] == "waitlisted"),
                             key=lambda e: e["updated_at"])
            if waiting:
                first = waiting[0]
                store.put("enrollments", first["id"], first | {"status": "enrolled",
                                                                "updated_at": now()})
                promoted = first["student_id"]
                _confirm(store, promoted, "Enrolled from waitlist",
                         f"A seat opened and you are now enrolled in {section_id}.")
    _confirm(store, student_id, f"Registration update: {section_id}",
             f"You have been removed from {section_id}.")
    return {"dropped_status": record["status"], "promoted_student_id": promoted,
            "message": f"{_student_label(store, student_id)} was dropped from {section_id}. "
                       "A confirmation was queued."
                       + (f" {_student_label(store, promoted)} was enrolled from the waitlist."
                          if promoted else "")}


# --- Faculty and administrator views ------------------------------------------------


@tool("get_section_roster", "Students enrolled or waitlisted in one section.",
      scope="section.roster", args={"section_id": SECTION_ID_DOC})
def get_section_roster(env: ToolEnv, section_id: str) -> list[dict[str, Any]]:
    rows = []
    for e in env.store.all("enrollments"):
        if e["section_id"] == section_id and e["status"] != "dropped":
            student = get_student(env.store, e["student_id"])
            rows.append({"student_id": student["id"],
                         "name": f"{student['first_name']} {student['last_name']}",
                         "program": student["program"], "status": e["status"]})
    return sorted(rows, key=lambda r: (r["status"], r["name"]))


def _student_list(store: JsonStore, students: list[dict[str, Any]]) -> list[dict[str, Any]]:
    snapshot = Snapshot.load(store)
    rows = []
    for student in students:
        s = summary(store, snapshot, student["id"])
        rows.append({key: s[key] for key in ("student_id", "name", "program", "standing", "gpa",
                                             "credits_earned", "academic_status")}
                    | {"holds": ", ".join(h["kind"] for h in s["holds"]) or "None"})
    return rows


@tool("list_advisees", "Students a faculty member advises, with GPA, standing, and holds.",
      scope="faculty.self", args={"faculty_id": "Faculty ID such as F2001"})
def list_advisees(env: ToolEnv, faculty_id: str) -> list[dict[str, Any]]:
    return _student_list(env.store, [s for s in env.store.all("students")
                                     if s["advisor_id"] == faculty_id])


@tool("list_students", "Every student with program, standing, GPA, and holds.",
      scope="admin.read")
def list_students(env: ToolEnv) -> list[dict[str, Any]]:
    return _student_list(env.store, env.store.all("students"))
