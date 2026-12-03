"""Deterministic academic reports over simulated SIS data; never confers a degree
or makes a dismissal decision. ToolLayer applies role/relationship restrictions.
"""
from collections import Counter
from dataclasses import replace
from typing import Any

from registrar_agent.shared.errors import NotFound, ValidationFailed
from registrar_agent.tools.base import ToolEnv, tool
from registrar_agent.tools.catalog import normalize_course
from registrar_agent.tools.degree_audit import audit, recommend_courses
from registrar_agent.tools.student_system import (
    GRADE_POINTS, Snapshot, compute_gpa, get_student, latest_attempts, meets_grade,
    summary, validate_enrollment, _overlaps,
)

GRADE_ORDER = list(GRADE_POINTS)
REPORT_NOTE = "Reports use fictional records. Flags support staff review; they are not degree conferrals or dismissal decisions."


def _term(env: ToolEnv, code: str | None) -> dict:
    code = (code or env.settings.current_term).upper()
    row = env.store.get("terms", code)
    if row is None:
        raise NotFound(f"No academic term {code}")
    return row


def _students(env: ToolEnv, program_code: str | None, advisor_id: str | None) -> list[dict]:
    if program_code and program_code.strip().lower() in {"all", "all programs", "any", "none"}:
        program_code = None
    if program_code:
        program_code = program_code.upper()
        if env.store.get("programs", program_code) is None:
            raise NotFound(f"No program {program_code}")
    if advisor_id and env.store.get("faculty", advisor_id) is None:
        raise NotFound(f"No faculty member {advisor_id}")
    return [student for student in env.store.all("students")
            if (not program_code or student["program"] == program_code)
            and (not advisor_id or student["advisor_id"] == advisor_id)]


def _student_name(student: dict) -> str:
    return f"{student['first_name']} {student['last_name']}"


@tool("get_grade_statistics", "Grade distribution (A, B, C, D, F), failure rates and weighted GPA for courses or departments. Faculty see only their own teaching; administrators may view all courses. Omit term to include all posted terms.",
      scope="analytics.grades", args={"term": "Term such as SP2026; omit for all terms", "course_code": "Optional course such as CS 101", "dept": "Optional CS, MATH or PHYS", "instructor_id": "Faculty ID; automatically restricted for faculty"})
