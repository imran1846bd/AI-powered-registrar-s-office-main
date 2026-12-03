"""Application action audit logging.

The audit log is the official record of record changes and disclosures. It is
separate from technical logs and is stored as an add-only JSON Lines file
(data/audit.jsonl). This class deliberately has no edit or delete method:
corrections are new entries.
"""

from typing import Any

from registrar_agent.database.store import JsonStore, now
from registrar_agent.shared.models import User

AUDIT_LOG = "audit"


class AuditLog:
    """Append and read audit entries."""

    def __init__(self, store: JsonStore) -> None:
        self.store = store

    def record(
        self,
        *,
        actor: User,
        agent: str,
        tool: str,
        student_id: str | None,
        outcome: str,
        basis: str,
        detail: str,
        workflow_id: str | None = None,
    ) -> None:
        self.store.append(AUDIT_LOG, {
            "ts": now(),
            "workflow_id": workflow_id,
            "actor_id": actor.user_id,
            "actor_role": actor.role.value,
            "agent": agent,
            "tool": tool,
            "student_id": student_id,
            "outcome": outcome,
            "basis": basis,
            "detail": detail,
        })

    def recent(self, limit: int = 50, student_id: str | None = None) -> list[dict[str, Any]]:
        """Return entries newest first, optionally for one student."""
        entries = self.store.read_log(AUDIT_LOG)
        if student_id:
            entries = [e for e in entries if e["student_id"] == student_id]
        return entries[::-1][:limit]
