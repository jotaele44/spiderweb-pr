import { SwipeDivider } from "../imagery/SwipeDivider";
import { formatDay } from "./dates";
import { ModelCaption } from "./ModelSection";
import { SourceList } from "./SourceList";
import type { ReconstructionController } from "./useReconstruction";

/**
 * What is always on the picture itself: the date, that it is a reconstruction,
 * and that a made-up site is made up. A screenshot carries them too. The text and
 * sources of the step join them where the map is wide enough; the panel always
 * has them.
 */
export function ReconstructionOverlay({ controller }: { controller: ReconstructionController }) {
  const { site, step, compareDay, compareStep, dateLabel, split } = controller;
  if (!site || !step) return null;

  return (
    <div className="recon-overlay" data-testid="reconstruction-overlay">
      {compareDay !== null && (
        <div className="recon-swipe">
          <span className="recon-side" data-side="left" style={{ right: `calc(${100 - split}% + 14px)`, maxWidth: `max(0px, calc(${split}% - 18px))` }}>{formatDay(compareDay)}</span>
          <span className="recon-side" data-side="right" style={{ left: `calc(${split}% + 14px)`, maxWidth: `max(0px, calc(${100 - split}% - 18px))` }}>{dateLabel}</span>
          <SwipeDivider split={split} onSplit={controller.setSplit} label="Reconstruction comparison divider" />
        </div>
      )}
      <div className="recon-caption" data-land={Boolean(site.land)}>
        {site.synthetic && <strong className="recon-synthetic">Made-up demo, not a real place</strong>}
        <div role="status">
          <span className="recon-date">{compareDay === null ? dateLabel : `Left: ${formatDay(compareDay)} · Right: ${dateLabel}`}</span>
          <span className="recon-title">{compareDay === null ? step.title : `Right: ${step.title}`}</span>
          {step.measure && (
            <span className="recon-measure">
              {compareDay !== null && <span>Right: </span>}<strong>{Math.round(step.measure.toM - step.measure.fromM)} m</strong>
              {" "}{Math.round((step.measure.toM - step.measure.fromM) / 0.3048)} ft <span className="recon-measure-label">· {step.measure.label}</span>
            </span>
          )}
        </div>
        <span className="recon-disclaimer">Digital reconstruction, geometry approximate</span>
        {site.land && <span className="recon-disclaimer recon-legend">Rock boundaries: solid line mapped, dashed line estimated, grey not known</span>}
        <ModelCaption controller={controller} />
        <p>{step.description}</p>
        {controller.plannedShown && <span className="recon-planned">Blue: planned, not built</span>}
        {controller.groundIssues.map((issue) => <span key={issue} className="recon-ground-issue">{issue}</span>)}
        <SourceList site={site} ids={step.sources} label={compareDay === null ? "Current step sources" : "Right step sources"} />
        {compareDay !== null && compareStep && (
          <div className="recon-left-evidence">
            <span className="recon-title">Left: {compareStep.title}</span>
            {compareStep.measure && (
              <span className="recon-measure">
                Left: <strong>{Math.round(compareStep.measure.toM - compareStep.measure.fromM)} m</strong>
                {" "}{Math.round((compareStep.measure.toM - compareStep.measure.fromM) / 0.3048)} ft <span className="recon-measure-label">· {compareStep.measure.label}</span>
              </span>
            )}
            <SourceList site={site} ids={compareStep.sources} label="Left step sources" />
          </div>
        )}
      </div>
    </div>
  );
}
