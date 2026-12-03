"""Requester identity verification.

Local password authentication for fictional university accounts. Identity comes
from a verified login session, never from a name or ID typed into chat.
"""

import hashlib
import hmac
import secrets
from pathlib import Path

from registrar_agent.database.store import JsonStore
from registrar_agent.shared.models import Role, User


class UserDirectory:
    """Look up the accounts that can sign in to the portal."""

    def __init__(self, store: JsonStore) -> None:
        self.store = store

    def get(self, user_id: str) -> User | None:
        row = self.store.get("users", user_id)
        return User(row["id"], Role(row["role"]), row["display_name"]) if row else None

    def set_password(self, user_id: str, password: str) -> None:
        if self.get(user_id) is None:
            raise ValueError("Unknown account")
        salt = secrets.token_hex(16)
        iterations = 600_000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
        self.store.put("auth", user_id, {"user_id": user_id, "salt": salt,
                                        "iterations": iterations, "password_hash": digest.hex()})

    def authenticate(self, username: str, password: str) -> User | None:
        user_id = username.strip().upper()
        row = self.store.get("auth", user_id)
        # Perform the same expensive operation for an unknown account.
        salt = bytes.fromhex(row["salt"]) if row else bytes(16)
        iterations = row["iterations"] if row else 600_000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()
        if not row or not hmac.compare_digest(digest, row["password_hash"]):
            return None
        return self.get(user_id)

    def ensure_credentials(self) -> Path:
        """Provision local demo passwords once; restarting preserves credentials."""
        destination = self.store.root / "demo-credentials.md"
        with self.store.lock("auth_provision"):
            accounts = self.sign_in_options()
            missing = [account for account in accounts if self.store.get("auth", account["id"]) is None]
            if not missing:
                return destination
            lines = []
            if destination.exists():
                lines = destination.read_text().splitlines()
            else:
                lines = ["# UniRegAI demo credentials", "", "Sign in at http://127.0.0.1:8000/ using the username and password below.",
                         "These are local fictional accounts. Keep this file private. Roles are assigned by the server; there is no role selector.",
                         "Passwords remain the same across restarts. Resetting all demo data keeps these login accounts unless auth files are removed.",
                         "", "| Role | Name | Username | Password |", "| --- | --- | --- | --- |"]
            for account in missing:
                password = secrets.token_urlsafe(15)
                self.set_password(account["id"], password)
                lines.append(f"| {account['role']} | {account['display_name']} | {account['id']} | {password} |")
            destination.write_text("\n".join(lines) + "\n")
            destination.chmod(0o600)
        return destination

    def sign_in_options(self) -> list[dict[str, str]]:
        """Accounts for the simulated SSO screen, with directory-level descriptions."""
        programs = {p["code"]: p["name"] for p in self.store.all("programs")}
        departments = {d["code"]: d["name"] for d in self.store.all("departments")}
        students = {s["id"]: s for s in self.store.all("students")}
        faculty = {f["id"]: f for f in self.store.all("faculty")}
        options = []
        for user in self.store.all("users"):
            if user["id"] in students:
                subtitle = programs[students[user["id"]]["program"]]
            elif user["id"] in faculty:
                f = faculty[user["id"]]
                subtitle = f"{f['title']}, {departments[f['dept']]}"
            else:
                subtitle = "Office of the Registrar"
            options.append({"id": user["id"], "role": user["role"],
                            "display_name": user["display_name"], "subtitle": subtitle})
        return sorted(options, key=lambda o: o["id"])
