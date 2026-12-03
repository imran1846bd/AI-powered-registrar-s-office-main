"""Base interfaces for permission-checked tool connectors.

Language-model agents only *ask* to use tools. Every request goes through
ToolLayer.call, which checks the agent's allow-list, validates the arguments
the model produced, asks the access policy whether the signed-in user may
touch the record, runs the tool, and writes an audit entry for every change
and every disclosure to someone other than the student.
"""

import inspect
import json
import re
import types
from collections.abc import Callable
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, Union, get_args, get_origin

from registrar_agent.audit.logger import AuditLog
from registrar_agent.config.settings import Settings
from registrar_agent.database.store import JsonStore
from registrar_agent.shared.errors import AccessDenied, RegistrarError, ToolNotPermitted
from registrar_agent.shared.models import Decision, RequestContext, Role, User

Authorizer = Callable[[User, str, dict[str, Any]], Decision]
JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


class InvalidToolArguments(RegistrarError):
    """The model called a tool with missing or malformed arguments."""


@dataclass(frozen=True)
class ToolEnv:
    """What a tool function may use: the systems it connects to and settings."""

    store: JsonStore
    settings: Settings
    knowledge: Any = None


@dataclass(frozen=True)
class ToolSpec:
    """A tool's self-description, used for checks, traces, and the model's tool list."""

    name: str
    description: str
    func: Callable[..., Any]
    scope: str | None = None
    writes: bool = False
    external: bool = False
    arg_docs: dict[str, str] = field(default_factory=dict)

    def parameters(self) -> dict[str, tuple[type, bool]]:
        """Map each argument (after env) to (base type, required)."""
        params = {}
        for name, p in list(inspect.signature(self.func).parameters.items())[1:]:
            annotation = p.annotation
            if get_origin(annotation) in (Union, types.UnionType):
                annotation = next(a for a in get_args(annotation) if a is not type(None))
            params[name] = (annotation, p.default is inspect.Parameter.empty)
        return params

    def schema(self) -> dict[str, Any]:
        """The OpenAI-compatible function definition shown to the model."""
        properties, required = {}, []
        for name, (kind, is_required) in self.parameters().items():
            json_type = JSON_TYPES.get(kind, "string")
            properties[name] = {"type": json_type if is_required else [json_type, "null"]}
            if name in self.arg_docs:
                properties[name]["description"] = self.arg_docs[name]
            if is_required:
                required.append(name)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {"type": "object", "properties": properties,
                               "required": required, "additionalProperties": False},
            },
        }

    def coerce(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Validate and convert model-produced arguments to the declared types."""
        params = self.parameters()
        unknown = set(arguments) - set(params)
        if unknown:
            raise InvalidToolArguments(f"Unknown argument(s): {', '.join(sorted(unknown))}")
        clean = {}
        for name, (kind, is_required) in params.items():
            value = arguments.get(name)
            absent = value in (None, "") or (not is_required and isinstance(value, str)
                and value.strip().lower() in {"<nil>", "null", "none", "undefined"})
            if absent:
                if is_required:
                    raise InvalidToolArguments(f"Missing required argument {name!r}")
                continue
            try:
                if kind is str and not isinstance(value, str):
                    raise TypeError("expected text")
                if kind is int and (isinstance(value, bool) or isinstance(value, float)):
                    raise TypeError("expected integer")
                if kind is bool and not isinstance(value, bool):
                    raise TypeError("expected boolean")
                clean[name] = kind(value) if kind in JSON_TYPES else value
            except (TypeError, ValueError) as error:
                raise InvalidToolArguments(f"Argument {name!r} must be {kind.__name__}") from error
        return clean


def tool(
    name: str,
    description: str,
    *,
    scope: str | None = None,
    writes: bool = False,
    external: bool = False,
    args: dict[str, str] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a function as a tool. Its first argument is always a ToolEnv."""

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        func.tool_spec = ToolSpec(  # type: ignore[attr-defined]
            name, description, func, scope, writes, external, args or {})
        return func

    return decorate


class ToolLayer:
    """The single, permission-checked doorway between agents and systems."""

    def __init__(self, env: ToolEnv, audit: AuditLog, authorizer: Authorizer) -> None:
        self.env = env
        self.audit = audit
        self.authorizer = authorizer
        self._tools: dict[str, ToolSpec] = {}

    def register_module(self, module: ModuleType) -> None:
        for value in vars(module).values():
            spec = getattr(value, "tool_spec", None)
            if isinstance(spec, ToolSpec):
                self._tools[spec.name] = spec

    def spec(self, name: str) -> ToolSpec:
        return self._tools[name]

    def is_read_only(self, name: str) -> bool:
        """True for a known tool that changes nothing, so it is safe to run in parallel."""
        spec = self._tools.get(name)
        return spec is not None and not spec.writes

    def schemas(self, names: frozenset[str]) -> list[dict[str, Any]]:
        return [self._tools[name].schema() for name in sorted(names) if name in self._tools]

    def call(
        self,
        rc: RequestContext,
        agent: str,
        allowed: frozenset[str],
        name: str,
        **arguments: Any,
    ) -> Any:
        if name not in allowed or name not in self._tools:
            rc.record("tool", name, f"{agent} is not permitted to use this tool", ok=False)
            raise ToolNotPermitted(f"Agent {agent!r} may not use tool {name!r}")
        spec = self._tools[name]
        try:
            kwargs = spec.coerce(arguments)
        except InvalidToolArguments as error:
            rc.record("tool", name, f"rejected arguments: {error}", ok=False)
            raise
        if name == "run_degree_audit" and kwargs.get("program_code") and rc.original_message:
            aliases = {"BS-CS": r"\b(?:CS|computer science)\b", "BS-MATH": r"\bmath(?:ematics)?\b",
                       "BS-PHYS": r"\bphys(?:ics)?\b"}
            original = rc.original_message
            code = kwargs["program_code"].upper()
            named = re.search(aliases.get(code, re.escape(code)), original, re.I)
            comparison = re.search(r"what.?if|switch|compar|chang|major|program|would|যদি|বদল|পরিবর্তন", original, re.I)
            if not (named and comparison):
                kwargs.pop("program_code")
                rc.record("tool", name, "using the student's own program; no named what-if was requested")
        if rc.user.role is Role.FACULTY:
            if spec.scope == "analytics.grades":
                kwargs.setdefault("instructor_id", rc.user.user_id)
            elif spec.scope == "analytics.cohort":
                kwargs.setdefault("advisor_id", rc.user.user_id)
        student_id = kwargs.get("student_id")

        basis = "public information"
        if spec.scope:
            decision = self.authorizer(rc.user, spec.scope, kwargs)
            if not decision.allowed:
                rc.record("tool", name, f"access denied: {decision.basis}", ok=False)
                self._audit(rc, agent, spec, student_id, "denied", decision.basis)
                raise AccessDenied(decision.basis)
            basis = decision.basis

        mutation_key = json.dumps([name, kwargs], sort_keys=True)
        if spec.writes and mutation_key in rc.mutation_results:
            rc.record("tool", name, "reused the result of this workflow's completed write")
            return rc.mutation_results[mutation_key]
        # Persist authorization BEFORE a mutation. If storage is unavailable,
        # no enrollment, notification or transcript order may be performed.
        if spec.writes:
            self._audit(rc, agent, spec, student_id, "authorized", basis)
        try:
            result = spec.func(self.env, **kwargs)
        except RegistrarError as error:
            rc.record("tool", name, f"failed: {error}", ok=False)
            if spec.writes:
                self._audit(rc, agent, spec, student_id, "failed", basis, str(error))
            raise

        if spec.writes:
            rc.mutation_results[mutation_key] = result
        label = "external system" if spec.external else ("write" if spec.writes else "read")
        rc.record("tool", name, f"{label} ok ({basis})")
        if spec.writes or (student_id and student_id != rc.user.user_id) or (
                spec.scope in {"section.roster", "faculty.self", "admin.read", "analytics.grades", "analytics.cohort"}):
            self._audit(rc, agent, spec, student_id, "success", basis)
            disclosed = result.get("students", []) if isinstance(result, dict) else result
            if not student_id and isinstance(disclosed, list):
                for sid in sorted({row["student_id"] for row in disclosed
                                   if isinstance(row, dict) and row.get("student_id")}):
                    self._audit(rc, agent, spec, sid, "success", basis)
        return result

    def _audit(
        self,
        rc: RequestContext,
        agent: str,
        spec: ToolSpec,
        student_id: str | None,
        outcome: str,
        basis: str,
        detail: str = "",
    ) -> None:
        self.audit.record(
            actor=rc.user,
            agent=agent,
            tool=spec.name,
            student_id=student_id,
            outcome=outcome,
            basis=basis,
            detail=detail or spec.description,
            workflow_id=rc.workflow_id,
        )
