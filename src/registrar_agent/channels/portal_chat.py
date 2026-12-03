"""Portal chat request channel: the web portal, dashboard, and chat API.

Identity comes from the (simulated) single sign-on session cookie, never from
anything typed into the chat. Chat messages and dashboard buttons go to the
language-model coordinator. Dashboard panels are read directly through the
tool layer (same access checks and audit), so they load instantly and
deterministically without a model call.
"""

import secrets
import json
from queue import Queue, Empty
from threading import Lock, Thread
from time import monotonic
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Cookie, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from registrar_agent.coordinator.coordinator import EXAMPLES
from registrar_agent.shared.errors import RegistrarError
from registrar_agent.shared.models import RequestContext, Role, User
from registrar_agent.system import RegistrarSystem

STATIC_DIR = Path(__file__).parent / "static"
SESSION_COOKIE = "uniregai_session"
DASHBOARD_TOOLS = frozenset({
    "get_student_profile", "get_student_schedule", "run_degree_audit", "recommend_courses",
    "list_sections", "list_advisees", "enrollment_summary", "list_students", "read_audit_log",
    "list_notifications", "list_terms", "get_grade_statistics", "get_graduation_report",
    "get_academic_risk_report", "get_advising_plan", "get_advisor_report", "list_programs",
})


