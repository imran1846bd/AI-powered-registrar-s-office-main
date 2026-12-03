"""Start the local portal without depending on editable-install filesystem flags.

    python scripts/start.py serve           # models from .env (API, with local fallback)
    python scripts/start.py serve --local   # local Ollama only, no API calls
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

LOCAL_MODEL = os.environ.get("LOCAL_MODEL", "qwen3:1.7b")
LOCAL_URL = "http://localhost:11434/v1"

if "--local" in sys.argv:
    sys.argv.remove("--local")
    # Environment variables take precedence over .env, so every tier uses Ollama
    # and no request (or key) goes to the hosted API.
    os.environ.update({
        "LLM_BASE_URL": LOCAL_URL, "LLM_MODEL": LOCAL_MODEL,
        "LLM_ADVANCED_BASE_URL": LOCAL_URL, "LLM_ADVANCED_MODEL": LOCAL_MODEL,
        "LLM_MATH_BASE_URL": LOCAL_URL, "LLM_MATH_MODEL": LOCAL_MODEL,
        "LLM_REASONING_EFFORT": "none", "LLM_ADVANCED_REASONING_EFFORT": "none",
        "LLM_MATH_REASONING_EFFORT": "none", "LLM_FALLBACK_MODEL": "",
        "OPENAI_API_KEY": "", "LLM_API_KEY": "", "LLM_ADVANCED_API_KEY": "", "LLM_MATH_API_KEY": "",
    })
    print(f"Local mode: every request uses {LOCAL_MODEL} on Ollama (no API).", flush=True)

from registrar_agent.main import main  # noqa: E402

if __name__ == "__main__":
    main()
