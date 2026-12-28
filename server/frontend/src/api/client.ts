/**
 * PRIIS API client — typed wrappers for the FastAPI backend.
 * Falls back to mock data when the API is unreachable.
 * All API responses are validated against Zod schemas.
 */
import type { PriisData } from "../types/priis";
import { priisData } from "../data/mockData";
import { API_BASE as BASE } from "../config";
import { operatorRequest } from "./operatorAccess";
import { loadLocalDataset } from './localDataset';
import {
  parseArray,
  AgencySchema, VendorSchema, SiteSchema, ContractSchema,
  EventRecordSchema, AnomalySchema, SourceRecordSchema,
  InvestigationSchema, AlertRecordSchema,
} from "../schemas/priis";

/**
 * How long any single backend call may hang before we give up and fall back.
 * Without this a backend that accepts the connection but never answers — a
 * half-open socket after a laptop sleeps, or a wedged worker in the packaged
 * desktop app — leaves the caller pending forever, so the offline fixture
 * fallback never fires and the UI sits on "Loading PRIIS data…".
 */
export const REQUEST_TIMEOUT_MS = 8000;

/** `fetch` with a timeout, so a hung backend rejects instead of hanging. */
export async function fetchWithTimeout(
  input: string,
  init: RequestInit = {},
  timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(`${input} → timed out after ${timeoutMs}ms`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function get<T>(path: string): Promise<T> {
  const res = await fetchWithTimeout(`${BASE}${path}`);
  if (!res.ok) throw new Error(`${path} → ${res.status}`);
  return res.json() as Promise<T>;
}

/** Fetch all PRIIS entities and assemble into PriisData shape. */
export async function fetchPriisData(): Promise<PriisData> {
  const [agencies, vendors, sites, contracts, events, anomalies, sources, investigations, alerts] =
    await Promise.all([
      get("/agencies"),
      get("/vendors"),
      get("/sites"),
      get("/contracts"),
      get("/events"),
      get("/anomalies"),
      get("/sources"),
      get("/investigations"),
      get("/alerts"),
    ]);

  const parsedContracts = parseArray(ContractSchema, contracts  as unknown[]);
  const parsedAnomalies  = parseArray(AnomalySchema,  anomalies  as unknown[]);

  return {
    agencies:       parseArray(AgencySchema,       agencies       as unknown[]),
    vendors:        parseArray(VendorSchema,        vendors        as unknown[]),
    sites:          parseArray(SiteSchema,          sites          as unknown[]),
    contracts:      parsedContracts,
    events:         parseArray(EventRecordSchema,   events         as unknown[]),
    anomalies:      parsedAnomalies,
    sources:        parseArray(SourceRecordSchema,  sources        as unknown[]),
    investigations: parseArray(InvestigationSchema, investigations as unknown[]),
    alerts:         parseArray(AlertRecordSchema,   alerts         as unknown[]),
    // The backend has no watchlist endpoint yet, so derive one from the data —
    // otherwise the left-rail watchlist vanishes in live mode. High-band
    // anomalies and flagged contracts are the review-priority items.
    watchlist: deriveWatchlist(parsedContracts, parsedAnomalies),
  };
}

/** Derive a review watchlist from the highest-priority live records. */
function deriveWatchlist(
  contracts: PriisData["contracts"],
  anomalies: PriisData["anomalies"],
): PriisData["watchlist"] {
  const fromAnomalies = anomalies
    .filter((a) => a.band === "hi")
    .map((a) => ({ kind: "anomaly" as const, id: a.id }));
  const fromContracts = contracts
    .filter((c) => c.status === "flagged")
    .map((c) => ({ kind: "contract" as const, id: c.id }));
  return [...fromAnomalies, ...fromContracts].slice(0, 8);
}

/** Fetch PriisData, falling back to the bundled mock when the server is down. */
export async function fetchPriisDataWithFallback(): Promise<{ data: PriisData; live: boolean; sourceKind: 'live' | 'demo'; savedAt?: string }> {
  if (!navigator.onLine) {
    const saved = await loadLocalDataset();
    if (saved) return { data: saved.data, live: false, sourceKind: saved.sourceKind, savedAt: saved.savedAt };
  }
  try {
    const data = await fetchPriisData();
    return { data, live: true, sourceKind: 'live' };
  } catch {
    const saved = await loadLocalDataset();
    if (saved) return { data: saved.data, live: false, sourceKind: saved.sourceKind, savedAt: saved.savedAt };
    return { data: priisData, live: false, sourceKind: 'demo' };
  }
}

// ─── Pipeline ──────────────────────────────────────────────────────────────────

export interface PipelineJob {
  job_id: string;
  status: "running" | "done" | "error";
  /** Present once the job has exited (GET /pipeline/status/{job_id}). */
  returncode?: number;
}

export async function startPipeline(phase?: number): Promise<PipelineJob> {
  const url = `${BASE}/pipeline/run`;
  const res = await fetchWithTimeout(url, operatorRequest(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ phase: phase ?? null }),
  }));
  // Without this check a 5xx body is cast straight to PipelineJob, yielding
  // `job_id: undefined` and an SSE subscription to `/pipeline/events/undefined`.
  if (!res.ok) throw new Error(`/pipeline/run → ${res.status}`);
  const job = (await res.json()) as Partial<PipelineJob>;
  if (typeof job.job_id !== "string" || !job.job_id) throw new Error("/pipeline/run returned no job_id");
  if (job.status !== "running") throw new Error("Invalid pipeline start status");
  return job as PipelineJob;
}

