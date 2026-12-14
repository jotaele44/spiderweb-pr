import { useEffect, useRef, useState } from "react";
import type { ModuleId } from "./types/priis";
import { formatModuleHash, parseModuleHash } from "./moduleHash";

/**
 * The open module, kept in step with the URL fragment and the browser history.
 *
 * - A link can open a module: `#mod=spatial` (see moduleHash.ts). A map link
 *   without `mod` still opens the map.
 * - Each switch the user makes gets its own history entry, so Back and Forward
 *   move between modules.
 * - The first render and a Back/Forward navigation rewrite the current entry in
 *   place: pushing there would undo the navigation that just happened.
 *
 * The Spatial map writes its own keys into the same fragment with replaceState,
 * so panning the map never adds history entries.
 */
export function useModuleRoute(): [ModuleId, (id: ModuleId) => void] {
  const [moduleId, setModule] = useState<ModuleId>(
    () => parseModuleHash(window.location.hash) ?? "command",
  );
  const moduleRef = useRef(moduleId);
  const causeRef = useRef<"initial" | "history" | "user">("initial");

  useEffect(() => {
    moduleRef.current = moduleId;
    const cause = causeRef.current;
    causeRef.current = "user";
    const hash = formatModuleHash(moduleId, window.location.hash);
    if (hash === window.location.hash) return;
    const url = `${window.location.pathname}${window.location.search}${hash}`;
    if (cause === "user") window.history.pushState(null, "", url);
    else window.history.replaceState(window.history.state, "", url);
  }, [moduleId]);

  useEffect(() => {
    function onPopState() {
      const next = parseModuleHash(window.location.hash) ?? "command";
      if (next === moduleRef.current) return;
      causeRef.current = "history";
      setModule(next);
    }
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  return [moduleId, setModule];
}
