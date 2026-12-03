"""Course & Scheduling agent: courses, professors, and schedules."""

from registrar_agent.agents.base import Agent


class SchedulingAgent(Agent):
    name = "scheduling"
    title = "Course & Scheduling Agent"
    description = ("Course descriptions and prerequisites, course search, section times and "
                   "seats, instructors and faculty research areas (who works on a topic), student class schedules, faculty teaching schedules, "
                   "class rosters, enrollment summaries, and course grade distributions / A-F statistics.")
    tools = frozenset({
        "search_courses", "get_course", "list_sections", "list_faculty", "list_terms",
        "get_student_schedule", "get_section_roster", "enrollment_summary", "get_grade_statistics",
    })
