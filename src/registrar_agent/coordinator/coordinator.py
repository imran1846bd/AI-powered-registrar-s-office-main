"""The Coordinator agent: intent understanding, task planning, and orchestration.

The coordinator is a language model whose tools are the specialist agents.
It reads the request, decides which specialists to ask (one per distinct
task), passes each a self-contained request, and composes their answers into
one reply. It never reads or changes records itself.
"""

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from registrar_agent.agents.base import session_context
from registrar_agent.config.settings import Settings
from registrar_agent.coordinator.keyword_routes import (keyword_routes, looks_like_routing_text,
                                                        strip_echo, wants_a_person)
from registrar_agent.coordinator.router import HANDOFF_MESSAGE, HANDOFF_TOOL, Router
from registrar_agent.model_router import ModelRouter, _WRITE
from registrar_agent.llm import ChatModel, ToolCall
from registrar_agent.orchestration import WorkflowManager, ExecutionState
from registrar_agent.handoff.queue import HandoffQueue
from registrar_agent.shared.errors import InvalidModelOutput, ModelUnavailable
from registrar_agent.shared.models import AgentResult, ChatResponse, RequestContext, Role, User
from registrar_agent.shared.answer import without_apologies
from registrar_agent.shared.parallel import run_parallel

logger = logging.getLogger(__name__)
PROMPT = (Path(__file__).parent / "prompts" / "routing.md").read_text(encoding="utf-8")
HISTORY_TURNS = 6
# Saving the live trace rewrites the workflow file; do it at most this often.
# The complete trace is always saved when the request finishes.
TRACE_SAVE_INTERVAL = 0.5
SCOPE_NOTE_START = "(Answer only the part your tools cover."
# A staff ticket is for a person, a complaint, distress or safety, not for a
# request the model is unsure how to route.
_NEEDS_STAFF = re.compile(
    r"\b(?:complain\w*|upset|angry|frustrat\w*|unfair|harass\w*|unsafe|emergency|threat\w*|"
    r"discriminat\w*|grievance|appeal|crisis|hurt|help me)\b", re.I)
_CAPABILITIES = re.compile(
    r"^\s*(?:what can (?:i|you) do|what (?:are|is) (?:my|your) (?:options|capabilit\w*|role)|"
    r"how can you help|help|what can i ask|what can i do as (?:a |an |the )?\w+)\s*[?.!]*\s*$", re.I)
CAPABILITIES = {
    Role.STUDENT: [
        "See your GPA, grades, holds and class schedule",
        "Check whether you can take a course, then add or drop it",
        "Run your degree audit, a what-if for another major, and a next-term plan",
        "Order an official transcript",
        "Ask about policies, deadlines, forms and campus offices",
    ],
    Role.FACULTY: [
        "See your advisees, their records and course plans",
        "See your teaching schedule and class rosters",
        "Grade distributions for your courses",
        "Graduation-readiness and academic-risk reports for your advisees",
        "Ask about policies, deadlines and campus offices",
    ],
    Role.ADMIN: [
        "View any student's profile, grades, holds, schedule and degree audit",
        "Check eligibility, and enroll or drop any student",
        "Send a notification to a student",
        "List all students; enrollment summaries; class rosters",
        "Grade distributions, graduation-readiness and academic-risk reports",
        "Read the audit log, a student's access history and the notification outbox",
        "Handle staff tickets in the dashboard queue",
    ],
}
_STUDENT_ID = re.compile(r"\b[Ss]\d{3,6}\b")
# Requests about one student's record or registration (not lists or reports).
_ONE_STUDENT = re.compile(
    r"\b(?:profile|gpa|grades?|holds?|schedule|degree audit|audit for|transcript|enroll|"
    r"register|drop|eligib\w*|can (?:the )?student take|notify|notification|e-?mail (?:a|the) "
    r"student|send (?:an? )?(?:email|message|notification)|course plan for|advising plan)\b", re.I)
