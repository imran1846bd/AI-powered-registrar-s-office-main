"""Routing from the coordinator to specialist agents.

Each specialist is offered to the coordinator model as a tool named
ask_<agent>. Calling it hands the request to that agent, records the handoff
in the workflow, and returns the agent's answer to the coordinator.
"""

from typing import Any

from registrar_agent.agents.base import Agent
from registrar_agent.orchestration import AgentHandoff, WorkflowManager
from registrar_agent.shared.models import AgentResult, RequestContext

HANDOFF_TOOL = "handoff_to_person"
HANDOFF_MESSAGE = (
    "Your request can be reviewed by registrar staff. The Registrar's Office is in the Student Services "
    "Building, Room 110 (Mon–Fri, 9:00–5:00), at registrar@uniregai.edu, or 555-0100. "
    "Staff can look up this conversation by its workflow ID, so you won't need to repeat yourself."
)


class Router:
    def __init__(self, agents: dict[str, Agent], workflows: WorkflowManager | None = None) -> None:
        self.agents = agents
        self.workflows = workflows

    def schemas(self) -> list[dict[str, Any]]:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": f"ask_{agent.name}",
                    "description": f"{agent.title}. Handles: {agent.description}",
                    "parameters": {
                        "type": "object",
                        "properties": {"request": {
                            "type": "string",
                            "description": "A complete, self-contained request for this "
                                           "specialist, including any course codes, student "
                                           "IDs, terms, and email addresses the user gave.",
                        }},
                        "required": ["request"],
                    },
                },
            }
            for agent in self.agents.values()
        ]
        tools.append({
            "type": "function",
            "function": {
                "name": HANDOFF_TOOL,
                "description": "Connect the user with a human staff member. Use when they ask "
                               "for a person, are upset, raise a complaint, a safety concern, "
                               "or something no specialist handles.",
                "parameters": {"type": "object",
                               "properties": {"reason": {"type": "string"}},
                               "required": ["reason"]},
            },
        })
        return tools

    def delegate(self, tool_name: str, arguments: dict[str, Any] | None,
                 rc: RequestContext, track_workflow: bool = True) -> AgentResult:
        """Run one specialist. With track_workflow=False the caller records the
        workflow handoff itself (used when several specialists run in parallel)."""
        agent = self.agents.get(tool_name.removeprefix("ask_"))
        request = (arguments or {}).get("request") or ""
        request = request.strip() if isinstance(request, str) else ""
        if agent is None or not tool_name.startswith("ask_") or not request:
            rc.record("coordinator", tool_name, "invalid delegation", ok=False)
            return AgentResult("coordinator", request, False,
                               "Invalid delegation: call one of the ask_<agent> tools with a "
                               "'request'.")
        rc.record("coordinator", "delegate", f"→ {agent.title}")
        if track_workflow:
            self._handoff(rc, "coordinator", agent.name, {"last_request": request})
        result = agent.run(request, rc)
        # Failed/refused results are not shared as facts. This context belongs
        # only to the current request and the authenticated user.
        if result.ok and result.message.strip():
            rc.shared_agent_results.append(result)
        if track_workflow:
            self._handoff(rc, agent.name, "coordinator", {"last_ok": result.ok})
        return result

    def _handoff(self, rc: RequestContext, source: str, target: str, context: dict) -> None:
        if self.workflows and rc.workflow_id:
            self.workflows.handoff(rc.workflow_id, AgentHandoff(source, target, context))
