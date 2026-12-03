"""A real staff queue, backed by the same simulated JSON storage as the SIS."""
from uuid import uuid4
from registrar_agent.database.store import JsonStore, now
from registrar_agent.shared.errors import AccessDenied, ValidationFailed
from registrar_agent.shared.models import RequestContext, Role, User


class HandoffQueue:
    def __init__(self, store: JsonStore):
        self.store = store

    def create(self, rc: RequestContext, reason: str, message: str, history: list[dict]) -> dict:
        ticket = {
            "id": "help-" + uuid4().hex[:12], "workflow_id": rc.workflow_id,
            "user_id": rc.user.user_id, "team": "registrar", "state": "open",
            "reason": reason, "request": message, "conversation": history[-12:],
            "trace": [event.to_dict() for event in rc.trace], "created_at": now(),
        }
        self.store.put("handoffs", ticket["id"], ticket)
        return ticket

    def recent(self, user: User) -> list[dict]:
        if user.role is not Role.ADMIN:
            raise AccessDenied("Only registrar staff may read the staff queue.")
        return sorted(self.store.all("handoffs"), key=lambda t: t["created_at"], reverse=True)

    def resolve(self, user: User, ticket_id: str, note: str) -> dict:
        if user.role is not Role.ADMIN:
            raise AccessDenied("Only registrar staff may resolve a ticket.")
        if not note.strip():
            raise ValidationFailed("Enter the outcome before resolving a ticket.")
        with self.store.lock("handoffs"):
            ticket = self.store.get("handoffs", ticket_id)
            if ticket is None or ticket["state"] != "open":
                raise ValidationFailed("This ticket does not exist or is already resolved.")
            self.store.append("audit", {"ts": now(), "actor_id": user.user_id,
                "actor_role": user.role.value, "agent": "staff", "tool": "resolve_handoff",
                "student_id": ticket["user_id"], "workflow_id": ticket["workflow_id"],
                "outcome": "authorized", "basis": "registrar staff", "detail": "Resolve staff ticket"})
            ticket.update(state="resolved", resolved_by=user.user_id, resolved_at=now(), note=note)
            self.store.put("handoffs", ticket_id, ticket)
            workflow = self.store.get("workflows", ticket["workflow_id"]) if ticket["workflow_id"] else None
            if workflow and workflow["state"] == "waiting_for_human":
                workflow["state"] = "completed"
                workflow["updated_at"] = now()
                workflow["context"]["staff_resolution"] = {"ticket_id": ticket_id, "resolved_by": user.user_id, "note": note}
                self.store.put("workflows", ticket["workflow_id"], workflow)
        return ticket
