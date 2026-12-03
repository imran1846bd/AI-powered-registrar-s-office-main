"""Email client connector: the simulated external notification service.

"Sending" an email appends it to data/notifications.jsonl.
"""

from typing import Any

from registrar_agent.database.store import now
from registrar_agent.tools.base import ToolEnv, tool
from registrar_agent.tools.student_system import STUDENT_ID_DOC, get_student


@tool("notify_student", "Email the student a confirmation at their address on record.",
      scope="student.register", writes=True, external=True,
      args={"student_id": STUDENT_ID_DOC, "subject": "Short subject line",
            "body": "Plain-text message"})
def notify_student(env: ToolEnv, student_id: str, subject: str, body: str) -> dict[str, Any]:
    address = get_student(env.store, student_id)["email"]
    env.store.append("notifications", {"created_at": now(), "to_address": address,
                                       "subject": subject, "body": body})
    return {"sent_to": address, "message": f"A notification was queued for {address}."}


@tool("list_notifications", "Recent messages sent through the notification service.",
      scope="admin.read")
def list_notifications(env: ToolEnv, limit: int = 20) -> list[dict[str, Any]]:
    return env.store.read_log("notifications")[::-1][:limit]
