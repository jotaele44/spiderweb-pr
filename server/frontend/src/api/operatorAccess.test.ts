import { afterEach, describe, expect, it, vi } from "vitest";
import { initializeOperatorAccess, operatorRequest } from "./operatorAccess";
import { API_BASE } from "../config";
import { startPipeline, stopPipeline } from "./client";

const token = "t".repeat(40);
const target = new URL(`${API_BASE}/pipeline/run`, window.location.origin).href;
const sessionKey = "spiderweb_operator_session";
function launch(query: string) {
  window.history.replaceState({}, "", `/${query}#mod=command`);
  initializeOperatorAccess();
}
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
  window.history.replaceState({}, "", "/");
  initializeOperatorAccess();
});

describe("operator launcher credential", () => {
  it("scrubs the URL, keeps hash and unrelated query, uses only session storage", () => {
    launch(`?tab=x&write_token=${token}`);
    expect(window.location.search).toBe("?tab=x");
    expect(window.location.hash).toBe("#mod=command");
    expect(window.localStorage.getItem(sessionKey)).toBeNull();
    expect(new Headers(operatorRequest(target, {}).headers).get("Authorization")).toBe(`Bearer ${token}`);
    expect(operatorRequest(target, {}).redirect).toBe("error");
    initializeOperatorAccess();
    expect(new Headers(operatorRequest(target, {}).headers).get("Authorization")).toBe(`Bearer ${token}`);
  });
  it("does not transmit to a different origin or retain a malformed replacement", () => {
    launch(`?write_token=${token}`);
    expect(new Headers(operatorRequest("https://example.invalid/write", {}).headers).has("Authorization")).toBe(false);
    launch("?write_token=short");
    expect(new Headers(operatorRequest(target, {}).headers).has("Authorization")).toBe(false);
    expect(window.sessionStorage.getItem(sessionKey)).toBeNull();
  });
  it("rejects duplicate launch credentials, including identical values", () => {
    launch(`?write_token=${token}&write_token=${token}`);
    expect(window.location.search).toBe("");
    expect(new Headers(operatorRequest(target, {}).headers).has("Authorization")).toBe(false);
  });
  it("uses memory if session storage is denied, without writing localStorage", () => {
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("denied", "SecurityError"); });
    launch(`?write_token=${token}`);
    expect(new Headers(operatorRequest(target, {}).headers).get("Authorization")).toBe(`Bearer ${token}`);
    expect(write).toHaveBeenCalledOnce();
    expect(window.localStorage.getItem(sessionKey)).toBeNull();
    initializeOperatorAccess();
    expect(new Headers(operatorRequest(target, {}).headers).has("Authorization")).toBe(false);
  });
  it("sends a credential on the actual run and stop calls; failed stop is not reported as success", async () => {
    launch(`?write_token=${token}`);
    const fetchMock = vi.fn<(input: string, init: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(new Response(JSON.stringify({ job_id: "one", status: "running" })))
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(startPipeline()).resolves.toMatchObject({ job_id: "one" });
    await expect(stopPipeline("one")).rejects.toThrow("401");
    for (const [, init] of fetchMock.mock.calls) {
      expect(new Headers(init.headers).get("Authorization")).toBe(`Bearer ${token}`);
      expect(init.redirect).toBe("error");
    }
  });
});
