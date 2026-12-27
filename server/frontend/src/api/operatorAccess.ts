import { API_BASE } from "../config";

const KEY = "spiderweb_operator_session";
const valid = (value: string | null): value is string =>
  value !== null && /^[A-Za-z0-9_-]{32,256}$/.test(value);

// A launcher credential belongs only to the admitted app backend. Separate
// Vite development is supported only between loopback origins.
function admittedBase(page: URL, base: string = API_BASE): URL | null {
  try {
    const api = new URL(base || page.origin, page.origin);
    const loopback = (u: URL) => ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
    if (api.username || api.password || !["http:", "https:"].includes(api.protocol)) return null;
    if (api.origin === page.origin || (loopback(api) && loopback(page))) return api;
  } catch { /* malformed backend configuration fails closed */ }
  return null;
}

let credential: string | null = null;
let boundOrigin: string | null = null;

/** Shared launcher ?write_token= handoff; no localStorage, no automatic mint. */
export function initializeOperatorAccess(): void {
  credential = null;
  boundOrigin = null;
  const page = new URL(window.location.href);
  const api = admittedBase(page);
  const values = page.searchParams.getAll("write_token");
  if (values.length) {
    page.searchParams.delete("write_token");
    // Never retain the credential if its launch URL could not be scrubbed.
    try { window.history.replaceState(window.history.state, "", page); }
    catch { return; }
    try { window.sessionStorage.removeItem(KEY); } catch { /* capability may be absent */ }
    if (!api || values.length !== 1 || !valid(values[0])) return;
    credential = values[0];
    boundOrigin = api.origin;
    try { window.sessionStorage.setItem(KEY, JSON.stringify({ origin: boundOrigin, token: credential })); }
    catch { /* current page can still use its in-memory credential */ }
    return;
  }
  if (!api) return;
  try {
    const saved: unknown = JSON.parse(window.sessionStorage.getItem(KEY) ?? "null");
    if (saved && typeof saved === "object" && "origin" in saved && "token" in saved &&
        saved.origin === api.origin && typeof saved.token === "string" && valid(saved.token)) {
      credential = saved.token;
      boundOrigin = api.origin;
    }
  } catch { /* no usable session credential */ }
}

/** Only execution calls opt into this helper, not GIS reads or generic fetch. */
export function operatorRequest(input: string, init: RequestInit): RequestInit {
  const headers = new Headers(init.headers);
  headers.delete("Authorization");
  try {
    const url = new URL(input, window.location.origin);
    if (credential && url.origin === boundOrigin) {
      headers.set("Authorization", `Bearer ${credential}`);
    }
  } catch { /* no credential on malformed targets */ }
  return { ...init, headers, redirect: "error", referrerPolicy: "no-referrer" };
}