_GROUP = re.compile(
    r"\b(?:all|every|list|students|advisees|report|summary|distribution|statistics|roster|"
    r"readiness|risk|probation|audit log|outbox|my (?:schedule|courses|teaching))\b", re.I)
_GREETING = re.compile(r"(?:hi|hello|hey|thanks|thank you|what can you do)[!.? ]*")
# Words and punctuation that can join several tasks in one message ("add X and
# show my schedule", "drop it, then ..."). Only messages without them may end
# right after the first round of specialist answers.
_COMPOUND = re.compile(r"\b(?:and|then|also|plus|after|before|both)\b|[,;&+]|\?.*\?", re.I)

EXAMPLES = {
    Role.STUDENT: [
        "What's my GPA?", "Show my schedule for next term", "Can I take CS 301?",
        "Add MATH 220", "Run my degree audit", "What if I switched to physics?",
        "What should I take next semester?", "What is the withdrawal deadline?",
        "Send my official transcript to admissions@gradschool.edu",
    ],
    Role.FACULTY: [
        "Show my advisees", "What am I teaching this term?", "Roster for CS 101",
        "Degree audit for S1004", "Grade distribution for my courses", "Create course plans for my advisees",
        "Show my advisees at academic risk",
    ],
    Role.ADMIN: [
        "List all students", "Enrollment summary for next term", "Show the audit log",
        "Enroll S1002 in MATH 210", "Grade distribution by course", "Graduation readiness report",
        "Academic risk and probation report",
    ],
}


