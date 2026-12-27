# llm

LLM query + retrieval layer over the flight-intelligence database.

## What's here
- `query_llm.py` — the query entry point.
- `rag_pipeline.py` — retrieval-augmented generation pipeline.
- `prepare_data.py` — corpus preparation for retrieval.
- `earthgpt_tool.py` — EarthGPT as a tool: `analyze_location()` scores one
  lat/lon through the configured imagery provider and reports which provider
  served the tile; `import_results_to_db()` loads EarthGPT JSONL into
  `priis.db` using `integration/earthgpt_sqlite_import.py`. Needs the
  `earthgpt` extra, not the RAG stack.

## Install
The RAG stack is heavy (torch, transformers, chromadb, sentence-transformers)
and is **excluded from CI** for that reason. Install locally with:

```bash
pip install -e ".[rag]"
```

## Tests
`tests/test_query_llm.py` and `tests/test_rag_pipeline.py` exercise this layer
with the heavy deps stubbed where possible so they run in the base suite.
`tests/test_earthgpt_tool.py` covers `earthgpt_tool.py` with tile fetches stubbed.

## Spiderweb API admission boundary

The historical `prepare_data.py` / `rag_pipeline.py` / `query_llm.py` CLI
targets PRUAP social data and remains a local, separately invoked legacy
workflow. It is not a qualified Spiderweb GIS evidence corpus. The desktop/API
`POST /rag/index` and `POST /rag/query` retain operator authorization but
return HTTP 503 until a Spiderweb-owned, provenance-reviewed corpus and
index lifecycle are admitted. They do not spawn a process, download a model,
read a legacy corpus, or modify an existing index. The historical root-level
index command was not a valid entrypoint; the existing CLI entrypoint is
`llm/rag_pipeline.py --build --chunks <path> --db <path>` (explicit local
operator workflow only). Model/runtime and durable index replacement remain
unqualified; no implicit transfer of OVNIS data is authorized.

The Query Layer currently performs literal lookup of loaded anomaly IDs,
title phrases, or categories. It reports no-match/ambiguous outcomes, preserves
existing record confidence as record confidence, and counts only actual linked
event tiers. It is not a semantic answer or source verification.
