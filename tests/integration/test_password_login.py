"""Verify password login and removal of the old account-selection bypass."""
from fastapi.testclient import TestClient
from conftest import login_as
from registrar_agent.channels.portal_chat import create_app
from registrar_agent.gateway.identity import UserDirectory


def test_password_required_and_account_directory_not_public(system):
    client = TestClient(create_app(system))
    assert client.get("/api/users").status_code == 404
    assert client.get("/CREDENTIALS.md").status_code == 404
    assert client.get("/data/demo-credentials.md").status_code == 404
    assert client.post("/api/login", json={"user_id": "A9001"}).status_code == 422
    response = client.post("/api/login", json={"username": "S1001", "password": "wrong"})
    unknown = client.post("/api/login", json={"username": "UNKNOWN", "password": "wrong"})
    assert response.status_code == unknown.status_code == 401
    assert response.json() == unknown.json()
    assert client.get("/api/dashboard").status_code == 401


def test_credential_sheet_hashes_and_restart_stability(system):
    source = system.users.ensure_credentials()
    original = source.read_text()
    row = next(line for line in original.splitlines() if "| S1001 |" in line)
    password = row.split("|")[4].strip()
    assert system.users.authenticate("s1001", password).user_id == "S1001"
    stored = system.store.get("auth", "S1001")
    assert password not in str(stored) and stored["iterations"] == 600_000
    assert "password_hash" in stored and "salt" in stored
    restarted = UserDirectory(system.store)
    restarted.ensure_credentials()
    assert source.read_text() == original
    assert restarted.authenticate("S1001", password).user_id == "S1001"
    assert source.stat().st_mode & 0o777 == 0o600


def test_authenticated_roles_and_cookie_rotation(system):
    client = TestClient(create_app(system))
    response = login_as(client, system, "S1001")
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    old_cookie = client.cookies.get("uniregai_session")
    assert client.get("/api/me").json()["role"] == "student"
    assert client.get("/api/dashboard").json()["profile"]["student_id"] == "S1001"
    login_as(client, system, "A9001")
    assert client.get("/api/me").json()["role"] == "admin"
    stale = TestClient(client.app)
    stale.cookies.set("uniregai_session", old_cookie)
    assert stale.get("/api/me").status_code == 401
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401


def test_repeated_failed_logins_are_limited(system):
    client = TestClient(create_app(system))
    for _ in range(10):
        assert client.post("/api/login", json={"username": "S1001", "password": "wrong"}).status_code == 401
    assert client.post("/api/login", json={"username": "S1001", "password": "wrong"}).status_code == 429
