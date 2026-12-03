"""Application entry point."""

import argparse
import logging

from registrar_agent.config.logging import configure_logging
from registrar_agent.config.settings import load_settings

logger = logging.getLogger(__name__)


def main() -> None:
    """Configure the application and start the requested channel."""
    parser = argparse.ArgumentParser(prog="registrar-agent", description="UniRegAI registrar")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="Run the web portal and dashboard (default)")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    chat = commands.add_parser("chat", help="Chat in the terminal as a given user")
    chat.add_argument("--user", default="S1001", help="Account ID, e.g. S1001, F2001, A9001")
    chat.add_argument("--trace", action="store_true", help="Show agent and tool traces")
    commands.add_parser("seed", help="Reset the data folder to fresh simulated records")
    args = parser.parse_args()

    configure_logging()
    settings = load_settings()

    if args.command == "seed":
        from registrar_agent.database.seed import seed_database

        seed_database(settings.data_dir)
        logger.info("Seeded simulated records into %s", settings.data_dir)
        return

    from registrar_agent.shared.errors import ModelUnavailable
    from registrar_agent.system import build_system

    system = build_system(settings)
    try:
        system.model.check()
        if system.coordinator.planner is not None:
            system.coordinator.planner.check()
    except ModelUnavailable as error:
        raise SystemExit(f"Language model not ready: {error}") from error
    logger.info("Agents running on %s at %s", settings.llm_model, settings.llm_base_url)
    _warm_up(system)
    if args.command == "chat":
        from registrar_agent.channels.cli import run_cli

        run_cli(system, args.user.upper(), args.trace)
        return

    import uvicorn

    from registrar_agent.channels.portal_chat import create_app

    host = getattr(args, "host", None) or settings.host
    port = getattr(args, "port", None) or settings.port
    logger.info("Portal running at http://%s:%d", host, port)
    uvicorn.run(create_app(system), host=host, port=port, log_level="warning")


def _warm_up(system) -> None:
    """Load the models and policy embeddings in the background, so the first
    chat message does not wait for them to load from disk."""
    import threading

    def run() -> None:
        try:
            system.knowledge.search("registration deadline")  # builds the embedding cache
        except Exception:  # noqa: BLE001 - warm-up is best effort
            logger.debug("Knowledge warm-up skipped", exc_info=True)
        model = system.model
        clients = [getattr(model, name) for name in ("basic", "advanced", "math", "offline")
                   if getattr(model, name, None) is not None] or [model]
        if system.coordinator.planner is not None:
            clients.append(system.coordinator.planner)
        from registrar_agent.llm import OllamaModel

        loaded: set[str] = set()
        for client in clients:
            name = getattr(client, "model", None)
            if not isinstance(client, OllamaModel) or name in loaded:
                # Only local models need loading (a hosted call costs money), once per name.
                continue
            loaded.add(name)
            try:
                client.chat([{"role": "user", "content": "Reply with OK."}])
            except Exception:  # noqa: BLE001
                logger.debug("Model warm-up skipped for %s", name, exc_info=True)
        logger.info("Models warmed up")

    threading.Thread(target=run, name="warm-up", daemon=True).start()


if __name__ == "__main__":
    main()
