import { describe, it, expect, vi, afterEach } from "vitest";

import {
  REQUEST_TIMEOUT_MS,
  fetchWithTimeout,
  getPipelineStatus,
  startPipeline,
  streamPipeline,
  stopPipeline,
} from "./client";

// These cover the failure paths that previously had no exit: a backend that
// accepts a connection but never answers, and a /pipeline/run that errors.
// Both used to leave the UI stuck — the first on "Loading PRIIS data…"
// forever, the second on a STOP button for a job that never started.

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const jsonResponse = (body: unknown, ok = true, status = 200) =>
  ({ ok, status, json: () => Promise.resolve(body) }) as unknown as Response;

describe("fetchWithTimeout", () => {
  it("rejects once the timeout elapses rather than hanging", async () => {
    vi.useFakeTimers();
    // A backend that never responds, but does honour the abort signal.
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_input: string, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      ),
    );

    const pending = fetchWithTimeout("/never-answers", {}, 50);
    const assertion = expect(pending).rejects.toThrow(/timed out after 50ms/);
    await vi.advanceTimersByTimeAsync(51);
    await assertion;
  });

  it("passes a successful response straight through", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ ok: 1 }))));
    const res = await fetchWithTimeout("/fine");
    expect(res.ok).toBe(true);
  });

  it("uses a bounded default timeout", () => {
    expect(REQUEST_TIMEOUT_MS).toBeGreaterThan(0);
    expect(REQUEST_TIMEOUT_MS).toBeLessThanOrEqual(30_000);
  });
});

describe("startPipeline", () => {
  it("throws on a non-ok response instead of returning an undefined job_id", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ detail: "boom" }, false, 500))));
    await expect(startPipeline()).rejects.toThrow(/pipeline\/run → 500/);
  });

  it("throws when the body carries no job_id", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ status: "running" }))));
    await expect(startPipeline()).rejects.toThrow(/no job_id/);
  });

  it("returns the job on success", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ job_id: "j-1", status: "running" }))));
    await expect(startPipeline()).resolves.toEqual({ job_id: "j-1", status: "running" });
  });
});

describe("authenticated pipeline stream and status fallback", () => {
  function stubDropped(statusResponse: () => Promise<Response>) {
    const fetchMock = vi.fn((url: string) =>
      url.includes("/events/") ? Promise.reject(new Error("stream dropped")) : statusResponse());
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("keeps polling without misreporting a live job as failed", async () => {
    vi.useFakeTimers();
    const fetchMock = stubDropped(() => Promise.resolve(jsonResponse({ job_id: "j-1", status: "running" })));
    const onDone = vi.fn(), onError = vi.fn(), onDegraded = vi.fn();
    const stream = streamPipeline("j-1", () => undefined, onDone, onError, onDegraded);
    await vi.advanceTimersByTimeAsync(6000);
    expect(onDegraded).toHaveBeenCalledOnce();
    expect(onError).not.toHaveBeenCalled();
    expect(onDone).not.toHaveBeenCalled();
    stream.close();
    const calls = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(6000);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });

  it("finishes only from validated terminal polling response", async () => {
    vi.useFakeTimers();
    stubDropped(() => Promise.resolve(jsonResponse({ job_id: "j-1", status: "done", returncode: 0 })));
    const onDone = vi.fn(), onError = vi.fn();
    streamPipeline("j-1", () => undefined, onDone, onError);
    await vi.advanceTimersByTimeAsync(100);
    expect(onDone).toHaveBeenCalledWith(0);
    expect(onError).not.toHaveBeenCalled();
  });

  it("reports unconfirmed tracking after repeated status failures", async () => {
    vi.useFakeTimers();
    stubDropped(() => Promise.reject(new Error("connection refused")));
    const onError = vi.fn();
    streamPipeline("j-1", () => undefined, vi.fn(), onError);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(onError).toHaveBeenCalledOnce();
    expect(onError.mock.calls[0][0]).toMatch(/unreachable.*not confirmed/);
  });

  it("does not retry anonymously or claim completion when log admission is denied", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse({}, false, 403)));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn(), onError = vi.fn();
    streamPipeline("j-1", vi.fn(), onDone, onError);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith(expect.stringContaining("403"));
    expect(onDone).not.toHaveBeenCalled();
  });

  it("parses actual CRLF SSE and does not treat truncated events as success", async () => {
    const body = 'data: first fixture\r\n\r\nevent: done\r\ndata: {"returncode":0}\r\n\r\n';
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(body, {headers: {"Content-Type": "text/event-stream"}}))));
    const onLine = vi.fn();
    const result = await new Promise<number>((resolve, reject) => {
      streamPipeline("j-1", onLine, resolve, reject);
    });
    expect(result).toBe(0);
    expect(onLine).toHaveBeenCalledWith("first fixture");
  });

  it("does not accept a malformed terminal event", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((url: string) =>
      url.includes("/events/") ? Promise.resolve(new Response('event: done\ndata: {"returncode":null}\n\n', {headers: {"Content-Type":"text/event-stream"}}))
        : Promise.resolve(jsonResponse({job_id:"j-1",status:"running"})));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn(), onDegraded = vi.fn();
    const stream = streamPipeline("j-1", vi.fn(), onDone, vi.fn(), onDegraded);
    await vi.advanceTimersByTimeAsync(3000);
    expect(onDone).not.toHaveBeenCalled();
    expect(onDegraded).toHaveBeenCalledOnce();
    stream.close();
  });
});

describe("getPipelineStatus", () => {
  it("reports the terminal state so a dropped stream can be resolved", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(jsonResponse({ job_id: "j-1", status: "done", returncode: 0 }))),
    );
    await expect(getPipelineStatus("j-1")).resolves.toMatchObject({ status: "done", returncode: 0 });
  });

  it("throws when the job is unknown to the backend", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(jsonResponse({ detail: "job not found" }, false, 404))));
    await expect(getPipelineStatus("gone")).rejects.toThrow(/404/);
  });
});

describe("verified terminal states", () => {
  it.each([
    {job_id:"j-1",status:"done"},
    {job_id:"other",status:"done",returncode:0},
    {job_id:"j-1",status:"done",returncode:7},
    {job_id:"j-1",status:"invented"},
  ])("rejects malformed status %o", async (body) => {
    vi.stubGlobal("fetch",vi.fn(() => Promise.resolve(jsonResponse(body))));
    await expect(getPipelineStatus("j-1")).rejects.toThrow("Invalid pipeline status");
  });

  it("refuses a stop response without confirmed exit", async () => {
    vi.stubGlobal("fetch",vi.fn(() => Promise.resolve(jsonResponse({job_id:"j-1",status:"terminated"}))));
    await expect(stopPipeline("j-1")).rejects.toThrow("termination not confirmed");
  });
});
