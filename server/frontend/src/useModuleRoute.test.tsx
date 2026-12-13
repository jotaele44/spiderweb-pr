import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { useModuleRoute } from "./useModuleRoute";

function go(hash: string) {
  window.history.replaceState(null, "", `/${hash}`);
}

/** What the browser does on Back/Forward: the URL changes, then popstate fires. */
function navigateTo(hash: string) {
  go(hash);
  act(() => {
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
}

describe("useModuleRoute", () => {
  let push: MockInstance<typeof window.history.pushState>;
  let replace: MockInstance<typeof window.history.replaceState>;

  beforeEach(() => {
    go("");
    push = vi.spyOn(window.history, "pushState");
    replace = vi.spyOn(window.history, "replaceState");
  });
  afterEach(() => {
    vi.restoreAllMocks();
    go("");
  });

  it("opens the module named in the link and does not add a history entry", () => {
    go("#mod=finance");
    const { result } = renderHook(() => useModuleRoute());
    expect(result.current[0]).toBe("finance");
    expect(push).not.toHaveBeenCalled();
  });

  it("writes the default module into the address bar without pushing", () => {
    const { result } = renderHook(() => useModuleRoute());
    expect(result.current[0]).toBe("command");
    expect(window.location.hash).toBe("#mod=command");
    expect(push).not.toHaveBeenCalled();
  });

  it("pushes one entry per switch and keeps the map keys", () => {
    go("#mod=spatial&map=16.00/18.46550/-66.11670/0/0&eri=pre_event_2022_cb2201a");
    const { result } = renderHook(() => useModuleRoute());
    act(() => result.current[1]("finance"));
    expect(push).toHaveBeenCalledTimes(1);
    expect(window.location.hash).toBe(
      "#mod=finance&map=16.00/18.46550/-66.11670/0/0&eri=pre_event_2022_cb2201a",
    );
    act(() => result.current[1]("graph"));
    expect(push).toHaveBeenCalledTimes(2);
    // Selecting the module that is already open adds nothing.
    act(() => result.current[1]("graph"));
    expect(push).toHaveBeenCalledTimes(2);
  });

  it("follows Back and Forward without pushing again", () => {
    const { result } = renderHook(() => useModuleRoute());
    act(() => result.current[1]("finance"));
    expect(push).toHaveBeenCalledTimes(1);
    navigateTo("#mod=command");
    expect(result.current[0]).toBe("command");
    navigateTo("#mod=finance");
    expect(result.current[0]).toBe("finance");
    expect(push).toHaveBeenCalledTimes(1);
  });

  it("does not push when Back lands on a fragment in another key order", () => {
    const { result } = renderHook(() => useModuleRoute());
    act(() => result.current[1]("finance"));
    push.mockClear();
    replace.mockClear();
    // The map writer puts its own keys first; the entry still means Spatial.
    navigateTo("#map=16.00/18.46550/-66.11670/0/0&mod=spatial");
    expect(result.current[0]).toBe("spatial");
    expect(push).not.toHaveBeenCalled();
    // The next real switch is pushed again.
    act(() => result.current[1]("query"));
    expect(push).toHaveBeenCalledTimes(1);
  });

  it("treats an old map link reached through history as Spatial, and junk as Command", () => {
    const { result } = renderHook(() => useModuleRoute());
    navigateTo("#eri=pre_event_2022_cb2201a");
    expect(result.current[0]).toBe("spatial");
    navigateTo("#mod=bogus");
    expect(result.current[0]).toBe("command");
  });

  it("ignores a popstate that leaves the module unchanged, then still pushes the next switch", () => {
    go("#mod=spatial");
    const { result } = renderHook(() => useModuleRoute());
    navigateTo("#mod=spatial&map=12.00/18.20000/-66.40000/0/0");
    expect(result.current[0]).toBe("spatial");
    act(() => result.current[1]("anomaly"));
    expect(push).toHaveBeenCalledTimes(1);
  });

  it("stops listening when unmounted", () => {
    const { result, unmount } = renderHook(() => useModuleRoute());
    unmount();
    navigateTo("#mod=finance");
    expect(result.current[0]).toBe("command");
  });
});
