"""Deterministic simulated data for Computer Science, Mathematics, and Physics.

Every person and record here is fictional. Real student data must never be
loaded into this project.
"""

import random
import shutil
from pathlib import Path

from registrar_agent.database.store import JsonStore, now

TERMS = [
    ("FA2023", "Fall 2023", "2023-08-28", "2023-12-15", "completed"),
    ("SP2024", "Spring 2024", "2024-01-16", "2024-05-10", "completed"),
    ("FA2024", "Fall 2024", "2024-08-26", "2024-12-13", "completed"),
    ("SP2025", "Spring 2025", "2025-01-14", "2025-05-09", "completed"),
    ("FA2025", "Fall 2025", "2025-08-25", "2025-12-12", "completed"),
    ("SP2026", "Spring 2026", "2026-01-13", "2026-05-08", "completed"),
    ("FA2026", "Fall 2026", "2026-08-24", "2026-12-11", "in_progress"),
    ("SP2027", "Spring 2027", "2027-01-12", "2027-05-07", "registration_open"),
]

DEPARTMENTS = [
    ("CS", "Computer Science", "Turing Hall"),
    ("MATH", "Mathematics", "Noether Hall"),
    ("PHYS", "Physics", "Faraday Hall"),
]

TIME_SLOTS = [
    ("MWF", "09:00", "09:50"),
    ("MWF", "10:00", "10:50"),
    ("MWF", "11:00", "11:50"),
    ("MWF", "13:00", "13:50"),
    ("TTh", "09:30", "10:45"),
    ("TTh", "11:00", "12:15"),
    ("TTh", "14:00", "15:15"),
    ("MWF", "14:00", "14:50"),
    ("TTh", "15:30", "16:45"),
]

