"""Application logging configuration."""

import logging

from registrar_agent.config.settings import load_settings


def configure_logging() -> None:
    """Configure standard-library logging from application settings."""
    settings = load_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
