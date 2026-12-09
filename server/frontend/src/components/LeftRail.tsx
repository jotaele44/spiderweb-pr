import { useEffect, useRef, useState, type CSSProperties } from "react";
import type { ModuleId, PriisData, Selection } from "../types/priis";
import { TierBadge, Pill, sourceStatusTone } from "./Badges";
import { RailSection } from "./RailSection";
import { OPACITY_DEFAULT, OPACITY_MAX, OPACITY_MIN } from "../lib/glassRail";

const PRIMARY_COUNT = 3;

const modules: { id: ModuleId; label: string; code: string }[] = [
  { id: "command", label: "Command", code: "00" },
  { id: "finance", label: "Finance", code: "01" },
  { id: "spatial", label: "Spatial", code: "02" },
  { id: "anomaly", label: "Anomaly", code: "03" },
  { id: "graph", label: "Graph", code: "04" },
  { id: "query", label: "Query", code: "05" }
];

export function LeftRail({
  data,
  moduleId,
  setModule,
  activeInvestigation,
  setActiveInvestigation,
  setSelection,
  open = true,
  mobile = false,
  opacity = OPACITY_DEFAULT,
  setOpacity,
  onClose
}: {
  data: PriisData;
  moduleId: ModuleId;
  setModule: (id: ModuleId) => void;
  activeInvestigation: string;
  setActiveInvestigation: (id: string) => void;
  setSelection: (selection: Selection) => void;
  /** Glass sidebar state, owned by App. Defaults keep the rail standalone-usable. */
  open?: boolean;
  mobile?: boolean;
  opacity?: number;
  setOpacity?: (value: number) => void;
  onClose?: () => void;
}) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const touchX = useRef<number | null>(null);
  // Choosing a destination dismisses the full-screen overlay on a phone.
  const done = () => { if (mobile) onClose?.(); };

  useEffect(() => {
    if (open && mobile) closeRef.current?.focus();
  }, [open, mobile]);

  const hidden = !open;
  return (
    <aside
      className="rail"
      id="app-rail"
      aria-label="Workbench navigation"
      data-open={open}
      style={{ "--fd-sidebar-opacity": opacity } as CSSProperties}
      aria-hidden={hidden || undefined}
      inert={hidden || undefined}
      onTouchStart={(event) => {
        // A drag that starts on the opacity slider (or another field) adjusts it; it never dismisses.
        const field = (event.target as Element).closest?.('input, select, textarea, [role="slider"]');
        touchX.current = field ? null : event.touches[0]?.clientX ?? null;
      }}
      onTouchEnd={(event) => {
        const start = touchX.current;
        touchX.current = null;
        if (mobile && start !== null && start - (event.changedTouches[0]?.clientX ?? start) >= 60) onClose?.();
      }}
    >
      <div className="rail-scroll">
      {mobile && (
        <button ref={closeRef} type="button" className="rail-close" aria-label="Close navigation" onClick={onClose}>×</button>
      )}
      <RailSection title="Modules">
        {modules.map((mod, index) => (
          <button
            key={mod.id}
            className={index < PRIMARY_COUNT ? "navbtn navbtn-primary" : "navbtn"}
            data-active={mod.id === moduleId}
            style={{ "--i": Math.min(index, 8) } as CSSProperties}
            onClick={() => { setModule(mod.id); done(); }}
          >
            <span>{mod.label}</span><span className="mono">{mod.code}</span>
          </button>
        ))}
      </RailSection>

      <RailSection title="Investigations" isEmpty={data.investigations.length === 0} empty="No investigations">
        {data.investigations.map((inv) => (
          <button
            key={inv.id}
            className="navbtn"
            data-active={inv.id === activeInvestigation}
            aria-pressed={inv.id === activeInvestigation}
            onClick={() => { setActiveInvestigation(inv.id); setSelection({ kind: "investigation", id: inv.id }); done(); }}
          >
            <span>{inv.id}</span><span>{inv.status}</span>
          </button>
        ))}
      </RailSection>

      <RailSection title="Sources" isEmpty={data.sources.length === 0} empty="No sources reporting">
        {data.sources.map((source) => (
          <button className="source-row" key={source.id} onClick={() => { setSelection({ kind: "source", id: source.id }); done(); }}>
            <span>{source.name}</span>
            <span className="row"><TierBadge tier={source.tier} /><Pill tone={sourceStatusTone(source.status)}>{source.status}</Pill></span>
          </button>
        ))}
      </RailSection>

      <RailSection title="Watchlist" isEmpty={data.watchlist.length === 0} empty="Watchlist empty">
        {data.watchlist.map((item) => (
          <button key={`${item.kind}-${item.id}`} className="navbtn" onClick={() => { setSelection(item); done(); }}>
            <span>{item.kind}</span><span className="mono">{item.id}</span>
          </button>
        ))}
      </RailSection>
      </div>

      {setOpacity && (
        <div className="rail-dock">
          {settingsOpen && (
            <div className="rail-settings" role="group" aria-label="Sidebar settings">
              <label htmlFor="rail-opacity">Sidebar opacity</label>
              <input
                id="rail-opacity"
                type="range"
                min={Math.round(OPACITY_MIN * 100)}
                max={Math.round(OPACITY_MAX * 100)}
                value={Math.round(opacity * 100)}
                aria-valuetext={`${Math.round(opacity * 100)} %`}
                onChange={(event) => setOpacity(Number(event.target.value) / 100)}
              />
              <button type="button" className="tab" onClick={() => setOpacity(OPACITY_DEFAULT)}>Reset</button>
            </div>
          )}
          <button
            type="button"
            className="rail-pill"
            aria-label="Sidebar settings"
            aria-expanded={settingsOpen}
            onClick={() => setSettingsOpen((value) => !value)}
          >
            ⚙
          </button>
        </div>
      )}
    </aside>
  );
}
