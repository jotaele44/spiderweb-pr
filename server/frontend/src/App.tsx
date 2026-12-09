import { Suspense, lazy, useEffect, useRef, useState } from "react";
import type { ModuleId, PriisData, Selection } from "./types/priis";
import { priisData as mockData } from "./data/mockData";
import type { PipelineStream } from "./api/client";
import { fetchPriisDataWithFallback, startPipeline, stopPipeline, streamPipeline } from "./api/client";
import { THEME_STORAGE_KEY, resolveInitialTheme, type Theme } from "./theme";
import { CommandBar } from "./components/CommandBar";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LeftRail } from "./components/LeftRail";
import { useIsMobile, useRailOpacity } from "./lib/glassRail";
import { Inspector } from "./components/Inspector";
import { Timeline } from "./components/Timeline";
import { saveLocalDataset } from './api/localDataset';
import { formatModuleHash, parseModuleHash } from "./moduleHash";

// Route-split the modules so heavy dependencies (MapLibre for Spatial, TanStack
// Table for Finance) load only when their tab is first opened.
const GeographicResearchWorkbench = lazy(() => import("./modules/GeographicResearchWorkbench").then((m) => ({ default: m.GeographicResearchWorkbench })));
const CommandCenter = lazy(() => import("./modules/CommandCenter").then((m) => ({ default: m.CommandCenter })));
const FinanceIntelligence = lazy(() => import("./modules/FinanceIntelligence").then((m) => ({ default: m.FinanceIntelligence })));
const SpatialIntelligence = lazy(() => import("./modules/SpatialIntelligence").then((m) => ({ default: m.SpatialIntelligence })));
const AnomalyWorkbench = lazy(() => import("./modules/AnomalyWorkbench").then((m) => ({ default: m.AnomalyWorkbench })));
const InvestigationGraph = lazy(() => import("./modules/InvestigationGraph").then((m) => ({ default: m.InvestigationGraph })));
const QueryLayer = lazy(() => import("./modules/QueryLayer").then((m) => ({ default: m.QueryLayer })));

const tabs: { id: ModuleId; label: string }[] = [
  { id: "command", label: "Command" },
  { id: "finance", label: "Finance" },
  { id: "spatial", label: "Spatial" },
  { id: "anomaly", label: "Anomaly" },
  { id: "graph", label: "Graph" },
  { id: "query", label: "Query" },
  { id: "geo-sar", label: "Geo-SAR" },
];

type RunState = "idle" | "running" | "done" | "error";

const errorText = (err: unknown): string => (err instanceof Error ? err.message : String(err));

/** Newest event date in the dataset, as YYYY-MM-DD; today's date if there are none. */
function latestEventDate(data: PriisData): string {
  const times = data.events
    .map((event) => new Date(event.at).getTime())
    .filter((ms) => !Number.isNaN(ms));
  const ms = times.length ? Math.max(...times) : Date.now();
  return new Date(ms).toISOString().slice(0, 10);
}

