import { afterEach, describe, expect, it, vi } from "vitest";
import { readPreference, writePreference, readSessionPreference, saveShellSession } from "./shellPreferences";

const descriptor = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
afterEach(() => {
  if (descriptor) Object.defineProperty(globalThis, "localStorage", descriptor);
  else Reflect.deleteProperty(globalThis, "localStorage");
});

function setBinding(value: unknown) {
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value });
}

function store(initial: Record<string, string> = {}) {
  const items = new Map(Object.entries(initial));
  return {
    items,
    getItem: vi.fn((key: string) => items.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => { items.set(key,value); }),
    removeItem: vi.fn((key: string) => { items.delete(key); }),
  };
}

describe("shell device preference capability", () => {
  it("returns defaults and does not throw if the binding is absent", () => {
    setBinding(undefined);
    expect(readPreference("theme")).toBeNull();
    expect(writePreference("theme","dark")).toBe(false);
    expect(readSessionPreference("priis_cursor")).toBe("");
    expect(saveShellSession("x","y")).toBe(false);
  });
  it("catches the access getter before attempting any reads or writes", () => {
    Object.defineProperty(globalThis,"localStorage",{configurable:true,get(){throw new DOMException("denied","SecurityError")}});
    expect(readPreference("theme")).toBeNull();
    expect(writePreference("theme","dark")).toBe(false);
    expect(saveShellSession("x","y")).toBe(false);
  });
  it("does not write when storage reads fail", () => {
    const storage = store();
    storage.getItem.mockImplementation(() => { throw new Error("unreadable"); });
    setBinding(storage);
    expect(writePreference("theme","dark")).toBe(false);
    expect(saveShellSession("x","y")).toBe(false);
    expect(storage.setItem).not.toHaveBeenCalled();
  });
  it("retains stale bytes and marker when the initial session write is denied", () => {
    const storage = store({priis_storage_version:"old",priis_investigation:"old-id",priis_cursor:"old-date"});
    storage.setItem.mockImplementation(() => { throw new Error("quota"); });
    setBinding(storage);
    expect(readSessionPreference("priis_investigation")).toBe("");
    expect(saveShellSession("new-id","new-date")).toBe(false);
    expect(storage.removeItem).not.toHaveBeenCalled();
    expect(Object.fromEntries(storage.items)).toEqual({priis_storage_version:"old",priis_investigation:"old-id",priis_cursor:"old-date"});
  });
  it("does not certify a silent no-op or change the old marker", () => {
    const storage = store({priis_storage_version:"old",priis_investigation:"old-id"});
    storage.setItem.mockImplementation(() => undefined);
    setBinding(storage);
    expect(writePreference("theme","dark")).toBe(false);
    expect(saveShellSession("new-id","x")).toBe(false);
    expect(storage.items.get("priis_storage_version")).toBe("old");
  });
  it("preserves matching session values and writes only changed keys", () => {
    const storage = store({priis_storage_version:"1",priis_investigation:"old-id",priis_cursor:"old-date"});
    setBinding(storage);
    expect(readSessionPreference("priis_cursor")).toBe("old-date");
    expect(saveShellSession("old-id","old-date")).toBe(true);
    expect(storage.setItem).not.toHaveBeenCalled();
    expect(saveShellSession("new-id","old-date")).toBe(true);
    expect(storage.setItem).toHaveBeenCalledTimes(1);
    expect(readSessionPreference("priis_investigation")).toBe("new-id");
  });
});