export async function stopPipeline(jobId: string): Promise<void> {
  const url = `${BASE}/pipeline/${encodeURIComponent(jobId)}`;
  const res = await fetchWithTimeout(url, operatorRequest(url, { method: "DELETE", cache: "no-store" }));
  if (!res.ok) throw new Error(`Pipeline stop → ${res.status}`);
  const reply = (await res.json()) as { job_id?: unknown; status?: unknown; returncode?: unknown };
  if (reply.job_id !== jobId || !["terminated", "done", "error"].includes(String(reply.status)) ||
      typeof reply.returncode !== "number" || !Number.isInteger(reply.returncode)) {
    throw new Error("Pipeline termination not confirmed");
  }
}

class PipelineStatusError extends Error {
  constructor(readonly status: number) { super(`Pipeline status → ${status}`); }
}

/** Poll a job's terminal state without treating a job ID as an admission secret. */
export async function getPipelineStatus(jobId: string): Promise<PipelineJob> {
  const url = `${BASE}/pipeline/status/${encodeURIComponent(jobId)}`;
  const res = await fetchWithTimeout(url, operatorRequest(url, { method: "GET", cache: "no-store" }));
  if (!res.ok) throw new PipelineStatusError(res.status);
  const job = (await res.json()) as Partial<PipelineJob>;
  if (job.job_id !== jobId || !["running", "done", "error"].includes(String(job.status)) ||
      (job.status === "running" && job.returncode !== undefined) ||
      (job.status !== "running" && (!Number.isInteger(job.returncode) ||
        (job.status === "done" ? job.returncode !== 0 : job.returncode === 0)))) {
    throw new Error("Invalid pipeline status");
  }
  return job as PipelineJob;
}

/** Handle for an open pipeline subscription. close() aborts the stream and stops polling. */
export interface PipelineStream {
  close: () => void;
}

const STATUS_POLL_INTERVAL_MS = 2000;
const STATUS_POLL_MAX_FAILURES = 5;
const STREAM_IDLE_MS = 30_000;

/**
 * Fetch SSE with the same scoped bearer header as the start/stop requests.
 * EventSource cannot attach this header. Never put a credential in a URL or
 * degrade to anonymous polling. A lost connection is not a terminal job.
 */
