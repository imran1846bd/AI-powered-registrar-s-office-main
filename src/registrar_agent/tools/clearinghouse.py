"""Clearinghouse connector: the simulated external transcript delivery service.

"Sending" an order appends it to data/transcript_orders.jsonl.
"""

import re

from typing import Any

from registrar_agent.database.store import now
from registrar_agent.shared.errors import ValidationFailed
from registrar_agent.tools.base import ToolEnv, tool
from registrar_agent.tools.student_system import STUDENT_ID_DOC, get_student


@tool("order_official_transcript",
      "Send an official transcript ($10) through the external transcript service. Only use "
      "when the student clearly asked; confirm the recipient email first.",
      scope="student.transcript", writes=True, external=True,
      args={"student_id": STUDENT_ID_DOC, "recipient": "Recipient email address"})
def order_official_transcript(env: ToolEnv, student_id: str, recipient: str) -> dict[str, Any]:
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", recipient) or len(recipient) > 254:
        raise ValidationFailed("Provide a valid recipient email address before ordering a transcript.")
    holds = [h["kind"] for h in get_student(env.store, student_id)["holds"]
             if h["blocks_transcripts"]]
    if holds:
        raise ValidationFailed(
            f"A {', '.join(holds)} hold blocks official transcripts until it is resolved."
        )
    number = env.store.append("transcript_orders", {
        "created_at": now(), "student_id": student_id, "recipient": recipient,
        "status": "queued",
    })
    return {"order_id": f"TR-{number:05d}", "recipient": recipient, "status": "queued",
            "message": f"Transcript order TR-{number:05d} was queued for {recipient}. The fee is $10 (simulated)."}
