import { useState } from "react";

import type { LayerDef, LayerGroup } from "./layerAdapter";

export type LayerStatus = "idle" | "loading" | "source-ready" | "loaded" | "error";

export function layerStatusText(enabled: boolean, status?: LayerStatus): string {
  if (!enabled) return "off";
  if (status === "loading") return "loading…";
  if (status === "source-ready") return "source ready";
  if (status === "loaded") return "rendered";
  if (status === "error") return "error";
  return "on";
}

function rowStatus(def: LayerDef, on: boolean, status?: LayerStatus): string {
  // A catalog layer with no data file here still toggles (the backend answers
  // with an empty collection); say so instead of a bare "off"/"rendered".
  if (!def.builtin && def.dataAvailable === false) return on && status === "error" ? "error" : "no data";
  return layerStatusText(on, status);
}

/**
 * The catalog's layers as a tree: one collapsible group per category, one
 * toggle per layer. Groups holding only catalog layers start collapsed, so the
 * panel opens looking as it did before the catalog drove it.
 */
export function LayerTree({
  groups,
  layers,
  status,
  drawable,
  onToggle,
}: {
  groups: LayerGroup[];
  layers: Record<string, boolean>;
  status: Record<string, LayerStatus | undefined>;
  /** false in 3D mode, where catalog layers are not drawn. */
  drawable: boolean;
  onToggle: (layerId: string) => void;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  return (
    <>
      {groups.map((group) => {
        const hasBuiltin = group.layers.some((def) => def.builtin);
        const isOpen = open[group.category] ?? hasBuiltin;
        const onCount = group.layers.filter((def) => layers[def.id]).length;
        return (
          <div key={group.category} className="layer-group">
            <button
              className="linklike"
              aria-expanded={isOpen}
              onClick={() => setOpen((current) => ({ ...current, [group.category]: !isOpen }))}
            >
              {isOpen ? "▾" : "▸"} {group.category} ({onCount}/{group.layers.length})
            </button>
            {isOpen &&
              group.layers.map((def) => {
                const on = layers[def.id] ?? false;
                const layerStatus = on ? status[def.id] : undefined;
                return (
                  <button
                    key={def.id}
                    className="navbtn"
                    data-active={on}
                    data-status={layerStatus}
                    aria-pressed={on}
                    disabled={!def.builtin && !drawable}
                    title={def.blockedReason ?? undefined}
                    onClick={() => onToggle(def.id)}
                  >
                    <span>{def.title}</span>
                    <span>{rowStatus(def, on, layerStatus)}</span>
                  </button>
                );
              })}
          </div>
        );
      })}
    </>
  );
}