# (code, title, credits, time slot, prerequisites, description)
COURSES = [
    ("CS 101", "Introduction to Programming", 3, 1, [],
     "Problem solving and program design in Python: variables, control flow, functions, and testing."),
    ("CS 102", "Data Structures", 3, 4, ["CS 101"],
     "Lists, stacks, queues, trees, hash tables, and graphs, with an introduction to complexity."),
    ("CS 201", "Algorithms", 3, 6, ["CS 102", "MATH 210"],
     "Design and analysis of algorithms: divide and conquer, greedy methods, dynamic programming, graph algorithms."),
    ("CS 210", "Computer Systems", 3, 3, ["CS 102"],
     "Machine-level representation of programs, memory hierarchy, processes, and systems programming in C."),
    ("CS 220", "Software Engineering", 3, 5, ["CS 102"],
     "Team software development: requirements, design, version control, testing, and code review."),
    ("CS 301", "Operating Systems", 3, 2, ["CS 210"],
     "Processes, threads, scheduling, synchronization, virtual memory, and file systems."),
    ("CS 310", "Database Systems", 3, 4, ["CS 201"],
     "Relational modeling, SQL, query processing, transactions, and indexing."),
    ("CS 320", "Machine Learning", 3, 3, ["CS 201", "MATH 220"],
     "Supervised and unsupervised learning, model evaluation, and neural networks."),
    ("CS 330", "Computer Networks", 3, 5, ["CS 210"],
     "Network layers, TCP/IP, routing, congestion control, and network security basics."),
    ("CS 340", "Theory of Computation", 3, 7, ["CS 201"],
     "Automata, formal languages, computability, and complexity classes."),
    ("CS 410", "Compilers", 3, 8, ["CS 340", "CS 210"],
     "Lexing, parsing, semantic analysis, intermediate representations, and code generation."),
    ("CS 450", "Senior Capstone", 3, 6, ["CS 201", "CS 220"],
     "A semester-long team project delivering a substantial software system."),
    ("MATH 151", "Calculus I", 4, 0, [],
     "Limits, derivatives, and integrals of functions of one variable, with applications."),
    ("MATH 152", "Calculus II", 4, 1, ["MATH 151"],
     "Techniques of integration, sequences and series, and parametric and polar curves."),
    ("MATH 210", "Discrete Mathematics", 3, 1, ["MATH 151"],
     "Logic, proof techniques, sets, combinatorics, recurrences, and graph theory."),
    ("MATH 220", "Linear Algebra", 3, 0, ["MATH 152"],
     "Vector spaces, linear transformations, matrices, eigenvalues, and orthogonality."),
    ("MATH 251", "Calculus III", 4, 3, ["MATH 152"],
     "Multivariable calculus: partial derivatives, multiple integrals, and vector calculus."),
    ("MATH 280", "Differential Equations", 3, 4, ["MATH 152"],
     "First- and second-order ODEs, systems, Laplace transforms, and qualitative methods."),
    ("MATH 310", "Probability", 3, 7, ["MATH 152"],
     "Probability spaces, random variables, distributions, expectation, and limit theorems."),
    ("MATH 320", "Abstract Algebra", 3, 6, ["MATH 210", "MATH 220"],
     "Groups, rings, and fields, with homomorphisms and quotient structures."),
    ("MATH 330", "Real Analysis", 3, 2, ["MATH 210", "MATH 251"],
     "Rigorous treatment of limits, continuity, differentiation, and integration."),
    ("MATH 340", "Numerical Analysis", 3, 8, ["MATH 220", "CS 101"],
     "Floating point, root finding, interpolation, numerical integration, and linear solvers."),
    ("MATH 410", "Complex Analysis", 3, 4, ["MATH 330"],
     "Analytic functions, contour integration, residues, and conformal maps."),
    ("MATH 420", "Topology", 3, 5, ["MATH 330"],
     "Topological spaces, continuity, compactness, connectedness, and metric spaces."),
    ("PHYS 171", "Physics I: Mechanics", 4, 2, ["MATH 151"],
     "Kinematics, Newton's laws, energy, momentum, rotation, and oscillations, with laboratory."),
    ("PHYS 172", "Physics II: Electricity and Magnetism", 4, 5, ["PHYS 171", "MATH 152"],
     "Electric fields, circuits, magnetism, induction, and electromagnetic waves, with laboratory."),
    ("PHYS 271", "Modern Physics", 3, 6, ["PHYS 172"],
     "Special relativity, the quantum hypothesis, atomic structure, and nuclear physics."),
    ("PHYS 280", "Mathematical Methods for Physics", 3, 0, ["PHYS 172", "MATH 251"],
     "Vector analysis, Fourier series, special functions, and partial differential equations."),
    ("PHYS 310", "Classical Mechanics", 3, 3, ["PHYS 172", "MATH 280"],
     "Lagrangian and Hamiltonian mechanics, central forces, and rigid bodies."),
    ("PHYS 320", "Electromagnetic Theory", 3, 4, ["PHYS 172", "MATH 251"],
     "Electrostatics, magnetostatics, Maxwell's equations, and radiation."),
    ("PHYS 330", "Quantum Mechanics I", 3, 7, ["PHYS 271", "MATH 220"],
     "Wave functions, the Schrodinger equation, operators, and the hydrogen atom."),
    ("PHYS 340", "Thermal and Statistical Physics", 3, 1, ["PHYS 271"],
     "Thermodynamic laws, ensembles, and quantum statistics."),
    ("PHYS 350", "Computational Physics", 3, 2, ["PHYS 172", "CS 101"],
     "Numerical simulation of physical systems: ODE solvers, Monte Carlo, and data analysis."),
    ("PHYS 410", "Quantum Mechanics II", 3, 0, ["PHYS 330"],
     "Perturbation theory, scattering, identical particles, and spin."),
    ("PHYS 450", "Advanced Laboratory", 3, 8, ["PHYS 271"],
     "Classic experiments in modern physics with error analysis and scientific writing."),
]

# Intro courses get a second section in the current and next terms.
SECOND_SECTION_SLOTS = {"CS 101": 5, "MATH 151": 4, "PHYS 171": 6}

