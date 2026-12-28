/** Best-effort device preferences, not user data or an authorization store.
 * Some native webviews expose no localStorage binding, or throw on access.
 * Never install a synthetic Storage implementation or claim durable writes.
 */
const SESSION_VERSION = "1";

export function readPreference(key: string): string | null {
  try {
    return globalThis.localStorage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function writeChecked(storage: Storage, key: string, value: string): boolean {
  const before = storage.getItem(key);
  if (before !== value) storage.setItem(key, value);
  return storage.getItem(key) === value;
}

export function writePreference(key: string, value: string): boolean {
  try {
    const storage = globalThis.localStorage;
    return Boolean(storage && writeChecked(storage, key, value));
  } catch {
    return false;
  }
}

export function readSessionPreference(key: "priis_investigation" | "priis_cursor"): string {
  try {
    const storage = globalThis.localStorage;
    if (storage?.getItem("priis_storage_version") !== SESSION_VERSION) return "";
    return storage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

/** Initialize or update the existing versioned shell session without deleting
 * old values before we know writes work; the version marker comes last.
 * Failed/denied storage remains session-only. No fallback is injected globally.
 */
export function saveShellSession(investigation: string, cursor: string): boolean {
  try {
    const storage = globalThis.localStorage;
    if (!storage) return false;
    // If either write is denied or a no-op, do not advance the schema marker.
    return writeChecked(storage, "priis_investigation", investigation)
      && writeChecked(storage, "priis_cursor", cursor)
      && writeChecked(storage, "priis_storage_version", SESSION_VERSION);
  } catch {
    return false;
  }
}
