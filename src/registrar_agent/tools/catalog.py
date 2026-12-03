"""Course catalog and class schedule connector (public information)."""

from typing import Any

from registrar_agent.shared.errors import NotFound
from registrar_agent.tools.base import ToolEnv, tool
from registrar_agent.tools.student_system import Snapshot

COURSE_DOC = "Course code with a space, such as CS 301, MATH 151, or PHYS 172"
TERM_DOC = "Term code such as FA2026 (current) or SP2027 (registration open)"
DEPT_DOC = "Department code: CS, MATH, or PHYS"


def normalize_course(code: str) -> str:
    """Accept 'cs301', 'CS-301', or 'CS 301' and return 'CS 301'."""
    compact = code.upper().replace("-", "").replace(" ", "")
    letters = compact.rstrip("0123456789")
    return f"{letters} {compact[len(letters):]}"


@tool("list_terms", "Academic terms with their dates and status (completed, in progress, "
      "or registration open).")
def list_terms(env: ToolEnv) -> list[dict[str, Any]]:
    terms = sorted(env.store.all("terms"), key=lambda t: t["sort_order"])
    return [{k: t[k] for k in ("code", "name", "start_date", "end_date", "status")}
            for t in terms]


@tool("search_courses", "Find courses by department and/or a keyword in the title or description.",
      args={"query": "Keyword such as 'learning' or 'quantum'", "dept": DEPT_DOC})
def search_courses(
    env: ToolEnv, query: str | None = None, dept: str | None = None
) -> list[dict[str, Any]]:
    results = []
    for course in sorted(env.store.all("courses"), key=lambda c: (c["dept"], c["number"])):
        if dept and course["dept"] != dept.upper():
            continue
        text = f"{course['title']} {course['description']}".lower()
        if query and query.lower() not in text:
            continue
        results.append({k: course[k] for k in ("code", "title", "credits")})
    return results


@tool("get_course", "Course description, credits, and prerequisites (minimum grade C-).",
      args={"course_code": COURSE_DOC})
def get_course(env: ToolEnv, course_code: str) -> dict[str, Any]:
    course = env.store.get("courses", normalize_course(course_code))
    if course is None:
        raise NotFound(f"No course {course_code} in the catalog")
    course.pop("schema_version", None)
    return course


@tool("list_sections",
      "Sections offered in a term with section_id, meeting time, room, instructor, and seats. "
      "Filter by course, department, or instructor.",
      args={"term": TERM_DOC, "course_code": COURSE_DOC, "dept": DEPT_DOC,
            "instructor_id": "Faculty ID such as F2001"})
def list_sections(
    env: ToolEnv,
    term: str,
    course_code: str | None = None,
    dept: str | None = None,
    instructor_id: str | None = None,
) -> list[dict[str, Any]]:
    snapshot = Snapshot.load(env.store)
    course_code = normalize_course(course_code) if course_code else None
    views = []
    for section in snapshot.sections.values():
        if section["term"] != term:
            continue
        if course_code and section["course_code"] != course_code:
            continue
        if dept and not section["course_code"].startswith(dept.upper() + " "):
            continue
        if instructor_id and section["instructor_id"] != instructor_id:
            continue
        view = snapshot.section_view(section)
        view.pop("term_status")
        views.append(view)
    return sorted(views, key=lambda v: (v["course_code"].split()[0],
                                        int(v["course_code"].split()[1]), v["section_no"]))


# Department offices (same as the Campus Services Directory): they hold faculty
# phone extensions, office locations and office hours.
DEPARTMENT_OFFICES = {
    "CS": "Computer Science office, Turing Hall Room 100, 555-0300, cs@uniregai.edu",
    "MATH": "Mathematics office, Noether Hall Room 100, 555-0310, math@uniregai.edu",
    "PHYS": "Physics office, Faraday Hall Room 100, 555-0320, physics@uniregai.edu",
}

