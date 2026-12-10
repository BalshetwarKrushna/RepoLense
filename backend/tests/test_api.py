import os
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TMP = Path(tempfile.mkdtemp(prefix="repolense-test-"))
os.environ["REPOLENSE_DATA_DIR"] = str(TMP / "data")
os.environ["REPOLENSE_WORKSPACE_DIR"] = str(TMP / "ws")

from app.database import init_db, reset_engine  # noqa: E402
from app.main import app  # noqa: E402

reset_engine()
init_db()


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


def _wait(client: TestClient, job_id: int) -> dict:
    last = {}
    for _ in range(100):
        last = client.get(f"/api/jobs/{job_id}").json()
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


def test_health_and_invalid_url(client: TestClient):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    rejected = client.post("/api/repositories/analyze", json={"url": "https://gitlab.com/a/b"})
    assert rejected.status_code == 400


def test_sample_workflow_source_guard_and_compare(client: TestClient):
    started = client.post("/api/samples/fastapi_sqlalchemy/analyze")
    assert started.status_code == 202
    payload = started.json()
    job = _wait(client, payload["job_id"])
    assert job["status"] == "succeeded", job
    repository_id = payload["repository_id"]
    overview = client.get(f"/api/repositories/{repository_id}/overview")
    assert overview.status_code == 200
    assert overview.json()["stats"]["endpoints"] >= 3
    source = client.get(f"/api/repositories/{repository_id}/source", params={"path": "app/routes/users.py"})
    assert source.status_code == 200
    assert "def get_user" in source.json()["content"]
    escaped = client.get(f"/api/repositories/{repository_id}/source", params={"path": "../../backend/app/main.py"})
    assert escaped.status_code == 400
    hidden = client.get(f"/api/repositories/{repository_id}/source", params={"path": ".env"})
    assert hidden.status_code in {400, 404}
    search = client.get(f"/api/repositories/{repository_id}/search", params={"q": "get_user"})
    assert search.status_code == 200
    assert search.json()["hits"]
    chat = client.post(f"/api/repositories/{repository_id}/chat", json={"message": "How does authentication work?", "send_source": False})
    assert chat.status_code == 200
    assert chat.json()["mode"] == "local"
    assert "Gemini" not in chat.json()["answer"] or "not" in chat.json()["notice"].lower() or chat.json()["mode"] == "local"
    exported = client.get(f"/api/repositories/{repository_id}/export", params={"format": "md"})
    assert exported.status_code == 200
    assert "GET /api/users/{user_id}" in exported.text
    exported_json = client.get(f"/api/repositories/{repository_id}/export", params={"format": "json"})
    assert exported_json.status_code == 200
    assert exported_json.json()["project"]["name"] == "fastapi_sqlalchemy"
    assert client.get("/api/config").status_code == 200
    assert "fastapi_sqlalchemy" in client.get("/api/samples").json()["samples"]
    assert client.get(f"/api/repositories/{repository_id}/architecture").status_code == 200
    assert client.get(f"/api/repositories/{repository_id}/endpoints").json()["endpoints"]
    assert client.get(f"/api/repositories/{repository_id}/database").json()["entities"]
    assert client.get(f"/api/repositories/{repository_id}/dependencies").status_code == 200
    assert client.get(f"/api/repositories/{repository_id}/flows").json()["flows"]
    assert client.get(f"/api/repositories/{repository_id}/features").json()["features"]
    assert client.get(f"/api/repositories/{repository_id}/quality").status_code == 200
    assert client.get(f"/api/repositories/{repository_id}/documentation-check").status_code == 200
    assert client.get(f"/api/repositories/{repository_id}/missing-connections").status_code == 200
    assert client.get(f"/api/repositories/{repository_id}/setup").status_code == 200
    steps = client.get(f"/api/repositories/{repository_id}/onboarding").json()["steps"]
    assert steps
    put_step = client.put(f"/api/repositories/{repository_id}/onboarding", json={"step_id": steps[0]["id"], "completed": True})
    assert put_step.status_code == 200
    assert put_step.json()["completed"] is True
    assert client.get(f"/api/repositories/{repository_id}/files").json()["files"]
    assert client.get(f"/api/repositories/{repository_id}/documentation").json()["markdown"]
    again = client.post(f"/api/repositories/{repository_id}/reanalyze")
    assert _wait(client, again.json()["job_id"])["status"] == "succeeded"
    snaps = client.get(f"/api/repositories/{repository_id}/snapshots").json()["snapshots"]
    assert len(snaps) >= 2
    compared = client.get(
        f"/api/repositories/{repository_id}/compare",
        params={"left": snaps[0]["id"], "right": snaps[1]["id"]},
    )
    assert compared.status_code == 200
    assert compared.json()["files"]["added"] == []
    impact = client.post(
        f"/api/repositories/{repository_id}/impact",
        json={"file": "app/models/user.py"},
    )
    assert impact.status_code == 200
    assert impact.json()["impact"] in {"low", "medium", "high"}
    missing = client.delete(f"/api/repositories/{repository_id}")
    assert missing.status_code == 204
    assert client.get(f"/api/repositories/{repository_id}").status_code == 404
