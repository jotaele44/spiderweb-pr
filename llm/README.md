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