PROGRAMS = {
    "BS-CS": {
        "name": "B.S. Computer Science",
        "dept": "CS",
        "requirements": [
            ("Computer Science core", None,
             ["CS 101", "CS 102", "CS 201", "CS 210", "CS 220", "CS 301", "CS 450"]),
            ("Mathematics cognates", None, ["MATH 151", "MATH 152", "MATH 210", "MATH 220"]),
            ("Upper-division CS electives (choose 2)", 2,
             ["CS 310", "CS 320", "CS 330", "CS 340", "CS 410"]),
        ],
        # The typical path through the degree, one list per semester.
        "plan": [
            ["CS 101", "MATH 151"], ["CS 102", "MATH 152"],
            ["CS 210", "MATH 210", "CS 220"], ["CS 201", "MATH 220"],
            ["CS 301", "CS 310"], ["CS 340", "CS 330"],
            ["CS 320", "CS 450"], ["CS 410"],
        ],
    },
    "BS-MATH": {
        "name": "B.S. Mathematics",
        "dept": "MATH",
        "requirements": [
            ("Mathematics core", None,
             ["MATH 151", "MATH 152", "MATH 210", "MATH 220", "MATH 251", "MATH 280",
              "MATH 320", "MATH 330"]),
            ("Cognates", None, ["CS 101", "PHYS 171"]),
            ("Upper-division MATH electives (choose 2)", 2,
             ["MATH 310", "MATH 340", "MATH 410", "MATH 420"]),
        ],
        "plan": [
            ["MATH 151", "CS 101"], ["MATH 152", "PHYS 171"],
            ["MATH 210", "MATH 251"], ["MATH 220", "MATH 280"],
            ["MATH 320", "MATH 310"], ["MATH 330", "MATH 340"],
            ["MATH 410"], ["MATH 420"],
        ],
    },
    "BS-PHYS": {
        "name": "B.S. Physics",
        "dept": "PHYS",
        "requirements": [
            ("Physics core", None,
             ["PHYS 171", "PHYS 172", "PHYS 271", "PHYS 280", "PHYS 310", "PHYS 320",
              "PHYS 330", "PHYS 340", "PHYS 450"]),
            ("Mathematics and computing cognates", None,
             ["MATH 151", "MATH 152", "MATH 220", "MATH 251", "MATH 280", "CS 101"]),
            ("Upper-division PHYS elective (choose 1)", 1, ["PHYS 350", "PHYS 410"]),
        ],
        "plan": [
            ["MATH 151", "CS 101"], ["PHYS 171", "MATH 152"],
            ["PHYS 172", "MATH 251"], ["PHYS 271", "MATH 220", "MATH 280"],
            ["PHYS 280", "PHYS 340"], ["PHYS 310", "PHYS 320", "PHYS 330"],
            ["PHYS 450", "PHYS 350"], ["PHYS 410"],
        ],
    },
}

FACULTY = [
    ("F2001", "Grace Liu", "Professor", "CS"),
    ("F2002", "Alan Okafor", "Associate Professor", "CS"),
    ("F2003", "Priya Raman", "Assistant Professor", "CS"),
    ("F2004", "Helena Novak", "Professor", "MATH"),
    ("F2005", "Marcus Bell", "Associate Professor", "MATH"),
    ("F2006", "Ruth Adeyemi", "Assistant Professor", "MATH"),
    ("F2007", "Lise Tanaka", "Professor", "PHYS"),
    ("F2008", "Omar Farouk", "Associate Professor", "PHYS"),
]

# Simulated research areas, consistent with the courses each person teaches.
FACULTY_RESEARCH = {
    "F2001": ["Machine learning", "Artificial intelligence", "Programming languages and compilers"],
    "F2002": ["Cybersecurity", "Network security", "Computer networks", "Distributed systems"],
    "F2003": ["Cryptography", "Theory of computation", "Database systems", "Software engineering"],
    "F2004": ["Abstract algebra", "Number theory", "Complex analysis"],
    "F2005": ["Real analysis", "Topology", "Discrete mathematics"],
    "F2006": ["Numerical analysis", "Probability and statistics", "Differential equations"],
    "F2007": ["Particle physics", "Modern physics"],
    "F2008": ["Quantum mechanics", "Computational physics", "Condensed matter physics"],
}

ADMINS = [("A9001", "Jordan Avery (Registrar)")]

