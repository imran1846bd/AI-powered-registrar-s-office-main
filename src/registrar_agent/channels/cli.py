"""Command-line chatbot channel."""

from registrar_agent.shared.models import ChatResponse
from registrar_agent.system import RegistrarSystem


def format_response(response: ChatResponse, show_trace: bool = False) -> str:
    parts = [response.reply.replace("**", "")]
    if show_trace:
        parts.append("Specialists:\n" + "\n".join(
            f"  [{r.agent}{'' if r.ok else ' · not completed'}] asked: {r.request}"
            for r in response.agent_results) if response.agent_results else "Specialists: none")
        parts.append("Trace:\n" + "\n".join(
            f"  {'✓' if e.ok else '✗'} {e.layer}: {e.name} — {e.detail}" for e in response.trace))
    return "\n\n".join(parts)


def run_cli(system: RegistrarSystem, user_id: str, show_trace: bool = False) -> None:
    user = system.users.get(user_id)
    if user is None:
        raise SystemExit(f"Unknown user {user_id!r}. Try S1001, F2001, or A9001.")
    print(f"Signed in as {user.display_name} ({user.role.value}). You're chatting with an AI "
          f"assistant running on {system.settings.llm_model}. Type 'quit' to exit, "
          "'trace' to toggle traces.\n")
    history: list[dict[str, str]] = []
    while True:
        try:
            message = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if message.lower() in {"quit", "exit"}:
            return
        if message.lower() == "trace":
            show_trace = not show_trace
            print(f"Trace {'on' if show_trace else 'off'}.")
            continue
        if message:
            response = system.coordinator.handle(user, message, history)
            history += [{"role": "user", "content": message},
                        {"role": "assistant", "content": response.reply}]
            print("\n" + format_response(response, show_trace) + "\n")
