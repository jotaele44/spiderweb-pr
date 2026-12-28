import { DAY_MS, formatDay, toISODay } from "./dates";
import { LandSection } from "./LandSection";
import { ModelSection } from "./ModelSection";
import { SourceList } from "./SourceList";
import type { Certainty } from "./site";
import type { ReconstructionController } from "./useReconstruction";

const CERTAINTY_TEXT: Record<Certainty, string> = {
  documented: "documented",
  inferred: "inferred",
  planned: "planned, not built",
};

/** Controls of the Reconstruction tool. */
export function ReconstructionPanel({ controller }: { controller: ReconstructionController }) {
  const { catalog, site, range, day, compareDay } = controller;
  const pickCompareDay = (value: string) => {
    const picked = Date.parse(`${value}T00:00:00Z`);
    if (!Number.isNaN(picked)) controller.setCompareDay(picked);
  };

  return (
    <section className="recon-panel" aria-label="Site reconstruction">
      {catalog.refused.map(({ file, reason }) => (
        <div key={file} className="imagery-inline-error" role="alert">
          <span>Site file {file} was refused: {reason}</span>
        </div>
      ))}
      {!site ? <p className="subtle">No reconstruction site is available.</p> : (
        <>
          <label className="imagery-field">
            <span>Site</span>
            <select value={site.id} onChange={(event) => controller.selectSite(event.target.value)}>
              {catalog.sites.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </select>
          </label>

          <div className="recon-transport">
            <button
              className="act"
              disabled={controller.stepIndex === 0}
              onClick={() => controller.goToStep(controller.stepIndex - 1)}
            >
              Previous
            </button>
            <button className="act" data-on={controller.playing} onClick={() => controller.setPlaying(!controller.playing)}>
              {controller.playing ? "Pause" : "Play"}
            </button>
            <button
              className="act"
              disabled={controller.stepIndex === site.steps.length - 1}
              onClick={() => controller.goToStep(controller.stepIndex + 1)}
            >
              Next
            </button>
            <button className="act" onClick={controller.refocus}>Show site</button>
          </div>

          <label className="imagery-field">
            <span>Date · {controller.dateLabel}</span>
            <input
              type="range"
              min={range.start}
              max={range.end}
              step={DAY_MS}
              value={day}
              aria-valuetext={controller.dateLabel}
              onChange={(event) => controller.setDay(Number(event.target.value))}
            />
          </label>

          <ol className="recon-steps" aria-label="Steps">
            {site.steps.map((step, index) => (
              <li key={step.id}>
                <button
                  className="navbtn"
                  data-active={index === controller.stepIndex}
                  aria-current={index === controller.stepIndex ? "step" : undefined}
                  onClick={() => controller.goToStep(index)}
                >
                  <span>{step.title}</span>
                  <span>{step.date.label}</span>
                </button>
                {index === controller.stepIndex && (
                  <div className="recon-step-text">
                    <p>{step.description}</p>
                    <SourceList site={site} ids={step.sources} />
                  </div>
                )}
              </li>
            ))}
          </ol>

          <label className="recon-check">
            <input type="checkbox" checked={controller.follow} onChange={(event) => controller.setFollow(event.target.checked)} />
            {site.land ? "Move the camera and the slice with each step" : "Move the camera with each step"}
          </label>
          <label className="recon-check">
            <input
              type="checkbox"
              checked={compareDay !== null}
              onChange={(event) => controller.setCompareDay(event.target.checked ? range.start : null)}
            />
            Compare with an earlier or later date
          </label>
          {compareDay !== null && (
            <label className="imagery-field">
              <span>Left of the divider · {formatDay(compareDay)}</span>
              <input
                type="date"
                min={toISODay(range.start)}
                max={toISODay(range.end)}
                value={toISODay(compareDay)}
                onChange={(event) => pickCompareDay(event.target.value)}
              />
            </label>
          )}

          {site.land && <LandSection controller={controller} site={site} />}

          <ModelSection controller={controller} />

          <h2>Standing on this date</h2>
          <ul className="recon-structures">
            {controller.visible.map(({ structure, state, timingUncertain }) => (
              <li key={`${structure.id}/${state.label}`} data-certainty={state.certainty}>
                <strong>{structure.name}</strong>: {state.label}
                <span className="recon-certainty">
                  {CERTAINTY_TEXT[state.certainty]}{timingUncertain ? ` · timing uncertain (${state.from.label})` : ""}
                </span>
                <SourceList site={site} ids={state.sources} />
              </li>
            ))}
          </ul>
          <p className="subtle">{controller.groundNote}.</p>
        </>
      )}
    </section>
  );
}