# (id, first, last, program, year in school, ability, advisor)
STUDENTS = [
    ("S1001", "Ava", "Martinez", "BS-CS", 4, 0.85, "F2001"),
    ("S1002", "Ben", "Okoro", "BS-CS", 1, 0.6, "F2002"),
    ("S1003", "Chloe", "Nguyen", "BS-CS", 3, 0.55, "F2003"),
    ("S1004", "Diego", "Ramirez", "BS-CS", 2, 0.7, "F2001"),
    ("S1005", "Elena", "Petrova", "BS-MATH", 4, 0.9, "F2004"),
    ("S1006", "Farah", "Siddiqui", "BS-MATH", 2, 0.75, "F2005"),
    ("S1007", "George", "Lindqvist", "BS-MATH", 3, 0.65, "F2006"),
    ("S1008", "Hana", "Kim", "BS-MATH", 1, 0.8, "F2004"),
    ("S1009", "Isaac", "Mensah", "BS-PHYS", 3, 0.7, "F2007"),
    ("S1010", "Julia", "Costa", "BS-PHYS", 4, 0.8, "F2008"),
    ("S1011", "Kenji", "Watanabe", "BS-PHYS", 2, 0.6, "F2007"),
    ("S1012", "Leila", "Haddad", "BS-PHYS", 1, 0.75, "F2008"),
]

GRADE_OVERRIDES = {("S1003", "CS 220"): "D"}
DIRECTORY_OPT_OUT = {"S1007"}
HOLDS = [
    ("S1004", "Financial", "Unpaid balance from Spring 2026. Contact the Bursar's Office.", 1, 1),
    ("S1011", "Advising", "Meet with your advisor before registering for Spring 2027.", 1, 0),
]
# Spring 2027 registrations already on file (CS 102-01 is full to demonstrate waitlists).
PRE_REGISTRATIONS = [
    ("S1001", "CS 410"), ("S1005", "MATH 420"), ("S1010", "PHYS 410"),
    ("S1008", "CS 102"), ("S1012", "CS 102"),
]
SMALL_SECTIONS = {("SP2027", "CS 102"): 2}

GRADE_LADDER = ["A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D", "F"]


def _draw_grade(rng: random.Random, ability: float) -> str:
    """Draw a letter grade; higher ability skews toward the top of the ladder."""
    position = rng.gauss((1 - ability) * 7, 1.4)
    index = max(0, min(len(GRADE_LADDER) - 2, round(position)))
    return GRADE_LADDER[index]


def _capacity(code: str) -> int:
    level = int(code.split()[1]) // 100
    return {1: 30, 2: 25}.get(level, 20)


COLLECTIONS = ("terms", "departments", "programs", "courses", "faculty", "students",
               "sections", "enrollments", "users", "workflows", "handoffs")
LOGS = ("audit", "transcript_orders", "notifications")


def reset(root: Path) -> None:
    """Remove only the files this project owns inside the data folder."""
    for name in COLLECTIONS:
        shutil.rmtree(root / name, ignore_errors=True)
    for name in LOGS:
        (root / f"{name}.jsonl").unlink(missing_ok=True)


