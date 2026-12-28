import { useEffect, useRef, useState } from "react";
import { runPriisQuery } from "../adapters/queryAdapter";
import type { PriisData, QueryResponse, Selection } from "../types/priis";
import { ConfidenceMeter, ContradictionFlag, TierBadge } from "../components/Badges";

export function QueryLayer({
  data,
  setSelection,
  pipelineLog = [],
  incomingQuery,
  runSignal = 0,
}: {
  data: PriisData;
  setSelection: (selection: Selection) => void;
  pipelineLog?: string[];
  /** Query text submitted from the global command bar. */
  incomingQuery?: string;
  /** Increments each time the command bar submits, triggering a run. */
  runSignal?: number;
}) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lastSignal = useRef(0);
  // Monotonic run id. The local lookup returns a promise that cannot be aborted, so
  // a cancelled or superseded run is ignored by comparing against this instead —
  // otherwise a stale resolve overwrites the state the user just cleared.
  const runId = useRef(0);

  function runQuery(text: string) {
    const thisRun = ++runId.current;
    setError(null);
    setResult(null);
    setPending(true);

    void runPriisQuery(text, data)
      .then((r) => {
        if (runId.current !== thisRun) return;
        setResult(r);
        setPending(false);
      })
      .catch((err: unknown) => {
        if (runId.current !== thisRun) return;
        setError(err instanceof Error ? err.message : "Query failed");
        setPending(false);
      });
  }

  function submit() {
    if (pending) {
      // Bumping the run id retires any in-flight result, including the local lookup.
      runId.current += 1;
      setPending(false);
      return;
    }
    runQuery(query);
  }

  // Retire an in-flight lookup when the module unmounts.
  useEffect(() => () => {
    runId.current += 1;
  }, []);

  // Run a query handed over from the global command bar.
  useEffect(() => {
    if (runSignal && runSignal !== lastSignal.current && incomingQuery !== undefined) {
      lastSignal.current = runSignal;
      setQuery(incomingQuery);
      runQuery(incomingQuery);
    }
    // runQuery closes over current state; we intentionally trigger only on a new signal.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runSignal, incomingQuery]);

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h1>Query Layer</h1>
          <span className="subtle">Literal lookup · loaded anomaly records</span>
        </div>
        <div className="row" style={{ gap: "0.5rem" }}>
          <span className="subtle" role="status">RAG unavailable</span>
          <button className="act primary" onClick={submit}>
            {pending ? "STOP" : "RUN QUERY"}
          </button>
        </div>
      </div>

      <div className="panel-grid" style={{ alignContent: "start", gridTemplateColumns: "minmax(0, 1fr)" }}>
        <p className="subtle">Live RAG requires an admitted Spiderweb evidence corpus. No model or cross-domain index is used by this lookup.</p>
        <div className="query-box">
          <label htmlFor="query-input" className="subtle mono">ANOMALY ID, TITLE PHRASE OR CATEGORY</label>
          <textarea id="query-input" value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Anomaly lookup" placeholder="e.g. A-021" />
        </div>

        {error && (
          <div className="card" style={{ borderColor: "var(--alert)" }} role="alert">
            <h2 style={{ color: "var(--alert)" }}>Query failed</h2>
            <p className="desc">{error}</p>
          </div>
        )}

        {result && (
          <div className="card">
            <h2>Lookup result</h2>
            <p className="desc">{result.finding}</p>
            {result.confidence !== null && <>
              <div className="cards" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 230px), 1fr))" }}>
                <div className="card"><h2>Recorded confidence</h2><ConfidenceMeter value={result.confidence} /></div>
                <div className="card"><h2>Linked event tiers</h2>
                  <div className="row" style={{ flexWrap: "wrap" }}>
                    <TierBadge tier="T1" /> {result.sourceTierBreakdown.T1}
                    <TierBadge tier="T2" /> {result.sourceTierBreakdown.T2}
                    <TierBadge tier="T3" /> {result.sourceTierBreakdown.T3}
                    <TierBadge tier="T4" /> {result.sourceTierBreakdown.T4}
                  </div>
                  <p className="subtle">Unclassified: {result.untieredCount}</p>
                </div>
              </div>
              <div className="card"><h2>Linked events</h2>
                {result.evidence.length === 0 && <p className="subtle">No linked events in the loaded records.</p>}
                {result.evidence.map((ev) => (
                  <button key={ev.entity?.id ?? `${ev.label}-${ev.detail}`} className="navbtn" onClick={() => ev.entity && setSelection(ev.entity)}>
                    <span>{ev.tier ? <TierBadge tier={ev.tier} /> : <span className="subtle">Unclassified</span>} {ev.label}</span>
                    <span>{ev.entity?.id}</span>
                  </button>
                ))}
              </div>
              <ContradictionFlag items={result.contradictions} />
              <div className="card"><h2>Missing data</h2><ul>{result.missingData.map((item) => <li key={item}>{item}</li>)}</ul></div>
            </>}
            <div className="card"><h2>Recommended action</h2><p>{result.recommendedAction}</p></div>
          </div>
        )}

        {/* Nothing run yet — say so rather than leaving the panel blank. */}
        {!pending && !error && !result && (
          <div className="card">
            <h2>No query run yet</h2>
            <p className="desc">
              Enter an anomaly ID, title phrase or category and press RUN QUERY, or submit from the command bar.
            </p>
          </div>
        )}

        {/* Pipeline log passthrough */}
        {pipelineLog.length > 0 && (
          <div className="card">
            <h2>Pipeline log</h2>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", fontSize: "0.75rem", maxHeight: "200px", overflowY: "auto" }}>
              {pipelineLog.join("\n")}
            </pre>
          </div>
        )}
      </div>
    </section>
  );
}
