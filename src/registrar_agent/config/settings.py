"""Environment-backed application settings."""

import os
from dataclasses import dataclass
from pathlib import Path

# src/registrar_agent/config/settings.py -> repository root
PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Settings:
    """Settings read from process environment variables."""

    app_env: str
    log_level: str
    data_dir: Path
    knowledge_base_dir: Path
    current_term: str
    registration_term: str
    max_credits: int
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_reasoning_effort: str
    llm_timeout: float
    max_agent_steps: int
    host: str
    port: int
    llm_num_ctx: int = 8192
    llm_num_predict: int = 1024
    llm_advanced_model: str = "qwen3:8b"
    llm_math_model: str = "qwen3:8b"
    # Thinking setting for the math tier only; other tiers use llm_reasoning_effort.
    llm_math_reasoning_effort: str = "medium"
    # Optional small, non-thinking model used only for the coordinator's routing
    # decisions. Empty means the coordinator uses the per-request model router.
    llm_coordinator_model: str = ""
    rag_embedding_model: str = "nomic-embed-text"
    rag_hybrid_enabled: bool = True
    # "auto", "responses" or "chat"; see llm.create_model.
    llm_api_style: str = "auto"
    # Local model used only when the hosted models are down (empty: none).
    llm_fallback_model: str = ""
    llm_fallback_base_url: str = "http://localhost:11434/v1"
    # Per-attempt timeout for hosted APIs (one retry follows a timeout).
    llm_api_timeout: float = 45.0
    # Optional provider per tier, so a tier can use a hosted API while the
    # others stay local. Empty means the same as LLM_BASE_URL / LLM_API_KEY.
    llm_advanced_base_url: str = ""
    llm_advanced_api_key: str = ""
    llm_advanced_reasoning_effort: str = ""
    llm_math_base_url: str = ""
    llm_math_api_key: str = ""


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=VALUE lines from a .env file without overriding the environment."""
    env_file = Path(path)
    if not env_file.is_file():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _path(name: str, default: str) -> Path:
    """Resolve a path setting; defaults are relative to the project root."""
    value = os.getenv(name)
    return Path(value) if value else PROJECT_ROOT / default


def load_settings() -> Settings:
    """Load settings from environment variables."""
    load_dotenv()
    load_dotenv(PROJECT_ROOT / ".env")
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        data_dir=_path("DATA_DIR", "data"),
        knowledge_base_dir=_path("KNOWLEDGE_BASE_DIR", "knowledge_base"),
        current_term=os.getenv("CURRENT_TERM", "FA2026"),
        registration_term=os.getenv("REGISTRATION_TERM", "SP2027"),
        max_credits=int(os.getenv("MAX_CREDITS", "18")),
        llm_base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
        llm_model=os.getenv("LLM_MODEL", "qwen3:8b"),
        llm_api_key=os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY", ""),
        llm_reasoning_effort=os.getenv("LLM_REASONING_EFFORT", "medium"),
        llm_timeout=float(os.getenv("LLM_TIMEOUT", "120")),
        max_agent_steps=int(os.getenv("MAX_AGENT_STEPS", "8")),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        llm_num_ctx=int(os.getenv("LLM_NUM_CTX", "8192")),
        llm_num_predict=int(os.getenv("LLM_NUM_PREDICT", "1024")),
        llm_advanced_model=os.getenv("LLM_ADVANCED_MODEL", "qwen3:8b"),
        llm_math_model=os.getenv("LLM_MATH_MODEL", "qwen3:8b"),
        llm_math_reasoning_effort=os.getenv(
            "LLM_MATH_REASONING_EFFORT", os.getenv("LLM_REASONING_EFFORT", "medium")),
        llm_coordinator_model=os.getenv("LLM_COORDINATOR_MODEL", ""),
        rag_embedding_model=os.getenv("RAG_EMBEDDING_MODEL", "nomic-embed-text"),
        rag_hybrid_enabled=os.getenv("RAG_HYBRID_ENABLED", "true").lower() in {"1", "true", "yes"},
        llm_api_style=os.getenv("LLM_API_STYLE", "auto"),
        llm_api_timeout=float(os.getenv("LLM_API_TIMEOUT", "45")),
        llm_fallback_model=os.getenv("LLM_FALLBACK_MODEL", ""),
        llm_fallback_base_url=os.getenv("LLM_FALLBACK_BASE_URL", "http://localhost:11434/v1"),
        llm_advanced_base_url=os.getenv("LLM_ADVANCED_BASE_URL", ""),
        llm_advanced_api_key=os.getenv("LLM_ADVANCED_API_KEY", ""),
        llm_advanced_reasoning_effort=os.getenv("LLM_ADVANCED_REASONING_EFFORT", ""),
        llm_math_base_url=os.getenv("LLM_MATH_BASE_URL", ""),
        llm_math_api_key=os.getenv("LLM_MATH_API_KEY", ""),
    )