def seed_database(root: str | Path) -> JsonStore:
    """Fill the data folder at root with fresh simulated records."""
    root = Path(root)
    reset(root)
    store = JsonStore(root)

    term_codes = [term[0] for term in TERMS]
    buildings = {code: building for code, _, building in DEPARTMENTS}
    dept_faculty = {
        dept: [fid for fid, _, _, d in FACULTY if d == dept] for dept, _, _ in DEPARTMENTS
    }
    course_info = {c[0]: c for c in COURSES}

    for order, (code, name, start, end, status) in enumerate(TERMS):
        store.put("terms", code, {"code": code, "name": name, "start_date": start,
                                  "end_date": end, "status": status, "sort_order": order})
    for code, name, building in DEPARTMENTS:
        store.put("departments", code, {"code": code, "name": name, "building": building})
    for code, program in PROGRAMS.items():
        store.put("programs", code, {
            "code": code,
            "name": program["name"],
            "dept": program["dept"],
            "requirements": [
                {"label": label, "min_count": min_count or len(courses), "courses": courses}
                for label, min_count, courses in program["requirements"]
            ],
        })
    for code, title, credits, _, prereqs, description in COURSES:
        dept, number = code.split()
        store.put("courses", code, {
            "code": code, "dept": dept, "number": int(number), "title": title,
            "credits": credits, "description": description,
            "prerequisites": [{"course": p, "min_grade": "C-"} for p in prereqs],
        })
    for fid, name, title, dept in FACULTY:
        email = f"{name.split()[0][0].lower()}{name.split()[1].lower()}@faculty.uniregai.edu"
        store.put("faculty", fid, {"id": fid, "name": name, "title": title, "dept": dept,
                                   "email": email,
                                   "research_areas": FACULTY_RESEARCH.get(fid, [])})
        store.put("users", fid, {"id": fid, "role": "faculty", "display_name": f"Dr. {name}"})
    for aid, name in ADMINS:
        store.put("users", aid, {"id": aid, "role": "admin", "display_name": name})

    def add_section(term: str, code: str, section_no: str = "01", slot: int | None = None) -> str:
        dept, number = code.split()
        days, start, end = TIME_SLOTS[course_info[code][3] if slot is None else slot]
        instructors = dept_faculty[dept]
        section_id = f"{term}-{dept}{number}-{section_no}"
        store.put("sections", section_id, {
            "id": section_id,
            "course_code": code,
            "term": term,
            "section_no": section_no,
            "instructor_id": instructors[(int(number) + int(section_no)) % len(instructors)],
            "days": days,
            "start_time": start,
            "end_time": end,
            "room": f"{buildings[dept]} {100 + int(number) % 100 + int(section_no)}",
            "capacity": SMALL_SECTIONS.get((term, code), _capacity(code)),
        })
        return section_id

    section_ids: dict[tuple[str, str], str] = {}
    for term in ("FA2026", "SP2027"):
        for code in course_info:
            section_ids[(term, code)] = add_section(term, code)
        for code, slot in SECOND_SECTION_SLOTS.items():
            add_section(term, code, "02", slot)

    def section_for(term: str, code: str) -> str:
        if (term, code) not in section_ids:
            section_ids[(term, code)] = add_section(term, code)
        return section_ids[(term, code)]

    def enroll(student_id: str, section_id: str, status: str, grade: str | None = None) -> None:
        key = f"{student_id}_{section_id}"
        store.put("enrollments", key, {"id": key, "student_id": student_id,
                                       "section_id": section_id, "status": status,
                                       "grade": grade, "updated_at": now()})

    holds = {sid: [] for sid, *_ in STUDENTS}
    for sid, kind, description, blocks_registration, blocks_transcripts in HOLDS:
        holds[sid].append({"kind": kind, "description": description,
                           "blocks_registration": bool(blocks_registration),
                           "blocks_transcripts": bool(blocks_transcripts)})

    for sid, first, last, program_code, year, ability, advisor in STUDENTS:
        rng = random.Random(sid)
        entry_index = term_codes.index("FA2026") - 2 * (year - 1)
        completed_terms = 2 * (year - 1)
        store.put("students", sid, {
            "id": sid,
            "first_name": first,
            "last_name": last,
            "email": f"{first.lower()}.{last.lower()}@students.uniregai.edu",
            "program": program_code,
            "catalog_year": f"{2026 - year + 1}-{2026 - year + 2}",
            "advisor_id": advisor,
            "gen_ed_credits": 14 * completed_terms,
            "directory_opt_out": sid in DIRECTORY_OPT_OUT,
            "holds": holds[sid],
        })
        store.put("users", sid, {"id": sid, "role": "student", "display_name": f"{first} {last}"})

        plan = PROGRAMS[program_code]["plan"]
        for offset in range(completed_terms + 1):
            term = term_codes[entry_index + offset]
            for code in plan[offset]:
                if term == "FA2026":
                    enroll(sid, section_for(term, code), "enrolled")
                else:
                    grade = GRADE_OVERRIDES.get((sid, code)) or _draw_grade(rng, ability)
                    enroll(sid, section_for(term, code), "completed", grade)

    for sid, code in PRE_REGISTRATIONS:
        enroll(sid, section_ids[("SP2027", code)], "enrolled")
    return store
