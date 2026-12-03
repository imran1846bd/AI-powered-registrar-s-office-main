"""Provision and export the local demo login sheet; never serve it over HTTP."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from registrar_agent.config.settings import load_settings
from registrar_agent.database.store import JsonStore
from registrar_agent.gateway.identity import UserDirectory

if __name__ == "__main__":
    source = UserDirectory(JsonStore(load_settings().data_dir)).ensure_credentials()
    if not source.exists():
        raise SystemExit("The original credential sheet is missing. Existing password hashes cannot be reversed.")
    destination = ROOT / "CREDENTIALS.md"
    destination.write_text(source.read_text())
    destination.chmod(0o600)
    print(f"Credential sheet saved to {destination}")
