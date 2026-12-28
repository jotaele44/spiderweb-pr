"""Actual HTTP write admission and side-effect boundary; worker fixture only."""
from __future__ import annotations

import io
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.backend import main, viz_api
from server.backend.operator_access import TOKEN_ENV

TOKEN = "t" * 40
AUTH = {"Authorization": "Bearer " + TOKEN}


@pytest.fixture
def execution(tmp_path, monkeypatch):
    app = FastAPI()
    # Include the original decorated routes, not substitute test handlers.
    app.include_router(main.app.router)
    app.include_router(viz_api.create_router(tmp_path / "snapshots", tmp_path / "renders"))
    process = Mock()
    process.stdout = io.StringIO("fixture output\n")
    process.wait.return_value = -15
    process.poll.return_value = None
    process.terminate.side_effect = lambda: setattr(process.poll, "return_value", -15)
    child = Mock(return_value=process)
    monkeypatch.setattr(main.subprocess, "Popen", child)
    monkeypatch.setattr(main, "_jobs", {"fixture-job": main.PipelineJob(process)})
    monkeypatch.delenv("PRII_ACCESS_MODE", raising=False)
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    return TestClient(app), child, process, tmp_path


ROUTES = [
    ("POST", "/pipeline/run", {}),
    ("GET", "/pipeline/status/fixture-job", None),
    ("GET", "/pipeline/events/fixture-job", None),
    ("DELETE", "/pipeline/fixture-job", None),
    ("POST", "/rag/query", {"query": "fixture question"}),
    ("POST", "/rag/index", None),
    ("POST", "/v1/viz/render", {"snapshot": "fixture", "view": "xy"}),
]


@pytest.mark.parametrize("method,path,body", ROUTES)
@pytest.mark.parametrize("mode,configured,headers,status", [
    ("", None, AUTH, 503),
    ("", "short", AUTH, 503),
    ("operator", TOKEN, {}, 401),
    ("operator", TOKEN, {"Authorization": "Bearer " + "w" * 40}, 401),
    ("operator", TOKEN, {"Authorization": "Basic " + TOKEN}, 401),
    ("operator", TOKEN, [("Authorization", "Bearer " + TOKEN), ("Authorization", "Bearer " + TOKEN)], 401),
    ("guest", TOKEN, AUTH, 403),
    ("unexpected", TOKEN, AUTH, 403),
])
def test_denied_requests_have_zero_effect(execution, monkeypatch, method, path, body, mode, configured, headers, status):
    client, child, process, scratch = execution
    if configured is not None:
        monkeypatch.setenv(TOKEN_ENV, configured)
    if mode:
        monkeypatch.setenv("PRII_ACCESS_MODE", mode)
    response = client.request(method, path, json=body, headers=headers)
    assert response.status_code == status
    child.assert_not_called()
    process.terminate.assert_not_called()
    assert list(main._jobs) == ["fixture-job"]
    assert not (scratch / "renders").exists()
    assert TOKEN not in response.text


def test_authorized_process_routes_dispatch_only_after_admission(execution, monkeypatch):
    client, child, process, _ = execution
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    monkeypatch.setenv("PRII_ACCESS_MODE", "operator")
    # An existing active job cannot be duplicated. The same operator can read
    # its status and buffered fixture log, then stop it before another dispatch.
    assert client.post("/pipeline/run", headers=AUTH).status_code == 409
    status = client.get("/pipeline/status/fixture-job", headers=AUTH)
    assert status.status_code == 200 and status.json()["status"] == "running"
    assert status.headers["cache-control"] == "no-store"
    events = client.get("/pipeline/events/fixture-job", headers=AUTH)
    assert events.status_code == 200 and "fixture output" in events.text
    assert events.headers["cache-control"] == "no-store"
    assert client.delete("/pipeline/fixture-job", headers=AUTH).status_code == 200
    process.terminate.assert_called_once()
    run = client.post("/pipeline/run", json={"phase": 2}, headers=AUTH)
    assert run.status_code == 200
    assert run.json()["job_id"] in main._jobs
    response = client.post("/rag/query", json={"query": "fixture question"}, headers=AUTH)
    assert response.status_code == 503
    assert "no admitted Spiderweb evidence corpus" in response.json()["detail"]
    assert client.post("/rag/index", headers=AUTH).status_code == 503
    assert child.call_count == 1
    for call in child.call_args_list:
        assert TOKEN_ENV not in call.kwargs["env"]
        assert TOKEN not in str(call.args)
    # Credential revocation applies to subsequent requests, not to already-started jobs.
    monkeypatch.delenv(TOKEN_ENV)
    assert client.post("/pipeline/run", headers=AUTH).status_code == 503
    assert child.call_count == 1


def test_token_is_never_accepted_in_url(execution, monkeypatch):
    client, child, _, _ = execution
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    assert client.post("/pipeline/run", params={"write_token": TOKEN}).status_code == 401
    assert client.get("/pipeline/status/fixture-job", params={"write_token": TOKEN}).status_code == 401
    assert client.get("/pipeline/events/fixture-job", params={"write_token": TOKEN}).status_code == 401
    child.assert_not_called()
