import type { VizScene } from "./vizScene";

/** The colours of viz_engine/render_3d.py; lines there cannot be dashed as on the maps. */
const LINE_KEY = [
  ["Observed", "#1f78b4"],
  ["Modeled", "#7b3fb0"],
  ["Inferred", "#c77700"],
  ["Unknown", "#888888"],
  ["Well depth", "#7f2704"],
] as const;

/**
 * What must stay on the picture itself, so a screenshot carries it: that the
 * render failed, the exaggeration, and that a drawn line proves nothing.
 */
export function VizSceneOverlay({ scene, broken, onClose }: { scene: VizScene; broken: boolean; onClose: () => void }) {
  return (
    <div className="recon-overlay" data-testid="viz-scene-overlay">
      <div className="recon-caption viz-scene-caption">
        {scene.failed && (
          <strong className="viz-scene-failed" role="alert">
            VALIDATION FAILED - NOT FOR PUBLICATION: {scene.failedCodes.join(", ")}
          </strong>
        )}
        {broken && <span role="alert">The 3D scene could not be drawn.</span>}
        <span className="recon-title">{scene.snapshotId}</span>
        <span>Vertical exaggeration {scene.verticalExaggeration}×</span>
        <ul className="viz-scene-key" aria-label="Line colours">
          {LINE_KEY.map(([label, color]) => (
            <li key={label}>
              <span style={{ background: color }} aria-hidden="true" />
              {label}
            </li>
          ))}
        </ul>
        <span>A drawn line is not evidence of a connection.</span>
        <span className="recon-disclaimer">
          Heights above {scene.verticalDatum}, no geoid offset applied: not a survey position.
        </span>
        <span className="recon-disclaimer">render_id {scene.renderId.slice(0, 16)}</span>
        <button type="button" className="act" onClick={onClose}>Close 3D scene</button>
      </div>
    </div>
  );
}