export default function App() {
  const [data, setData] = useState<PriisData>(mockData);
  const [live, setLive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [sourceKind, setSourceKind] = useState<'live' | 'demo'>('demo');
  const [saveStatus, setSaveStatus] = useState('');
  const [saving, setSaving] = useState(false);

  // A link can open a module: #mod=spatial (see moduleHash.ts). A map link
  // without `mod` still opens the map.
  const [moduleId, setModule] = useState<ModuleId>(
    () => parseModuleHash(window.location.hash) ?? "command",
  );
  // Keep the address bar naming the open module, so it is always a shareable
  // link. replaceState: switching tabs must not flood the back history.
  useEffect(() => {
    const hash = formatModuleHash(moduleId, window.location.hash);
    if (hash !== window.location.hash) {
      window.history.replaceState(
        window.history.state,
        "",
        `${window.location.pathname}${window.location.search}${hash}`,
      );
    }
  }, [moduleId]);
  // Seeded defaults used to be fixture ids (anomaly A-014, INV-007, cursor
  // 2024-08-14). Against live data none of them resolve, so the app opened on
  // "Missing record", blanked the Anomaly detail pane, and parked the temporal
  // cursor outside the dataset. Start empty and derive from whatever loads.
  const [selection, setSelection] = useState<Selection | null>(null);
  const [activeInvestigation, setActiveInvestigation] = useState("");
  const [query, setQuery] = useState("vendors with concentration near restricted sites");
  const [cursor, setCursor] = useState("");

  // Pipeline state
  const [runState, setRunState] = useState<RunState>("idle");
  const [jobId, setJobId] = useState<string | null>(null);
  const [pipelineLog, setPipelineLog] = useState<string[]>([]);
  // Held so a stop (or unmount) can tear down the stream and its status polling.
  const streamRef = useRef<PipelineStream | null>(null);

  useEffect(() => () => streamRef.current?.close(), []);

  // Bumped each time the command bar submits, so the Query module runs the
  // global query instead of just switching tabs.
  const [querySubmitCount, setQuerySubmitCount] = useState(0);

  // Collapsible chrome — left rail and right inspector slide out of frame.
  const [leftCollapsed, setLeftCollapsed] = useState(
    () => localStorage.getItem("priis_left_collapsed") === "true",
  );
  // Glass sidebar: from 768px the persisted desktop choice applies; below it the
  // rail is a full-screen overlay that always starts closed.
  const mobile = useIsMobile();
  const [mobileOpen, setMobileOpen] = useState(false);
  const { opacity, setOpacity } = useRailOpacity();
  const railOpen = mobile ? mobileOpen : !leftCollapsed;
  const toggleRail = () => (mobile ? setMobileOpen((value) => !value) : setLeftCollapsed((value) => !value));
  const railToggleRef = useRef<HTMLButtonElement>(null);
  // Crossing the breakpoint must not animate, or the panel is caught half-faded.
  const [instant, setInstant] = useState(false);
  const [lastMobile, setLastMobile] = useState(mobile);
  if (lastMobile !== mobile) {
    setLastMobile(mobile);
    setMobileOpen(false);
    setInstant(true);
  }
  useEffect(() => {
    if (!instant) return;
    const timer = window.setTimeout(() => setInstant(false), 450);
    return () => window.clearTimeout(timer);
  }, [instant]);
  const closeMobileRail = () => {
    setMobileOpen(false);
    railToggleRef.current?.focus();
  };
  const [rightCollapsed, setRightCollapsed] = useState(
    () => localStorage.getItem("priis_right_collapsed") === "true",
  );

  // Theme — initialized in main.tsx from storage/prefers-color-scheme; mirror it
  // here so the toggle and persistence live in React.
  const [theme, setTheme] = useState<Theme>(
    () => resolveInitialTheme(localStorage.getItem(THEME_STORAGE_KEY)),
  );

  // Load real data on mount; fall back to mock if API is down
  useEffect(() => {
    void fetchPriisDataWithFallback().then(({ data: d, live: l, sourceKind: kind, savedAt }) => {
      setData(d);
      setLive(l);
      setSourceKind(kind);
      if (savedAt) setSaveStatus(`Local ${kind} copy · ${savedAt}`);
      setLoading(false);
      // Anchor the temporal cursor in the data that actually loaded, rather than
      // a literal that drifts from every dataset but the original fixture.
      setCursor((current) => current || latestEventDate(d));
      setActiveInvestigation((current) => current || (d.investigations[0]?.id ?? ""));
    });
  }, []);

  // Versioned localStorage — bump STORAGE_VERSION to wipe stale state on schema change
  const STORAGE_VERSION = "1";

  useEffect(() => {
    if (localStorage.getItem("priis_storage_version") !== STORAGE_VERSION) {
      localStorage.removeItem("priis_investigation");
      localStorage.removeItem("priis_cursor");
      localStorage.setItem("priis_storage_version", STORAGE_VERSION);
      return;
    }
    const stored = localStorage.getItem("priis_investigation");
    if (stored) setActiveInvestigation(stored);
    const storedCursor = localStorage.getItem("priis_cursor");
    if (storedCursor) setCursor(storedCursor);
  }, []);

  useEffect(() => {
    localStorage.setItem("priis_investigation", activeInvestigation);
  }, [activeInvestigation]);

  useEffect(() => {
    localStorage.setItem("priis_cursor", cursor);
  }, [cursor]);

  useEffect(() => {
    localStorage.setItem("priis_left_collapsed", String(leftCollapsed));
  }, [leftCollapsed]);

  useEffect(() => {
    localStorage.setItem("priis_right_collapsed", String(rightCollapsed));
  }, [rightCollapsed]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  // Keyboard chrome toggles: "[" left rail, "]" inspector. Ignore while typing.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key === "\\") {
        event.preventDefault();
        toggleRail();
        return;
      }
      if (event.key === "Escape" && mobile && mobileOpen) {
        closeMobileRail();
        return;
      }
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
        return;
      }
      if (event.key === "[") {
        event.preventDefault();
        toggleRail();
      } else if (event.key === "]") {
        event.preventDefault();
        setRightCollapsed((value) => !value);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- toggleRail/closeMobileRail close over the same state listed here
  }, [mobile, mobileOpen]);

  async function handlePipelineRun() {
    if (runState === "running" && jobId) {
      try {
        await stopPipeline(jobId);
      } catch (err) {
        // The job is probably still alive, so keep the handle and stay in
        // "running" — clearing it here would strand a live subprocess while the
        // UI offered to start a second one.
        setPipelineLog((prev) => [...prev, `stop failed, job still running: ${errorText(err)}`]);
        return;
      }
      streamRef.current?.close();
      streamRef.current = null;
      setRunState("idle");
      setJobId(null);
      return;
    }
    setPipelineLog([]);
    setRunState("running");
    let job;
    try {
      job = await startPipeline();
    } catch (err) {
      // Without this the rejection was unhandled and runState stayed "running",
      // leaving the button stuck on STOP with no job to stop.
      setPipelineLog([`pipeline failed to start: ${errorText(err)}`]);
      setRunState("error");
      return;
    }
    setJobId(job.job_id);
    streamRef.current = streamPipeline(
      job.job_id,
      (line) => setPipelineLog((prev) => [...prev, line]),
      (rc) => {
        streamRef.current = null;
        setRunState(rc === 0 ? "done" : "error");
        setJobId(null);
      },
      (message) => {
        streamRef.current = null;
        setPipelineLog((prev) => [...prev, message]);
        setRunState("error");
        setJobId(null);
      },
      // Degraded, not failed: the log stream dropped but the job is still
      // tracked by status polling, so stay in "running" and keep the handle.
      (message) => setPipelineLog((prev) => [...prev, message]),
    );
  }

  function renderModule() {
    if (loading) {
      return <div className="panel" style={{ display: "flex", alignItems: "center", justifyContent: "center", color: "var(--muted)" }}>Loading PRIIS data…</div>;
    }
    switch (moduleId) {
      case "geo-sar": return <GeographicResearchWorkbench />;
      case "command":  return <CommandCenter data={data} setSelection={setSelection} setModule={setModule} />;
      case "finance":  return <FinanceIntelligence data={data} selection={selection} setSelection={setSelection} />;
      case "spatial":  return <SpatialIntelligence data={data} selection={selection} setSelection={setSelection} leftCollapsed={!railOpen} rightCollapsed={rightCollapsed} />;
      case "anomaly":  return <AnomalyWorkbench data={data} selection={selection} setSelection={setSelection} />;
      case "graph":    return <InvestigationGraph data={data} setSelection={setSelection} />;
      case "query":    return <QueryLayer data={data} setSelection={setSelection} pipelineLog={pipelineLog} incomingQuery={query} runSignal={querySubmitCount} />;
      default: return null;
    }
  }

  // Behind the full-screen mobile overlay nothing may take focus.
  const covered = mobile && mobileOpen;

  return (
    <>
      <div className="classif">UNCLASSIFIED · DEMO · NOT FOR DISTRIBUTION · PR INTEGRATED INTELLIGENCE SYSTEM V1</div>
      <div className="workbench" data-left-collapsed={!railOpen} data-right-collapsed={rightCollapsed} data-instant={instant}>
        <div style={{ display: "contents" }} inert={covered || undefined}>
        <CommandBar
          query={query}
          setQuery={setQuery}
          onSubmit={() => { setModule("query"); setQuerySubmitCount((count) => count + 1); }}
          runState={runState}
          onRunPipeline={() => { void handlePipelineRun(); }}
          live={live}
          dataLabel={live ? 'LIVE' : sourceKind === 'live' ? 'SAVED LIVE' : 'DEMO'}
          datasetStatus={saveStatus}
          savingDataset={saving || loading}
          onSaveDataset={() => {
            setSaving(true);
            void saveLocalDataset(data, sourceKind).then(saved => setSaveStatus(`Local ${saved.sourceKind} copy · ${saved.savedAt}`))
              .catch(error => setSaveStatus(errorText(error))).finally(() => setSaving(false));
          }}
          theme={theme}
          onToggleTheme={() => setTheme((value) => (value === "dark" ? "light" : "dark"))}
        />
        </div>
        <LeftRail
          data={data}
          moduleId={moduleId}
          setModule={setModule}
          activeInvestigation={activeInvestigation}
          setActiveInvestigation={setActiveInvestigation}
          setSelection={setSelection}
          open={railOpen}
          mobile={mobile}
          opacity={opacity}
          setOpacity={setOpacity}
          onClose={closeMobileRail}
        />
        <main className="center" inert={covered || undefined}>
          <div className="tabstrip">
            <button
              className="tab chrome-toggle"
              ref={railToggleRef}
              data-active={!railOpen}
              onClick={toggleRail}
              title="Toggle left rail ([ or Ctrl+\)"
              aria-label="Toggle left rail"
              aria-pressed={!railOpen}
              aria-controls="app-rail"
              aria-keyshortcuts="Control+Backslash Meta+Backslash"
            >
              {railOpen ? "«" : "»"}
            </button>
            <div className="tabs" role="tablist" aria-label="Workbench modules">
              {tabs.map((tab) => (
                <button
                  key={tab.id}
                  className="tab"
                  role="tab"
                  id={`tab-${tab.id}`}
                  aria-selected={moduleId === tab.id}
                  aria-controls="module-panel"
                  data-active={moduleId === tab.id}
                  onClick={() => setModule(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            <div className="tab-meta">
              CURSOR <b>{cursor || "—"}</b> · SEL <b>{selection ? `${selection.kind}/${selection.id}` : "—"}</b>
            </div>
            <button
              className="tab chrome-toggle"
              data-active={rightCollapsed}
              onClick={() => setRightCollapsed((value) => !value)}
              title="Toggle inspector (])"
              aria-label="Toggle inspector"
              aria-pressed={rightCollapsed}
            >
              {rightCollapsed ? "«" : "»"}
            </button>
          </div>
          <div className="workspace" id="module-panel" role="tabpanel" aria-labelledby={`tab-${moduleId}`}>
            {/* Keyed on the module so switching tabs clears a caught error and
                one broken module never takes the rest of the workbench down. */}
            <ErrorBoundary key={moduleId}>
              <Suspense fallback={<div className="empty-state">Loading module…</div>}>
                {renderModule()}
              </Suspense>
            </ErrorBoundary>
          </div>
        </main>
        <Inspector data={data} selection={selection} setSelection={setSelection} />
        <Timeline events={data.events} cursor={cursor} setCursor={setCursor} setSelection={setSelection} />
      </div>
    </>
  );
}