# Everyday words mapped to the terms used in research areas and course text.
_TOPIC_SYNONYMS = {
    "cyber": ["security", "cryptograph"], "cybersecurity": ["security", "cryptograph"],
    "security": ["security", "cryptograph"], "hacking": ["security"],
    "ai": ["artificial intelligence", "machine learning"], "ml": ["machine learning"],
    "data science": ["machine learning", "statistic", "database"],
    "networking": ["network"], "quantum": ["quantum"], "stats": ["statistic"],
}


def _topic_terms(topic: str) -> list[str]:
    text = " ".join(topic.casefold().replace("-", " ").split())
    terms = []
    for word, related in _TOPIC_SYNONYMS.items():
        if word in text.replace(" ", "") or word in text.split():
            terms += related
    # Also match the user's own words (ignoring short filler words).
    terms += [w.rstrip("s") for w in text.split() if len(w) > 3]
    return list(dict.fromkeys(terms)) or [text]


@tool("list_faculty",
      "Faculty members with email, department office contact, research areas and courses "
      "taught. Use it for faculty contact questions too. Use topic to "
      "find who works on a subject (e.g. cybersecurity, machine learning, quantum).",
      args={"dept": DEPT_DOC,
            "topic": "Optional subject to search research areas and taught courses, e.g. cybersecurity"})
def list_faculty(env: ToolEnv, dept: str | None = None, topic: str | None = None) -> list[dict[str, Any]]:
    from registrar_agent.database.seed import FACULTY_RESEARCH  # older data has no research field

    courses = {c["code"]: c for c in env.store.all("courses")}
    taught: dict[str, set[str]] = {}
    for section in env.store.all("sections"):
        taught.setdefault(section.get("instructor_id"), set()).add(section["course_code"])
    terms = _topic_terms(topic) if topic else []
    rows = []
    for f in sorted(env.store.all("faculty"), key=lambda f: f["name"]):
        if dept and f["dept"] != dept.upper():
            continue
        areas = f.get("research_areas") or FACULTY_RESEARCH.get(f["id"], [])
        their_courses = sorted(taught.get(f["id"], set()),
                               key=lambda c: (c.split()[0], int(c.split()[1])))
        row = {k: f[k] for k in ("id", "name", "title", "dept", "email")}
        row["department_office"] = DEPARTMENT_OFFICES.get(f["dept"], "")
        office = DEPARTMENT_OFFICES.get(f["dept"], "the Registrar's Office, 555-0100")
        row["phone"] = f"No personal number listed. Call the department: {office}"
        row["office_hours"] = f"Listed on each course syllabus, or ask the department: {office}"
        row["research_areas"] = areas
        row["courses_taught"] = [f"{c} {courses[c]['title']}" if c in courses else c
                                 for c in their_courses]
        if terms:
            research_hits = [a for a in areas if any(t in a.casefold() for t in terms)]
            course_hits = [f"{c} {courses[c]['title']}" for c in their_courses if c in courses and any(
                t in (courses[c]["title"] + " " + courses[c].get("description", "")).casefold()
                for t in terms)]
            if not (research_hits or course_hits):
                continue
            row["matches"] = {"research_areas": research_hits, "related_courses": course_hits}
        rows.append(row)
    # When someone's research matches, course-only matches (often a stray word
    # in a description) are noise; keep them only when nobody's research matches.
    if terms and any(r["matches"]["research_areas"] for r in rows):
        rows = [r for r in rows if r["matches"]["research_areas"]]
    return rows


@tool("enrollment_summary", "Seats, enrollment, and waitlists per department for a term.",
      scope="admin.read", args={"term": TERM_DOC})
def enrollment_summary(env: ToolEnv, term: str) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for view in list_sections(env, term):
        dept = view["course_code"].split()[0]
        row = rows.setdefault(dept, {"dept": dept, "sections": 0, "seats": 0, "enrolled": 0,
                                     "waitlisted": 0, "full_sections": 0})
        row["sections"] += 1
        row["seats"] += view["capacity"]
        row["enrolled"] += view["enrolled"]
        row["waitlisted"] += view["waitlisted"]
        row["full_sections"] += view["enrolled"] >= view["capacity"]
    return [rows[dept] for dept in sorted(rows)]
