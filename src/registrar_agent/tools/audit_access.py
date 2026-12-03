"""Audit log access for compliance reviews and students' right to inspect."""

from typing import Any

from registrar_agent.audit.logger import AuditLog
from registrar_agent.tools.base import ToolEnv, tool


@tool("read_audit_log", "Recent audit entries across all students.", scope="admin.read")
def read_audit_log(env: ToolEnv, limit: int = 50) -> list[dict[str, Any]]:
    return AuditLog(env.store).recent(limit)


@tool("student_disclosure_history",
      "Who has accessed or changed this student's records (FERPA right to inspect).",
      scope="student.read")
def student_disclosure_history(env: ToolEnv, student_id: str) -> list[dict[str, Any]]:
    return AuditLog(env.store).recent(100, student_id=student_id)