@dataclass
class Session:
    user_id: str
    expires_at: float = field(default_factory=lambda: monotonic() + 8 * 60 * 60)
    history: list[dict[str, str]] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class ResolveRequest(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def create_app(system: RegistrarSystem) -> FastAPI:
    app = FastAPI(title="UniRegAI Registrar Portal")
    sessions: dict[str, Session] = {}
    settings = system.settings
    system.users.ensure_credentials()
    login_failures: dict[str, list[float]] = {}
    login_lock = Lock()

    def session_for(token: str | None) -> tuple[Session, User]:
        session = sessions.get(token or "")
        user = system.users.get(session.user_id) if session else None
        if session is None or user is None or session.expires_at <= monotonic():
            if token:
                sessions.pop(token, None)
            raise HTTPException(401, "Please sign in.")
        return session, user

    def panel(rc: RequestContext, tool_name: str, **kwargs: Any) -> Any:
        try:
            return system.tools.call(rc, "portal", DASHBOARD_TOOLS, tool_name, **kwargs)
        except RegistrarError as error:
            return {"error": str(error)}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.post("/api/login")
    def login(body: LoginRequest, response: Response, request: Request,
              uniregai_session: str | None = Cookie(None)) -> dict[str, str]:
        address = request.client.host if request.client else "unknown"
        with login_lock:
            failed = [stamp for stamp in login_failures.get(address, []) if stamp > monotonic() - 60]
            if len(failed) >= 10:
                raise HTTPException(429, "Too many sign-in attempts. Try again in one minute.")
            user = system.users.authenticate(body.username, body.password)
            if user is None:
                login_failures[address] = failed + [monotonic()]
                raise HTTPException(401, "Incorrect username or password.")
            login_failures.pop(address, None)
        # A successful login replaces the previous session, rather than retaining it.
        sessions.pop(uniregai_session or "", None)
        token = secrets.token_urlsafe(32)
        sessions[token] = Session(user.user_id)
        response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https", max_age=8 * 60 * 60)
        response.headers["Cache-Control"] = "no-store"
        return {"user_id": user.user_id}

    @app.post("/api/logout")
    def logout(response: Response, uniregai_session: str | None = Cookie(None)) -> dict:
        sessions.pop(uniregai_session or "", None)
        response.delete_cookie(SESSION_COOKIE)
        return {}

    @app.get("/api/me")
    def me(uniregai_session: str | None = Cookie(None)) -> dict[str, Any]:
        _, user = session_for(uniregai_session)
        return {
            "user_id": user.user_id,
            "role": user.role.value,
            "name": user.display_name,
            "examples": EXAMPLES[user.role],
            "model": settings.llm_model,
            "current_term": settings.current_term,
            "registration_term": settings.registration_term,
        }

    @app.get("/api/chat/history")
    def chat_history(response: Response, uniregai_session: str | None = Cookie(None)) -> dict:
        """Restore the active session's visible chat, without exposing other sessions."""
        session, _ = session_for(uniregai_session)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A request is already running in this conversation.")
        try:
            response.headers["Cache-Control"] = "no-store"
            return {"messages": list(session.history)}
        finally:
            session.lock.release()

    @app.post("/api/chat/reset")
    def reset_chat(uniregai_session: str | None = Cookie(None)) -> dict[str, str]:
        """Start a fresh conversation without deleting saved workflow records."""
        session, _ = session_for(uniregai_session)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A request is already running in this conversation.")
        try:
            session.history.clear()
            return {"status": "ok"}
        finally:
            session.lock.release()

    @app.post("/api/chat")
    def chat(body: ChatRequest, uniregai_session: str | None = Cookie(None)) -> dict[str, Any]:
        session, user = session_for(uniregai_session)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A request is already running in this conversation.")
        try:
            response = system.coordinator.handle(user, body.message, session.history)
            session.history += [{"role": "user", "content": body.message},
                                {"role": "assistant", "content": response.reply}]
            session.history[:] = session.history[-24:]
            return response.to_dict()
        finally:
            session.lock.release()

    @app.post("/api/chat/stream")
    def stream_chat(body: ChatRequest, uniregai_session: str | None = Cookie(None)):
        session, user = session_for(uniregai_session)
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A request is already running in this conversation.")
        events: Queue = Queue()

        def run():
            try:
                response = system.coordinator.handle(
                    user, body.message, session.history,
                    on_event=lambda event: events.put(("trace", event)))
                session.history += [{"role": "user", "content": body.message},
                                    {"role": "assistant", "content": response.reply}]
                session.history[:] = session.history[-24:]
                events.put(("result", response.to_dict()))
            except Exception:
                events.put(("error", {"message": "The request failed. Please contact the registrar."}))
            finally:
                session.lock.release()
                events.put(None)

        Thread(target=run, daemon=True).start()

        def generate():
            # The worker finishes/persists even if a browser disconnects during a write.
            while True:
                try:
                    item = events.get(timeout=10)
                except Empty:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                kind, data = item
                yield f"event: {kind}\ndata: {json.dumps(data)}\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/handoffs/{ticket_id}/resolve")
    def resolve_handoff(ticket_id: str, body: ResolveRequest,
                        uniregai_session: str | None = Cookie(None)):
        _, user = session_for(uniregai_session)
        try:
            return system.handoffs.resolve(user, ticket_id, body.note)
        except RegistrarError as error:
            raise HTTPException(403 if user.role is not Role.ADMIN else 400, str(error)) from error

    @app.get("/api/workflows/{workflow_id}")
    def workflow_detail(workflow_id: str, uniregai_session: str | None = Cookie(None)):
        _, user = session_for(uniregai_session)
        try:
            workflow = system.workflows.get(workflow_id)
        except KeyError:
            raise HTTPException(404, "Workflow not found.")
        if user.role is not Role.ADMIN and workflow.context.get("user_id") != user.user_id:
            raise HTTPException(403, "This workflow belongs to another user.")
        return {"id": workflow.workflow_id, "state": workflow.state.value,
                "trace": workflow.context.get("trace", []), "error": workflow.error}

    @app.get("/api/analytics/{report}")
    def analytics_report(report: str, term: str | None = Query(None, max_length=20),
                         dept: str | None = Query(None, max_length=10),
                         course_code: str | None = Query(None, max_length=30),
                         program_code: str | None = Query(None, max_length=30),
                         uniregai_session: str | None = Cookie(None)):
        _, user = session_for(uniregai_session)
        if user.role is Role.STUDENT:
            raise HTTPException(403, "Academic cohort analytics are restricted to faculty and registrar staff.")
        names = {"grades": "get_grade_statistics", "graduation": "get_graduation_report",
                 "risk": "get_academic_risk_report", "advising": "get_advisor_report"}
        if report not in names:
            raise HTTPException(404, "Unknown report.")
        arguments = {"term": term} if term else {}
        if report == "grades":
            arguments.update({key: value for key, value in {"dept": dept, "course_code": course_code}.items() if value})
        elif program_code:
            arguments["program_code"] = program_code
        result = panel(RequestContext(user), names[report], **arguments)
        if isinstance(result, dict) and result.get("error"):
            raise HTTPException(400, result["error"])
        return result

    @app.get("/api/dashboard")
    def dashboard(uniregai_session: str | None = Cookie(None)) -> dict[str, Any]:
        _, user = session_for(uniregai_session)
        rc = RequestContext(user)
        terms = {t["code"]: t["name"] for t in panel(rc, "list_terms")}
        current, upcoming = settings.current_term, settings.registration_term
        data: dict[str, Any] = {"terms": {"current": {"code": current, "name": terms[current]},
                                          "next": {"code": upcoming, "name": terms[upcoming]}}}
        if user.role is Role.STUDENT:
            sid = user.user_id
            data |= {
                "profile": panel(rc, "get_student_profile", student_id=sid),
                "current_schedule": panel(rc, "get_student_schedule", student_id=sid,
                                          term=current),
                "next_schedule": panel(rc, "get_student_schedule", student_id=sid, term=upcoming),
                "audit": panel(rc, "run_degree_audit", student_id=sid),
                "recommendations": panel(rc, "recommend_courses", student_id=sid, term=upcoming),
                "advising_plan": panel(rc, "get_advising_plan", student_id=sid, term=upcoming),
            }
        elif user.role is Role.FACULTY:
            data |= {
                "teaching_current": panel(rc, "list_sections", term=current,
                                          instructor_id=user.user_id),
                "teaching_next": panel(rc, "list_sections", term=upcoming,
                                       instructor_id=user.user_id),
                "advisees": panel(rc, "list_advisees", faculty_id=user.user_id),
            }
        else:
            data |= {
                "handoffs": system.handoffs.recent(user),
                "enrollment": panel(rc, "enrollment_summary", term=upcoming),
                "students": panel(rc, "list_students"),
                "audit_log": panel(rc, "read_audit_log", limit=15),
                "notifications": panel(rc, "list_notifications", limit=10),
                "workflows": [
                    {
                        "id": w.workflow_id,
                        "state": w.state.value,
                        "updated_at": w.updated_at.isoformat(timespec="seconds"),
                        "user_id": w.context.get("user_id"),
                        "message": w.context.get("message"),
                        "agents": w.context.get("agents", []),
                        "outcomes": w.context.get("outcomes", []),
                    }
                    for w in system.workflows.recent("req-", limit=12)
                ],
            }
        if user.role is not Role.STUDENT:
            data["analytics"] = {
                "grades": panel(rc, "get_grade_statistics"),
                "graduation": panel(rc, "get_graduation_report", term=current),
                "risk": panel(rc, "get_academic_risk_report", term=current),
                "advising": panel(rc, "get_advisor_report", term=upcoming) if user.role is Role.FACULTY else None,
            }
            data["report_filters"] = {
                "terms": [{"code": code, "name": name} for code, name in terms.items()],
                "programs": panel(rc, "list_programs"),
            }
        return data

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
