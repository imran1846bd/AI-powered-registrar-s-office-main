"""Deterministic fallback routing for when the model will not delegate.

Small local models sometimes echo the question or print "ask_records" as text
instead of making a native agent call. Rather than answer from memory, the
coordinator then picks specialists by keyword. The chosen specialist still
works through its own permission-checked tools, exactly as if the model had
chosen it, so this adds no access the model did not already have.
"""

import re

from registrar_agent.shared.models import Role

# Checked in order; a message may match several specialists. Compliance comes
# first so "how is GPA calculated" or "transcript cost" is a policy question,
# not a records lookup.
_ROUTES: list[tuple[str, re.Pattern]] = [
    ("compliance", re.compile(
        r"\b(?:polic(?:y|ies)|deadlines?|fees?|cost|price|how much|ferpa|privacy|calendar|"
        r"forms?|rules?|how (?:is|are|do|does)\b.*\b(?:calculated|computed|work)|"
        r"withdrawal|incomplete grade|pass/fail|academic standing polic|audit log|notifications?|"
        r"library|wi-?fi|internet|password reset|scholarships?|financial aid|tuition|bursar|"
        r"housing|dorms?|residence|clubs?|organi[sz]ations?|jobs?|careers?|internships?|parking|"
        r"president|provost|dean|counsel\w*|health|visa|international|contact|phone|email|"
        r"directory|registrar|change (?:my )?(?:name|address)|is this (?:assistant|ai|a person))\b"
        r"|নিয়ম|ফি|শেষ তারিখ|নীতি", re.I)),
    ("registration", re.compile(
        r"\b(?:add|enroll|register|drop|waitlist|can i take|eligible|eligibility|sign up)\b"
        r"|ভর্তি|যোগ কর|বাদ দাও|নিতে পারি", re.I)),
    ("planning", re.compile(
        r"\b(?:degree audit|run (?:my |an? )?audit|what.?if|switch(?:ed|ing)?|change (?:my )?major|graduat\w*|"
        r"next (?:semester|term)|recommend\w*|course plans?|advis(?:e|ing) plan|at risk|"
        r"academic risk|probation|dismissal|road\s?map|calculate|\d+\s*[-+*/]\s*\d+)\b"
        r"|গ্র্যাজুয়েশন|পরের সেমিস্টার", re.I)),
    ("scheduling", re.compile(
        r"\b(?:schedule|timetable|sections?|seats?|instructors?|professors?|faculty|teachers?|teaching|roster|"
        r"enrollment summary|grade distribution|course statistics|prerequisites?|"
        r"(?:about|describe|description of) [A-Z]{2,4}\s?\d{3})\b"
        r"|রুটিন|শিডিউল|ক্লাস", re.I)),
    ("records", re.compile(
        r"\b(?:gpa|grades?|transcripts?|holds?|profile|standing|credits earned|my credits|"
        r"advisees|advisor|department|my major|my program|list (?:all )?students|who (?:has )?accessed)\b"
        r"|জিপিএ|গ্রেড|রেজাল্ট|ট্রান্সক্রিপ্ট", re.I)),
]

# Group reports for faculty and staff belong to planning, not records.
_COHORT = re.compile(r"\b(?:at risk|academic risk|probation|graduat\w*|course plans?)\b", re.I)


def keyword_routes(message: str, role: Role) -> list[str]:
    """Specialists whose topics the message names, in a stable order (may be empty)."""
    found = [(match.start(), name) for name, pattern in _ROUTES
             if (match := pattern.search(message))]
    agents = [name for _, name in sorted(found)]  # in the order the message asks
    if ("planning" in agents and "records" in agents and _COHORT.search(message)
            and not re.search(r"\b(?:gpa|grades?|transcripts?|holds?|profile|standing)\b", message, re.I)):
        agents.remove("records")  # "my advisees at academic risk" is one cohort report
    if "compliance" in agents and "records" in agents and re.search(
            r"\b(?:cost|fee|price|how much|calculated|computed)\b", message, re.I):
        agents.remove("records")  # "transcript cost", "how is GPA calculated"
    if "registration" in agents and "planning" in agents and re.search(
            r"\b(?:what.?if|switch|change (?:my )?major)\b", message, re.I):
        agents.remove("registration")
    return agents


_HUMAN = re.compile(
    r"\b(?:talk|speak|chat)\s+(?:to|with)\s+(?:a\s+|an\s+|some\s*one|real\s+)*"
    r"(?:person|human|staff|someone|advisor|agent)\b|\breal person\b|"
    r"\b(?:want|need|get|connect me (?:to|with))\s+(?:a|an|some|to talk to a)?\s*"
    r"(?:person|human|staff member|someone)\b|মানুষের সাথে|স্টাফ", re.I)


def wants_a_person(message: str) -> bool:
    """The user asked for a human (handled without the model when it forgets)."""
    return bool(_HUMAN.search(message))


def looks_like_routing_text(reply: str, message: str) -> bool:
    """True when a 'direct answer' is really a failed delegation: an echo of the
    question, or routing written out as text."""
    text = reply.strip()
    if not text:
        return True
    if re.search(r"\bask_[a-z_]+\b|handoff_to_person|->\s*ask|\brequest\s*\"", text):
        return True
    norm = lambda s: re.sub(r"\W+", " ", s).strip().casefold()  # noqa: E731
    # Only a question (an echo or a rephrasing), with no answer after it.
    return norm(text) == norm(message) or (text.endswith("?") and "\n" not in text
                                           and len(text) < 2 * len(message) + 40)


def strip_echo(reply: str, message: str) -> str:
    """Remove a copy of the user's question at the start of an answer."""
    text = reply.lstrip()
    if text.casefold().startswith(message.strip().casefold()):
        rest = text[len(message.strip()):].lstrip(" ?\n\t")
        return rest or reply
    return reply
