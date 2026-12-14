import type { ReactNode } from "react";

/** DOM ids shared by a panel and the launcher button that controls it. */
export const overlayPanelId = (id: string): string => `overlay-panel-${id}`;
export const overlayToggleId = (id: string): string => `overlay-toggle-${id}`;

/**
 * One floating panel over the map (spatial-first profile, federation GUI
 * standard 4.1).
 *
 * The body stays mounted while closed so its state survives, and the closed
 * panel is `hidden` and `inert`: nothing in it can take focus or be read.
 * Closing from the panel's own button returns focus to the launcher button
 * that opened it. The panel is not modal; the map around it stays usable.
 */
export function OverlayPanel({
  id,
  title,
  open,
  onClose,
  children,
}: {
  id: string;
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <section
      className="ov-panel"
      id={overlayPanelId(id)}
      aria-label={title}
      data-open={open}
      hidden={!open}
      inert={!open || undefined}
    >
      <div className="ov-panel-head">
        <span className="ov-panel-title">{title}</span>
        <button
          type="button"
          className="ov-panel-close"
          aria-label={`Close ${title}`}
          onClick={() => {
            onClose();
            document.getElementById(overlayToggleId(id))?.focus();
          }}
        >
          ×
        </button>
      </div>
      <div className="ov-panel-body">{children}</div>
    </section>
  );
}

/** Launcher button for one panel: a pressed-state toggle tied to its panel. */
export function OverlayToggle({
  id,
  label,
  open,
  onToggle,
  disabled,
  title,
}: {
  id: string;
  label: string;
  open: boolean;
  onToggle: () => void;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <button
      type="button"
      className="act"
      id={overlayToggleId(id)}
      data-on={open}
      aria-pressed={open}
      aria-controls={overlayPanelId(id)}
      disabled={disabled}
      title={title}
      onClick={onToggle}
    >
      {label}
    </button>
  );
}
