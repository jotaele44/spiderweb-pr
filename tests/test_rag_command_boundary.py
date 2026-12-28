"""Legacy PRUAP RAG CLI is preserved but is not an admitted GIS API."""
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from server.backend import main
from server.backend.main import RagQueryRequest
from server.backend.operator_access import TOKEN_ENV


@pytest.mark.parametrize("bad", ["", "x" * 1001])
def test_rejects_unbounded_query(bad):
    with pytest.raises(ValidationError):
        RagQueryRequest(query=bad)


@pytest.mark.parametrize("bad", [0, -1, 21, 1000000])
def test_rejects_unbounded_top_k(bad):
    with pytest.raises(ValidationError):
        RagQueryRequest(query="question", top_k=bad)


@pytest.mark.parametrize("extra", [{"db": "secret"}, {"model": "external/model"}, {"chunks": "foreign.jsonl"}])
def test_request_cannot_select_unadmitted_source(extra):
    with pytest.raises(ValidationError):
        RagQueryRequest(query="question", **extra)


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("no_context", [False, True])
def test_operator_rag_unavailable_without_side_effects(tmp_path, monkeypatch, existing, no_context):
    monkeypatch.setenv(TOKEN_ENV, "x" * 40)
    monkeypatch.setenv("PRII_ACCESS_MODE", "operator")
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "_jobs", {})
    child = Mock(side_effect=AssertionError("unadmitted worker dispatched"))
    monkeypatch.setattr(main.subprocess, "Popen", child)
    if existing:
        (tmp_path / "chunks.jsonl").write_text("unadmitted fixture", encoding="utf-8")
        (tmp_path / "pruap_index").mkdir()
        (tmp_path / "pruap_index" / "marker").write_text("last good", encoding="utf-8")
    app = FastAPI()
    app.include_router(main.app.router)
    client = TestClient(app)
    headers = {"Authorization": "Bearer " + "x" * 40}
    for path, kwargs in [
        ("/rag/index", {}),
        ("/rag/query", {"json": {"query": "--model=external/model", "no_context": no_context}}),
    ]:
        response = client.post(path, headers=headers, **kwargs)
        assert response.status_code == 503
        assert response.json() == {"detail": "Live RAG unavailable: no admitted Spiderweb evidence corpus"}
    child.assert_not_called()
    assert main._jobs == {}
    if existing:
        assert (tmp_path / "chunks.jsonl").read_text() == "unadmitted fixture"
        assert (tmp_path / "pruap_index" / "marker").read_text() == "last good"
    else:
        assert not list(tmp_path.iterdir())


def test_legacy_cli_actual_entrypoint_fixture_build(tmp_path, monkeypatch):
    """Execute the real --build CLI code, only with isolated synthetic inputs and fake heavy deps."""
    script = Path(main.__file__).resolve().parents[2] / "llm" / "rag_pipeline.py"
    chunks = tmp_path / "chunks.jsonl"
    chunks.write_text(json.dumps({"id": "fixture-1", "text": "fixture", "metadata": {"source": "fixture"}}))
    db = tmp_path / "index"
    model = Mock()
    model.encode.return_value.tolist.return_value = [[0.1, 0.2]]
    collection = Mock()
    collection.count.return_value = 1
    client = Mock()
    client.get_or_create_collection.return_value = collection
    persistent = Mock(return_value=client)
    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=Mock(return_value=model)))
    monkeypatch.setitem(sys.modules, "chromadb", SimpleNamespace(PersistentClient=persistent))
    monkeypatch.setattr(sys, "argv", [str(script), "--build", "--chunks", str(chunks), "--db", str(db)])
    runpy.run_path(str(script), run_name="__main__")
    persistent.assert_called_once_with(path=str(db))
    collection.upsert.assert_called_once_with(ids=["fixture-1"], documents=["fixture"], embeddings=[[0.1, 0.2]], metadatas=[{"source": "fixture"}])
    assert not db.exists()  # fixture storage adapter only, no real index
