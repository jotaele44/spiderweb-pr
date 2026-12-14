import { useCallback, useEffect, useMemo, useState } from "react";

/**
 * Open/closed state for a set of overlay panels (spatial-first profile,
 * federation GUI standard 4.1 rules 6 and 8).
 *
 * - Every panel starts closed unless storage says otherwise.
 * - Each panel opens and closes on its own, and the choice is remembered.
 * - In `exclusive` mode (small screens, one bottom sheet at a time) opening a
 *   panel closes the others.
 */

export interface OverlayLayout<Id extends string> {
  isOpen: (id: Id) => boolean;
  anyOpen: boolean;
  toggle: (id: Id) => void;
  open: (id: Id) => void;
  close: (id: Id) => void;
  closeAll: () => void;
}

type OpenState<Id extends string> = Partial<Record<Id, boolean>>;

function readState<Id extends string>(
  storageKey: string,
  ids: readonly Id[],
  legacy?: Partial<Record<Id, string>>,
): OpenState<Id> {
  const state: OpenState<Id> = {};
  let stored: Record<string, unknown> = {};
  try {
    const raw = localStorage.getItem(storageKey);
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    if (parsed && typeof parsed === "object") stored = parsed as Record<string, unknown>;
  } catch {
    // Unreadable or corrupt storage: fall back to every panel closed.
  }
  for (const id of ids) {
    const value = stored[id];
    if (typeof value === "boolean") {
      state[id] = value;
      continue;
    }
    // A panel that used to have its own "<name>_collapsed" key keeps an
    // explicit earlier choice. No stored choice means closed.
    const legacyKey = legacy?.[id];
    if (legacyKey) {
      try {
        if (localStorage.getItem(legacyKey) === "false") state[id] = true;
      } catch {
        // Same fallback as above.
      }
    }
  }
  return state;
}

export function useOverlayLayout<Id extends string>(
  storageKey: string,
  ids: readonly Id[],
  options: { exclusive?: boolean; legacyCollapsedKeys?: Partial<Record<Id, string>> } = {},
): OverlayLayout<Id> {
  const { exclusive = false, legacyCollapsedKeys } = options;
  const [state, setState] = useState<OpenState<Id>>(() => readState(storageKey, ids, legacyCollapsedKeys));

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(state));
      for (const [id, key] of Object.entries(legacyCollapsedKeys ?? {}) as [Id, string][]) {
        localStorage.setItem(key, String(!state[id]));
      }
    } catch {
      // Storage full or blocked: the layout still works for this visit.
    }
  }, [state, storageKey, legacyCollapsedKeys]);

  // Entering exclusive mode with several panels open keeps only the first.
  const [wasExclusive, setWasExclusive] = useState(exclusive);
  if (wasExclusive !== exclusive) {
    setWasExclusive(exclusive);
    if (exclusive) {
      const first = ids.find((id) => state[id]);
      if (first && ids.some((id) => id !== first && state[id])) setState({ [first]: true } as OpenState<Id>);
    }
  }

  const set = useCallback(
    (id: Id, next: boolean | ((current: boolean) => boolean)) => {
      setState((current) => {
        const value = typeof next === "function" ? next(Boolean(current[id])) : next;
        if (value && exclusive) return { [id]: true } as OpenState<Id>;
        return { ...current, [id]: value };
      });
    },
    [exclusive],
  );

  return useMemo(
    () => ({
      isOpen: (id: Id) => Boolean(state[id]),
      anyOpen: ids.some((id) => state[id]),
      toggle: (id: Id) => set(id, (current) => !current),
      open: (id: Id) => set(id, true),
      close: (id: Id) => set(id, false),
      closeAll: () => setState({}),
    }),
    [state, ids, set],
  );
}
