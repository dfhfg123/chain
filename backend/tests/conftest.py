"""Shared pytest fixtures: every test gets an isolated data directory."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import config, db  # noqa: E402
from backend.app.main import app  # noqa: E402


def wait_task(client: TestClient, headers: dict, task_id: int, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get(f"/api/tasks/{task_id}", headers=headers).json()
        if last.get("status") in ("success", "failed"):
            return last
        time.sleep(0.1)
    return last


@pytest.fixture()
def isolated_data(tmp_path):
    config.configure(tmp_path)
    db._INITIALIZED = False
    db.init_db()
    yield tmp_path


@pytest.fixture()
def client(tmp_path):
    config.configure(tmp_path)
    db._INITIALIZED = False
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def auth_headers(client):
    r = client.post("/api/auth/login", json={"password": "admin123"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture()
def seeded_headers(client, auth_headers):
    r = client.post("/api/demo/seed", json={}, headers=auth_headers)
    assert r.status_code == 200, r.text
    task = wait_task(client, auth_headers, r.json()["task"]["id"])
    assert task["status"] == "success", task
    return auth_headers