export function streamPipeline(
  jobId: string,
  onLine: (line: string) => void,
  onDone: (returncode: number) => void,
  onError?: (message: string) => void,
  onDegraded?: (message: string) => void,
): PipelineStream {
  let closed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let streamTimer: ReturnType<typeof setTimeout> | undefined;
  let consecutiveFailures = 0;
  const controller = new AbortController();

  function close() {
    closed = true;
    if (timer !== undefined) clearTimeout(timer);
    if (streamTimer !== undefined) clearTimeout(streamTimer);
    controller.abort();
  }
  function finish(returncode: number) {
    if (closed) return;
    close();
    onDone(returncode);
  }
  function fail(message: string) {
    if (closed) return;
    close();
    onError?.(message);
  }

  function pollStatus() {
    if (closed) return;
    void getPipelineStatus(jobId)
      .then((job) => {
        if (closed) return;
        consecutiveFailures = 0;
        if (job.status === "running") {
          timer = setTimeout(pollStatus, STATUS_POLL_INTERVAL_MS);
        } else {
          finish(job.returncode!); // validated by getPipelineStatus
        }
      })
      .catch((err: unknown) => {
        if (closed) return;
        if (err instanceof PipelineStatusError && [401, 403, 404].includes(err.status)) {
          fail(`Pipeline tracking unavailable (${err.status}); job completion not confirmed.`);
          return;
        }
        consecutiveFailures += 1;
        if (consecutiveFailures >= STATUS_POLL_MAX_FAILURES) {
          fail("Pipeline tracking lost; backend unreachable or status invalid. Job completion not confirmed.");
        } else {
          timer = setTimeout(pollStatus, STATUS_POLL_INTERVAL_MS);
        }
      });
  }

  function armTimeout(ms: number) {
    if (streamTimer !== undefined) clearTimeout(streamTimer);
    streamTimer = setTimeout(() => controller.abort(), ms);
  }

  void (async () => {
    try {
      const url = `${BASE}/pipeline/events/${encodeURIComponent(jobId)}`;
      armTimeout(REQUEST_TIMEOUT_MS);
      const res = await fetch(url, operatorRequest(url, {
        method: "GET", headers: { Accept: "text/event-stream" }, signal: controller.signal, cache: "no-store",
      }));
      if (!res.ok) {
        if ([401, 403, 404].includes(res.status)) {
          fail(`Pipeline log unavailable (${res.status}); job completion not confirmed.`);
          return;
        }
        throw new Error("Pipeline event stream unavailable");
      }
      if (!res.body || !res.headers.get("content-type")?.startsWith("text/event-stream")) {
        throw new Error("Invalid pipeline event stream");
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let event = "";
      let data: string[] = [];
      while (!closed) {
        armTimeout(STREAM_IDLE_MS);
        const { value, done } = await reader.read();
        if (closed) return;
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        if (buffer.length > 1_000_000) throw new Error("Pipeline event too large");
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const raw of lines) {
          const line = raw.replace(/\r$/, "");
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
          else if (line === "") {
            if (closed) return;
            if (event === "done") {
              const payload: unknown = JSON.parse(data.join("\n"));
              if (!payload || typeof payload !== "object" || !("returncode" in payload) ||
                  typeof payload.returncode !== "number" || !Number.isInteger(payload.returncode)) {
                throw new Error("Invalid pipeline terminal event");
              }
              finish(payload.returncode);
              return;
            }
            if (data.length && (!event || event === "message")) onLine(data.join("\n"));
            event = "";
            data = [];
          }
        }
      }
    } catch { /* fall back to authenticated status, never anonymous access */ }
    finally {
      if (streamTimer !== undefined) clearTimeout(streamTimer);
      controller.abort();
    }
    if (!closed) {
      onDegraded?.("Pipeline log stream dropped — checking authenticated job status.");
      pollStatus();
    }
  })();

  return { close };
}

// ─── RAG ───────────────────────────────────────────────────────────────────────

/**
 * Stream a RAG query to the backend.
 * Calls onToken for each output line, onDone when a terminal SSE event arrives,
 * and onError when HTTP/transport failure, a non-zero backend return code, an
 * empty successful response, or a truncated stream would otherwise look like a
 * successful blank answer.
 */
export function streamRagQuery(
  query: string,
  onToken: (token: string) => void,
  onDone: () => void,
  onError?: (message: string) => void,
): () => void {
  let cancelled = false;

  void (async () => {
    let sawToken = false;
    let terminalSeen = false;
    let pendingEvent: string | null = null;

    function finishError(message: string) {
      if (!cancelled) onError?.(message);
      if (!cancelled) onDone();
    }

    function consumeLine(line: string): boolean {
      if (line.startsWith("event:")) {
        pendingEvent = line.slice(6).trim();
        return false;
      }
      if (line.startsWith("data:")) {
        const payload = line.slice(5).trim();
        if (pendingEvent === "done") {
          terminalSeen = true;
          let returncode: number | undefined;
          try {
            returncode = (JSON.parse(payload) as { returncode?: number }).returncode;
          } catch {
            finishError("RAG backend returned an invalid terminal status");
            return true;
          }
          if (returncode !== 0) {
            finishError(`RAG backend exited with code ${String(returncode ?? "unknown")}`);
            return true;
          }
          if (!sawToken) {
            finishError("RAG backend completed without producing output");
            return true;
          }
          if (!cancelled) onDone();
          return true;
        }
        sawToken = true;
        if (!cancelled) onToken(payload);
        return false;
      }
      if (line === "") pendingEvent = null;
      return false;
    }

    try {
      const url = `${BASE}/rag/query`;
      const res = await fetchWithTimeout(url, operatorRequest(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, top_k: 5 }),
      }));
      if (!res.ok) {
        finishError(`RAG backend returned ${res.status}`);
        return;
      }
      if (!res.body) {
        finishError("RAG backend returned no response stream");
        return;
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { value, done } = await reader.read();
        if (cancelled) return;
        buf += dec.decode(value ?? new Uint8Array(), { stream: !done });
        const lines = buf.split("\n");
        buf = lines.pop() ?? "";
        for (const line of lines) {
          if (consumeLine(line)) return;
        }
        if (done) break;
      }
      if (buf && consumeLine(buf)) return;
      if (!cancelled && !terminalSeen) {
        finishError("RAG response stream ended without terminal status");
      }
    } catch (err) {
      if (cancelled) return;
      finishError(err instanceof Error ? err.message : "RAG request failed");
    }
  })();

  return () => { cancelled = true; };
}