class Coordinator:
    name = "coordinator"

    def __init__(self, model: ChatModel, router: Router, settings: Settings,
                 workflows: WorkflowManager | None = None, handoffs: HandoffQueue | None = None,
                 planner: ChatModel | None = None) -> None:
        self.model = model
        # Optional small model for routing only. Specialists keep using `model`.
        self.planner = planner
        self.router = router
        self.settings = settings
        self.workflows = workflows
        self.handoffs = handoffs

    def handle(self, user: User, message: str,
               history: list[dict[str, str]] | None = None, on_event=None) -> ChatResponse:
        if isinstance(self.model, ModelRouter):
            with self.model.request(message) as decision:
                return self._handle(user, message, history, on_event, decision)
        return self._handle(user, message, history, on_event, None)

    def _handle(self, user, message, history, on_event, decision):
        workflow_id = f"req-{uuid4().hex[:12]}"
        rc = RequestContext(user, workflow_id, on_event=on_event, original_message=message,
                            history=[{"role": m["role"], "content": m.get("content", "")[:2000]}
                                     for m in (history or [])[-HISTORY_TURNS:]
                                     if m.get("role") in {"user", "assistant"}])
        if self.workflows:
            self.workflows.start(workflow_id, self.name, {
                "user_id": user.user_id, "role": user.role.value, "message": message[:500],
            })
        trace_lock = threading.Lock()
        last_saved = [0.0]

        def record_event(event):
            if self.workflows:
                with trace_lock:
                    now = time.monotonic()
                    if now - last_saved[0] >= TRACE_SAVE_INTERVAL:
                        last_saved[0] = now
                        self.workflows.record_trace(workflow_id, [item.to_dict() for item in list(rc.trace)])
            if on_event:
                on_event(event)

        rc.on_event = record_event
        if decision:
            rc.record("model", "route", f"{decision.tier}: {decision.model} ({decision.reason})")
            decision.on_fallback = lambda reason: rc.record(
                "model", "fallback",
                reason if "offline model" in reason else f"{reason}; using {decision.model}", ok=False)
            # Once a write completed, stop on model failure rather than replaying
            # or inventing a later mutation with a different model.
            decision.can_fallback = lambda: not rc.mutation_results
        rc.record("coordinator", "start", "planning the request with the selected model")
        results: list[AgentResult] = []
        if _CAPABILITIES.match(message):
            examples = "\n".join(f"- {e}" for e in EXAMPLES[user.role][:4])
            text = ("Here is what you can do:\n\n" + "\n".join(f"- {c}" for c in CAPABILITIES[user.role])
                    + "\n\nTry for example:\n" + examples)
            rc.record("coordinator", "reply", "listed what this role can do")
            if self.workflows:
                self.workflows.finish(workflow_id, ExecutionState.COMPLETED,
                                      {"agents": [], "outcomes": [],
                                       "trace": [event.to_dict() for event in rc.trace]})
            return ChatResponse(workflow_id, text, results, rc.trace)
        question = self._missing_student_question(user, message, history or [])
        if question:
            rc.record("coordinator", "clarify", "asked which student the request is about")
            if self.workflows:
                self.workflows.finish(workflow_id, ExecutionState.COMPLETED,
                                      {"agents": [], "outcomes": [],
                                       "trace": [event.to_dict() for event in rc.trace]})
            return ChatResponse(workflow_id, question, results, rc.trace)
        try:
            reply = self._orchestrate(user, message, history or [], rc, results)
        except ModelUnavailable:
            logger.exception("Workflow %s: model unavailable", workflow_id)
            if self.workflows:
                self.workflows.fail(workflow_id, "language model unavailable")
            rc.record("coordinator", "model", "language model unavailable", ok=False)
            receipts = [value["message"] for value in rc.mutation_results.values()
                        if isinstance(value, dict) and value.get("message")]
            text = "The assistant is unavailable right now. Check your dashboard before retrying any change, or contact registrar@uniregai.edu."
            if receipts:
                text = "\n".join(receipts) + "\n\n" + text
            return ChatResponse(workflow_id, text, results, rc.trace)
        except Exception:
            logger.exception("Workflow %s failed", workflow_id)
            if self.workflows:
                self.workflows.fail(workflow_id, "unexpected error")
            receipts = [value["message"] for value in rc.mutation_results.values()
                        if isinstance(value, dict) and value.get("message")]
            text = "An error stopped this request. Check your dashboard before retrying a change. Registrar staff can review this workflow: " + workflow_id
            if receipts:
                text = "\n".join(receipts) + "\n\n" + text
            return ChatResponse(workflow_id, text, results, rc.trace)

        reply = without_apologies(reply)
        if rc.handoff_reason and self.handoffs:
            ticket = self.handoffs.create(rc, rc.handoff_reason, message, history or [])
            reply += f"\n\nStaff ticket **{ticket['id']}** is in the registrar dashboard queue."
            rc.record("handoff", "staff_queue", "saved staff ticket " + ticket["id"])
        if self.workflows:
            state = (ExecutionState.WAITING_FOR_HUMAN if rc.handoff_reason else
                     ExecutionState.PARTIAL if any(not r.ok for r in results) else
                     ExecutionState.COMPLETED)
            self.workflows.finish(workflow_id, state, {
                "agents": [r.agent for r in results],
                "outcomes": [r.ok for r in results],
                "trace": [event.to_dict() for event in rc.trace],
            })
        return ChatResponse(workflow_id, reply, results, rc.trace)

    def _orchestrate(self, user: User, message: str, history: list[dict[str, str]],
                     rc: RequestContext, results: list[AgentResult], allow_retry: bool = True,
                     use_planner: bool = True) -> str:
        model = self.planner if use_planner and self.planner is not None else self.model
        single_task = not _COMPOUND.search(message)
        examples = "\n".join(f"- {e}" for e in EXAMPLES[user.role])
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": PROMPT.format(examples=examples)
             + "\n\n" + session_context(rc, self.settings)},
            *history[-2 * HISTORY_TURNS:],
            {"role": "user", "content": message},
        ]
        tools = self.router.schemas()
        nudged = False
        for _ in range(self.settings.max_agent_steps):
            try:
                reply = model.chat(messages, tools)
            except ModelUnavailable:
                if model is self.model or results:
                    raise
                rc.record("model", "fallback", "coordinator routing model unavailable; "
                          "using the request model", ok=False)
                return self._orchestrate(user, message, history, rc, results,
                                         allow_retry=allow_retry, use_planner=False)
            except InvalidModelOutput:
                rc.record("coordinator", "model_retry", "requested a native agent call", ok=False)
                messages.append({"role": "user", "content":
                    "Use the provided native tools to delegate. Do not print function calls or JSON."})
                continue
            if not reply.tool_calls:
                if results:
                    rc.record("coordinator", "reply", "delivered specialist answers")
                    return self._fallback(results)
                if _GREETING.fullmatch(message.lower().strip()):
                    rc.record("coordinator", "reply", "answered greeting")
                    return reply.content or self._help(user)
                if not nudged:
                    # Ask once for delegation; registrar facts must come from tools.
                    nudged = True
                    messages.append({"role": "user", "content":
                        "If this is a registrar request, delegate it to a specialist using a "
                        "native tool call. If it is a general question that no specialist "
                        "handles, answer it directly."})
                    continue
                if model is not self.model:
                    break  # the routing model would not delegate; the request model takes over
                if (allow_retry and isinstance(self.model, ModelRouter)
                        and self.model.retry_with_basic("No native agent call produced")):
                    # A different model gets one chance to delegate first.
                    return self._orchestrate(user, message, history, rc, results,
                                             allow_retry=False, use_planner=False)
                routed = self._keyword_delegate(message, user, rc, results)
                if routed is not None:
                    return routed
                if reply.content and not looks_like_routing_text(reply.content, message):
                    # A general question no specialist covers: answer it.
                    rc.record("coordinator", "reply", "answered a general question directly")
                    return strip_echo(reply.content, message)
                return self._direct_answer(messages, user, rc)
            messages.append(reply.as_message())
            turn_start = len(results)
            calls = []
            for call in reply.tool_calls:
                if call.name == HANDOFF_TOOL and not self._staff_needed(message):
                    # Not what the user asked for: send the model back to the specialists.
                    rc.record("coordinator", "handoff_declined",
                              "no person, complaint or safety issue; routing to a specialist")
                    messages.append({"role": "tool", "tool_call_id": call.id, "content":
                        "Not handed off: the user did not ask for a person. Delegate to the "
                        "specialist that handles this (faculty lists and contacts: ask_scheduling; "
                        "student records: ask_records; policies and offices: ask_compliance)."})
                else:
                    calls.append(call)
            if not calls:
                continue
            for call, (result, content) in zip(calls, self._run_calls(calls, message, rc)):
                results.append(result)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
            # The final coordinator turn only decides whether more delegation is
            # needed; its text is discarded when specialists answered (see above).
            # For a single-task message whose specialists all succeeded, skip it.
            turn = results[turn_start:]
            if (single_task and turn and all(r.ok for r in turn)
                    and not rc.handoff_reason):
                rc.record("coordinator", "reply", "delivered specialist answers")
                return self._fallback(results)
        if not results and model is not self.model:
            # The small routing model did not delegate; let the request's own
            # model try before giving up. Nothing ran yet, so nothing repeats.
            rc.record("model", "fallback", "coordinator routing model made no agent call; "
                      "using the request model", ok=False)
            return self._orchestrate(user, message, history, rc, results,
                                     allow_retry=allow_retry, use_planner=False)
        # A smaller local model may not issue native agent calls. Retry with the
        # basic model only before any specialist was invoked, so no write repeats.
        if (allow_retry and not results and isinstance(self.model, ModelRouter)
                and self.model.retry_with_basic("No native agent call produced")):
            return self._orchestrate(user, message, history, rc, results, allow_retry=False,
                                     use_planner=False)
        rc.record("coordinator", "reply", "step limit reached; returning specialist answers",
                  ok=False)
        if results:
            rc.handoff_reason = "The coordinator reached its step limit."
            return self._fallback(results)
        routed = self._keyword_delegate(message, user, rc, results)
        if routed is not None:
            return routed
        return self._direct_answer(messages, user, rc)

    def _keyword_delegate(self, message: str, user: User, rc: RequestContext,
                          results: list[AgentResult]) -> str | None:
        """The model would not delegate: choose specialists by keyword instead.

        Each gets the user's own message; its tools and access checks are the
        same as for a model-chosen delegation. None when no topic matched.
        """
        if wants_a_person(message):
            rc.record("coordinator", "handoff", "connecting the user with staff")
            rc.handoff_reason = "User asked for a person"
            results.append(AgentResult(self.name, message, True, HANDOFF_MESSAGE))
            return HANDOFF_MESSAGE
        agents = [a for a in keyword_routes(message, user.role) if a in self.router.agents]
        if not agents and "compliance" in self.router.agents and self._knowledge_covers(message):
            # The published material covers this: answer from it, not from memory.
            agents = ["compliance"]
        if not agents:
            return None
        rc.record("coordinator", "keyword_route",
                  "model made no agent call; routed by keyword to " + ", ".join(agents), ok=False)
        calls = [ToolCall(f"keyword_{i}", f"ask_{agent}", {"request": message})
                 for i, agent in enumerate(agents)]
        for result, _ in self._run_calls(calls, message, rc):
            results.append(result)
        return self._fallback(results)

    @staticmethod
    def _staff_needed(message: str) -> bool:
        return wants_a_person(message) or bool(_NEEDS_STAFF.search(message))

    @staticmethod
    def _missing_student_question(user: User, message: str,
                                  history: list[dict[str, str]]) -> str | None:
        """Staff asking about one student without saying which: ask once, instead
        of letting specialists guess (or use the staff member's own ID)."""
        if user.role is Role.STUDENT or not _ONE_STUDENT.search(message) or _GROUP.search(message):
            return None
        recent = " ".join(m.get("content", "") for m in history[-4:] if m.get("role") == "user")
        if _STUDENT_ID.search(message) or _STUDENT_ID.search(recent):
            return None
        if user.role is Role.FACULTY and re.search(r"\b(?:my|I)\b", message):
            return None  # "my teaching schedule", "my advisees' ..." are about the faculty member
        if re.search(r"\b(?:enroll|register|drop|eligib\w*|take)\b", message, re.I):
            example = "Enroll S1003 in CS 320" if user.role is Role.ADMIN else "Can S1004 take CS 301?"
            return ("Yes, you can do that. Which student and which course? "
                    f"For example: **{example}**.")
        if re.search(r"\b(?:notify|notification|e-?mail|message)\b", message, re.I):
            return ("Which student, and what should the message say? For example: "
                    "**Notify S1004: please contact the Bursar's Office about your hold.**")
        scope = "any student (S1001–S1012)" if user.role is Role.ADMIN else "one of your advisees"
        return (f"Which student? You can look up {scope}. For example: "
                "**Show S1004's profile** or **Degree audit for S1004**.")

    def _knowledge_covers(self, message: str) -> bool:
        knowledge = getattr(self.router.agents["compliance"].tool_layer.env, "knowledge", None)
        try:
            return bool(knowledge and knowledge.covers(message))
        except Exception:  # noqa: BLE001 - a search problem must not stop the answer
            logger.debug("Knowledge check failed", exc_info=True)
            return False

    def _direct_answer(self, messages: list[dict[str, Any]], user: User, rc: RequestContext) -> str:
        """No specialist was used: generate an answer instead of giving up.

        No tools are offered, so nothing is read or changed; the model is told
        not to state record facts it has not looked up.
        """
        messages = messages + [{"role": "user", "content":
            "Answer the user's message directly now, helpfully and without apologizing. "
            "Do not state grades, GPA, schedules, seats, dates or fees you have not looked up; "
            "for those, tell the user exactly what to ask (for example 'What's my GPA?')."}]
        try:
            reply = self.model.chat(messages, None)
        except (InvalidModelOutput, ModelUnavailable):
            reply = None
        if (reply is not None and reply.content and not reply.tool_calls
                and not looks_like_routing_text(reply.content, rc.original_message)):
            rc.record("coordinator", "reply", "generated a direct answer")
            return strip_echo(reply.content, rc.original_message)
        rc.record("coordinator", "reply", "showed what the assistant can do", ok=False)
        return self._help(user)

    @staticmethod
    def _help(user: User) -> str:
        examples = "\n".join(f"- {e}" for e in EXAMPLES[user.role][:6])
        return ("Here is what I can do right away. Try one of these:\n\n" + examples +
                "\n\nFor anything else, say “talk to a person” and registrar staff will follow up.")

    def _run_calls(self, calls, message: str, rc: RequestContext) -> list[tuple[AgentResult, str]]:
        """Run one coordinator turn's agent calls; independent specialists run in parallel.

        Calls to different specialists run at the same time when the message asks
        for no change to records. Requests that change records keep the order the
        model gave, so "add MATH 210 then show my schedule" sees the new course.
        Several calls to the same specialist always run in order.
        """
        def run_one(call) -> tuple[AgentResult, str]:
            if parallel and call.name != HANDOFF_TOOL and isinstance(call.arguments, dict):
                others = [name.removeprefix("ask_") for name in agents if name != call.name]
                if others and isinstance(call.arguments.get("request"), str):
                    # Each specialist answers only its own part; inventing the
                    # rest is how small models make up schedules or grades.
                    call = ToolCall(call.id, call.name, {**call.arguments, "request":
                        call.arguments["request"] + f"\n\n{SCOPE_NOTE_START} "
                        f"The {', '.join(others)} specialist(s) answer the rest; do not mention it.)"})
            if call.name == HANDOFF_TOOL:
                rc.record("coordinator", "handoff", "connecting the user with staff")
                rc.handoff_reason = str((call.arguments or {}).get("reason") or "User requested staff")
                return AgentResult(self.name, message, True, HANDOFF_MESSAGE), HANDOFF_MESSAGE
            result = self.router.delegate(call.name, call.arguments, rc, track_workflow=track)
            # The scope note is an internal instruction: show the request without it.
            result.request = result.request.split(SCOPE_NOTE_START)[0].rstrip()
            return result, json.dumps({"agent": result.agent, "completed": result.ok,
                                       "answer": result.message})

        agents = list(dict.fromkeys(call.name for call in calls if call.name != HANDOFF_TOOL))
        parallel = len(agents) > 1 and not _WRITE.search(message)
        track = not parallel
        if not parallel:
            return [run_one(call) for call in calls]

        # Group by specialist (keeping each group's order), run groups concurrently.
        groups = [[(i, call) for i, call in enumerate(calls) if call.name == name] for name in agents]
        handoff_calls = [(i, call) for i, call in enumerate(calls) if call.name == HANDOFF_TOOL]
        names = "+".join(name.removeprefix("ask_") for name in agents)
        rc.record("coordinator", "parallel", f"running {len(agents)} specialists at once: {names}")
        self.router._handoff(rc, "coordinator", names, {"parallel": agents})
        outputs: dict[int, tuple[AgentResult, str]] = {}
        for group_output in run_parallel(
                lambda group: [(i, run_one(call)) for i, call in group], groups):
            outputs.update(group_output)
        for i, call in handoff_calls:
            outputs[i] = run_one(call)
        self.router._handoff(rc, names, "coordinator",
                             {"last_ok": all(result.ok for result, _ in outputs.values())})
        return [outputs[i] for i in range(len(calls))]

    @staticmethod
    def _fallback(results: list[AgentResult]) -> str:
        if results:
            return "\n\n".join(r.message for r in results)
        return "Ask me about grades, schedules, registration, degree progress or policies."