def get_grade_statistics(env: ToolEnv, term: str | None = None, course_code: str | None = None,
                         dept: str | None = None, instructor_id: str | None = None) -> dict[str, Any]:
    if term:
        term = _term(env, term)["code"]
    if course_code:
        course_code = normalize_course(course_code)
        if env.store.get("courses", course_code) is None:
            raise NotFound(f"No course {course_code}")
    if dept:
        dept = dept.upper()
        if env.store.get("departments", dept) is None:
            raise NotFound(f"No department {dept}")
    if instructor_id and env.store.get("faculty", instructor_id) is None:
        raise NotFound(f"No faculty member {instructor_id}")
    snapshot = Snapshot.load(env.store)
    groups: dict[str, dict] = {}
    overall = Counter()
    other, pending, points, credits = 0, 0, 0.0, 0
    for enrollment in snapshot.enrollments:
        section = snapshot.sections[enrollment["section_id"]]
        course = snapshot.courses[section["course_code"]]
        if (term and section["term"] != term) or (course_code and course["code"] != course_code):
            continue
        if (dept and course["dept"] != dept) or (instructor_id and section["instructor_id"] != instructor_id):
            continue
        if enrollment["status"] in {"dropped", "waitlisted"}:
            continue
        row = groups.setdefault(course["code"], {"course_code": course["code"], "title": course["title"],
            "distribution": {grade: 0 for grade in GRADE_ORDER}, "graded_attempts": 0,
            "non_gpa_results": 0, "pending": 0, "points": 0.0, "credits": 0, "terms": set()})
        row["terms"].add(section["term"])
        grade = enrollment.get("grade")
        if enrollment["status"] == "completed" and grade in GRADE_POINTS:
            row["distribution"][grade] += 1
            row["graded_attempts"] += 1
            row["points"] += GRADE_POINTS[grade] * course["credits"]
            row["credits"] += course["credits"]
            overall[grade] += 1
            points += GRADE_POINTS[grade] * course["credits"]
            credits += course["credits"]
        elif enrollment["status"] == "completed":
            row["non_gpa_results"] += 1
            other += 1
        else:
            row["pending"] += 1
            pending += 1
    courses = []
    for row in sorted(groups.values(), key=lambda value: value["course_code"]):
        row["average_gpa"] = round(row.pop("points") / row["credits"], 2) if row["credits"] else None
        row.pop("credits")
        row["terms"] = sorted(row["terms"], key=lambda code: snapshot.terms[code]["sort_order"])
        count = row["graded_attempts"]
        row["failure_rate"] = round(row["distribution"]["F"] / count * 100, 1) if count else None
        courses.append(row)
    total = sum(overall.values())
    distribution = {grade: overall[grade] for grade in GRADE_ORDER}
    average = round(points / credits, 2) if credits else None
    lines = [f"**Course grade statistics — {term or 'all terms'}**",
             f"{total} graded attempts; {pending} pending results; {other} non-GPA results. "
             f"Credit-weighted GPA: {average if average is not None else 'not available'}.",
             "Each completed attempt counts once, including repeats. W/P/I and missing grades are excluded from GPA and A–F percentages.",
             "", "| Course | Graded attempts | A / A− | F | F rate | GPA |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in courses:
        lines.append(f"| {row['course_code']} | {row['graded_attempts']} | {row['distribution']['A'] + row['distribution']['A-']} | {row['distribution']['F']} | {str(row['failure_rate']) + '%' if row['failure_rate'] is not None else 'N/A'} | {row['average_gpa'] if row['average_gpa'] is not None else 'N/A'} |")
    lines += ["", "Letter grades: " + ", ".join(f"{grade}: {count}" for grade, count in distribution.items()), REPORT_NOTE]
    return {"term": term, "filters": {"course_code": course_code, "dept": dept, "instructor_id": instructor_id},
            "distribution": distribution, "graded_attempts": total, "pending": pending,
            "non_gpa_results": other, "average_gpa": average,
            "failure_rate": round(overall["F"] / total * 100, 1) if total else None,
            "courses": courses, "summary_markdown": "\n".join(lines)}


def graduation_for_student(env: ToolEnv, student: dict, snapshot: Snapshot, target: dict) -> dict:
    history = snapshot.history(student["id"])
    gpa, earned = compute_gpa(history)
    completed = latest_attempts(history)
    passed = {code for code, row in completed.items() if meets_grade(row["grade"])}
    active = {row["course_code"]: row for row in history
              if row["status"] == "enrolled" and row["sort_order"] <= target["sort_order"]}
    coverage = passed | set(active)
    program = env.store.get("programs", student["program"])
    missing, projected_missing = [], []
    for group in program["requirements"]:
        done = len(passed & set(group["courses"]))
        projected = len(coverage & set(group["courses"]))
        if done < group["min_count"]:
            missing.append({"group": group["label"], "courses_needed": group["min_count"] - done})
        if projected < group["min_count"]:
            projected_missing.append({"group": group["label"], "courses_needed": group["min_count"] - projected})
    credits = earned + student["gen_ed_credits"]
    already_credited = {code for code, row in completed.items() if row["grade"] in GRADE_POINTS and row["grade"] != "F"}
    projected_credits = credits + sum(row["credits"] for code, row in active.items() if code not in already_credited)
    gen_ed = student.get("general_education_complete")
    if gen_ed is False:
        status = "requirements_outstanding"
    elif not missing and credits >= 120 and gpa is not None and gpa >= 2.0:
        status = "ready_for_review" if gen_ed is True else "verification_required"
    elif not projected_missing and projected_credits >= 120 and gpa is not None and gpa >= 2.0:
        status = "on_track_pending_grades"
    else:
        status = "requirements_outstanding"
    reasons = []
    if credits < 120:
        reasons.append(f"{120 - credits} earned credits still needed")
    if gpa is None or gpa < 2:
        reasons.append("Cumulative GPA must be at least 2.0")
    if missing:
        reasons.append("Major requirements not all completed")
    if gen_ed is not True:
        reasons.append("General education incomplete" if gen_ed is False else "General education completion not recorded; verify with staff")
    reasons.append("Graduation application and final registrar approval require staff verification")
    return {"student_id": student["id"], "name": _student_name(student), "program_code": student["program"],
        "advisor_id": student["advisor_id"], "gpa": gpa, "credits_earned": credits,
        "projected_credits": projected_credits, "major_complete": not missing,
        "general_education_complete": gen_ed, "status": status, "missing_requirements": missing,
        "projected_missing_requirements": projected_missing, "reasons": reasons, "term": target["code"]}


@tool("get_graduation_report", "Group students by graduation readiness: academic requirements met, on track pending grades, or requirements outstanding. Checks 120 credits, GPA 2.0, major courses, and explicitly reports missing general-education verification. This is not a degree award.", scope="analytics.cohort", args={"program_code": "Optional BS-CS, BS-MATH or BS-PHYS. OMIT for all students/programs.", "advisor_id": "Optional faculty ID F2001. OMIT for all students; never put the signed-in administrator ID here.", "term": "Optional FA2026 or SP2027; omit for current term"})
def get_graduation_report(env: ToolEnv, program_code: str | None = None,
                          advisor_id: str | None = None, term: str | None = None) -> dict[str, Any]:
    target = _term(env, term)
    if target["code"] not in {env.settings.current_term, env.settings.registration_term}:
        raise ValidationFailed("Graduation projections support the current or registration term only.")
    snapshot = Snapshot.load(env.store)
    rows = []
    for student in _students(env, program_code, advisor_id):
        rows.append(graduation_for_student(env, student, snapshot, target))
    counts = dict(Counter(row["status"] for row in rows))
    lines = [f"**Graduation readiness — {target['name']}**", "Projected completion assumes passing enrolled courses; waitlists do not count.",
             "", "| Student | Program | GPA | Earned / projected credits | Readiness |", "| --- | --- | ---: | ---: | --- |"]
    for row in rows:
        lines.append(f"| {row['student_id']} {row['name']} | {row['program_code']} | {row['gpa'] if row['gpa'] is not None else 'N/A'} | {row['credits_earned']} / {row['projected_credits']} | {row['status'].replace('_', ' ')} |")
    lines += ["", "Minimums: 120 earned credits, cumulative GPA 2.0, all major requirements, and verified general education. Missing verification is never treated as completion.", REPORT_NOTE]
    return {"term": target["code"], "students": rows, "counts": counts, "total_students": len(rows),
            "summary_markdown": "\n".join(lines), "policy": "policies/graduation.md"}


@tool("get_graduation_status", "Check ONE student's graduation eligibility, GPA, 120-credit minimum, major requirements and missing general-education verification. Use this for 'will I graduate?' alongside the degree audit. Projections assume passing enrolled courses, not proposed courses or waitlists.",
      scope="student.read", args={"student_id": "Student ID such as S1007", "term": "Current or registration term; omit for registration term"})
def get_graduation_status(env: ToolEnv, student_id: str, term: str | None = None) -> dict[str, Any]:
    target = _term(env, term or env.settings.registration_term)
    if target["code"] not in {env.settings.current_term, env.settings.registration_term}:
        raise ValidationFailed("Graduation projections support the current or registration term only.")
    row = graduation_for_student(env, get_student(env.store, student_id), Snapshot.load(env.store), target)
    row["credits_needed_now"] = max(0, 120 - row["credits_earned"])
    row["credits_needed_after_enrolled"] = max(0, 120 - row["projected_credits"])
    decisions = {
        "ready_for_review": "Your recorded academic requirements are met; final graduation approval is still required.",
        "verification_required": "Your recorded credit, GPA and major checks are met, but general education still needs verification.",
        "on_track_pending_grades": "You are on track academically if you pass the enrolled courses; graduation is not confirmed yet.",
        "requirements_outstanding": "Not yet: your records still show outstanding graduation requirements.",
    }
    lines = [decisions[row["status"]],
             f"You have {row['credits_earned']} of 120 required credits and a cumulative GPA of {row['gpa'] if row['gpa'] is not None else 'not yet available'} (minimum 2.0).",
             f"Passing all enrolled courses through {target['name']} would bring you to {row['projected_credits']} credits; {row['credits_needed_after_enrolled']} more credits would still be needed.",
             "Proposed courses and waitlists are excluded; they are not enrollments."]
    for group in row["projected_missing_requirements"]:
        lines.append(f"{group['group']}: {group['courses_needed']} requirement course(s) still to schedule.")
    if row["general_education_complete"] is not True:
        lines.append("General education is incomplete." if row["general_education_complete"] is False else
                     "General-education completion is not recorded; confirm it with your advisor or registrar.")
    lines.append("The graduation application and final registrar approval also need verification.")
    row["summary_markdown"] = "\n\n".join(lines)
    return row


@tool("get_course_failure_impact", "Simulate failing a currently enrolled course without changing any records. Returns the affected requirement, elective replacements, credit gap and conditional graduation impact. Use for 'if I fail Probability, can I graduate?'.",
      scope="student.read", args={"student_id": "Student ID", "course_code": "Course code from the student's audit, e.g. MATH 310"})
def get_course_failure_impact(env: ToolEnv, student_id: str, course_code: str) -> dict[str, Any]:
    student = get_student(env.store, student_id)
    code = normalize_course(course_code)
    snapshot = Snapshot.load(env.store)
    course = snapshot.courses.get(code)
    if course is None:
        raise NotFound(f"No course {code}")
    active = [row for row in snapshot.history(student_id)
              if row["course_code"] == code and row["status"] == "enrolled"
              and row["term"] in {env.settings.current_term, env.settings.registration_term}]
    if not active:
        raise ValidationFailed(f"{code} is not currently enrolled for this student. Specify a current or registered course for a failure scenario.")
    section_id = active[0]["section_id"]
    hypothetical = replace(snapshot, enrollments=[
        row | {"status": "completed", "grade": "F"}
        if row["student_id"] == student_id and row["section_id"] == section_id else row
        for row in snapshot.enrollments])
    target = _term(env, env.settings.registration_term)
    before = graduation_for_student(env, student, snapshot, target)
    after = graduation_for_student(env, student, hypothetical, target)
    program = env.store.get("programs", student["program"])
    groups = []
    for group in program["requirements"]:
        if code not in group["courses"]:
            continue
        mandatory = group["min_count"] == len(group["courses"])
        groups.append({"group": group["label"], "mandatory_course": mandatory,
                       "alternatives": [] if mandatory else [
                           {"code": other, "title": snapshot.courses[other]["title"]}
                           for other in group["courses"] if other != code]})
    lines = [f"If you fail {code} ({course['title']}), it earns no credit and cannot satisfy a major requirement."]
    for group in groups:
        lines.append(f"It is mandatory for {group['group']}; you would need to repeat it with C- or better."
                     if group["mandatory_course"] else
                     f"It is an elective option in {group['group']}. You may repeat it or satisfy the group's required count with other approved options: " +
                     ", ".join(option["code"] for option in group["alternatives"]) + ".")
    lines.append(f"Assuming other enrolled courses pass, projected credits would fall from {before['projected_credits']} to {after['projected_credits']} out of 120; {max(0, 120 - after['projected_credits'])} credits would still be needed.")
    lines.append("Graduation can still be pursued after completing the outstanding requirements. A delay depends on replacement availability, prerequisites, credits and passing grades; no exact graduation term is confirmed.")
    lines.append("This is a hypothetical scenario. No grade or registration has been changed.")
    return {"student_id": student_id, "course_code": code, "title": course["title"],
            "hypothetical": True, "requirement_groups": groups,
            "before": before, "after_failure": after,
            "summary_markdown": "\n\n".join(lines)}


def risk_for_student(env: ToolEnv, student: dict, snapshot: Snapshot, target: dict) -> dict:
    history = [row for row in snapshot.history(student["id"]) if row["sort_order"] <= target["sort_order"]]
    gpa, _ = compute_gpa(history)
    term_gpas = []
    for code, term in sorted(snapshot.terms.items(), key=lambda item: item[1]["sort_order"]):
        term_gpa, _ = compute_gpa([row for row in history if row["term"] == code])
        if term_gpa is not None:
            term_gpas.append({"term": code, "gpa": term_gpa})
    recent = term_gpas[-2:]
    recurring_low_terms = len(recent) == 2 and all(row["gpa"] < 2 for row in recent)
    if gpa is None:
        status, reason = "no_graded_history", "No completed GPA-bearing grades are recorded."
    elif gpa < 2 and recurring_low_terms:
        status, reason = "priority_review", "Cumulative GPA below 2.0 and two recent graded terms below 2.0."
    elif gpa < 2:
        status, reason = "probation", "Cumulative GPA below the published 2.0 good-standing threshold."
    elif recent and recent[-1]["gpa"] < 2:
        status, reason = "advising_watch", "Cumulative GPA is at least 2.0, but the latest graded term is below 2.0."
    else:
        status, reason = "good_standing", "Cumulative GPA is at least 2.0; no recent-term watch flag."
    return {"student_id": student["id"], "name": _student_name(student), "program_code": student["program"],
            "advisor_id": student["advisor_id"], "gpa": gpa, "recent_terms": recent,
            "status": status, "reason": reason,
            "review_required": status in {"priority_review", "probation", "advising_watch"},
            "dismissal_decision": "not_determined"}


@tool("get_academic_risk_report", "Student-group academic risk and probation report, optionally filtered by program and advisor. Flags low cumulative/recent term GPA for advising. No dismissal policy is supplied, so this never declares a student dismissed.", scope="analytics.cohort", args={"program_code": "Optional BS-CS, BS-MATH or BS-PHYS. OMIT for all programs.", "advisor_id": "Optional faculty ID F2001. OMIT for all students. A9001 is not an advisor.", "term": "Optional academic term; omit for current term"})
def get_academic_risk_report(env: ToolEnv, program_code: str | None = None,
                             advisor_id: str | None = None, term: str | None = None) -> dict[str, Any]:
    target = _term(env, term)
    snapshot = Snapshot.load(env.store)
    students = [risk_for_student(env, row, snapshot, target) for row in _students(env, program_code, advisor_id)]
    order = {"priority_review": 0, "probation": 1, "advising_watch": 2, "no_graded_history": 3, "good_standing": 4}
    students.sort(key=lambda row: (order[row["status"]], row["student_id"]))
    note = "Probation uses the published cumulative GPA < 2.0 rule. Watch/priority flags are advising indicators, not institutional dismissal criteria. No dismissal rule is recorded; staff must determine any dismissal outcome."
    lines = [f"**Academic standing and risk — as of {target['name']}**", note, "",
             "| Student | Program | Cumulative GPA | Review flag | Reason |", "| --- | --- | ---: | --- | --- |"]
    for row in students:
        lines.append(f"| {row['student_id']} {row['name']} | {row['program_code']} | {row['gpa'] if row['gpa'] is not None else 'N/A'} | {row['status'].replace('_',' ')} | {row['reason']} |")
    return {"term": target["code"], "students": students, "counts": dict(Counter(row["status"] for row in students)),
            "review_count": sum(row["review_required"] for row in students), "total_students": len(students),
            "note": note, "policy": "policies/academic_standing.md", "summary_markdown": "\n".join(lines)}


@tool("get_advising_plan", "Build a conflict-checked next-term course plan for one student. Uses unmet requirements, prerequisite checks, holds, seat availability, existing timetable and credit limits. Suggestions only; never enrolls. For multiple advisees use get_advisor_report instead.", scope="student.read", args={"student_id": "One student ID beginning S, e.g. S1003. Never a faculty ID. For 'my advisees' call get_advisor_report instead.", "term": "Registration term SP2027; omit for the default"})
def get_advising_plan(env: ToolEnv, student_id: str, term: str | None = None) -> dict[str, Any]:
    term_row = _term(env, term or env.settings.registration_term)
    if term_row["status"] != "registration_open":
        raise ValidationFailed("Course plans require a term open for registration.")
    student = get_student(env.store, student_id)
    snapshot = Snapshot.load(env.store)
    profile = summary(env.store, snapshot, student_id)
    degree = audit(env, student_id)
    group_slots = {row["label"]: max(0, row["required"] - row["completed"] - row["in_progress"] - row["planned"]) for row in degree["groups"]}
    existing = [row for row in snapshot.history(student_id) if row["term"] == term_row["code"] and row["status"] == "enrolled"]
    total_credits = sum(row["credits"] for row in existing)
    selected, blocked, seen = [], [], set()
    for course in recommend_courses(env, student_id, term_row["code"]):
        if course["code"] in seen or not group_slots.get(course["requirement"], 0):
            continue
        seen.add(course["code"])
        candidates = [snapshot.section_view(section) for section in snapshot.sections.values()
                      if section["term"] == term_row["code"] and section["course_code"] == course["code"]]
        candidates.sort(key=lambda row: (row["enrolled"] >= row["capacity"], row["section_id"]))
        reason = "No section available"
        for section in candidates:
            validation = validate_enrollment(env, student_id, section["section_id"])
            failures = [row["detail"] for row in validation["checks"] if not row["ok"] and row["check"] != "Seats"]
            if not validation["eligible"]:
                reason = "; ".join(failures)
                continue
            if not validation["seats_available"]:
                reason = "All eligible sections are full; a waitlist can be requested separately."
                continue
            if any(_overlaps(section, chosen) for chosen in selected):
                reason = "Conflicts with another course in this proposed plan"
                continue
            if total_credits + section["credits"] > env.settings.max_credits:
                reason = "Would exceed the credit limit when combined with the proposed plan"
                continue
            selected.append({key: section[key] for key in ("section_id", "course_code", "title", "credits", "days", "start_time", "end_time", "room")}
                            | {"requirement": course["requirement"]})
            total_credits += section["credits"]
            group_slots[course["requirement"]] -= 1
            break
        else:
            blocked.append({"course_code": course["code"], "reason": reason})
    advising_required = profile["gpa"] is not None and profile["gpa"] < 2.0
    lines = [f"**Advising plan — {profile['name']} ({student_id}), {term_row['name']}**",
             f"{sum(row['credits'] for row in existing)} credits already enrolled; {total_credits} credits with this proposal (limit {env.settings.max_credits}).",
             "Suggestions only. No registration has been changed.", "",
             "| Course | Section | Credits | Meeting | Requirement |", "| --- | --- | ---: | --- | --- |"]
    for row in selected:
        lines.append(f"| {row['course_code']} {row['title']} | {row['section_id']} | {row['credits']} | {row['days']} {row['start_time']}–{row['end_time']} | {row['requirement']} |")
    if advising_required:
        lines += ["", "Academic probation: meet with an advisor before registration under the academic standing policy."]
    if not selected:
        lines.append("No additional conflict-free requirement courses can currently be proposed.")
    if blocked:
        lines += ["", "Courses requiring attention:"] + [f"- {row['course_code']}: {row['reason']}" for row in blocked]
    return {"student_id": student_id, "name": profile["name"], "program_code": student["program"], "term": term_row["code"],
            "gpa": profile["gpa"], "holds": profile["holds"], "advising_required": advising_required, "selected_courses": selected, "blocked_courses": blocked,
            "existing_credits": sum(row["credits"] for row in existing), "proposed_total_credits": total_credits,
            "degree_percent_complete": degree["percent_complete"], "summary_markdown": "\n".join(lines)}


@tool("get_advisor_report", "Use for MY ADVISEES or a GROUP of advisees: course plans for every assigned student. Faculty scope is applied automatically. Omit all arguments for the signed-in advisor's next-term plans.", scope="analytics.cohort", args={"advisor_id": "OMIT for 'my advisees': the server supplies the faculty ID. Never use student_id for this report.", "program_code": "Optional BS-CS, BS-MATH or BS-PHYS; OMIT for all programs", "term": "Optional SP2027; omit for registration term"})
def get_advisor_report(env: ToolEnv, advisor_id: str | None = None,
                       program_code: str | None = None, term: str | None = None) -> dict[str, Any]:
    plans = [get_advising_plan(env, row["id"], term) for row in _students(env, program_code, advisor_id)]
    return {"term": term or env.settings.registration_term, "students": plans, "total_students": len(plans),
            "summary_markdown": "\n\n".join(row["summary_markdown"] for row in plans) or "No advisees match these filters."}
