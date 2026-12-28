import { DAY_MS, formatDay, toISODay } from "./dates";
import type { VisibleState } from "./timeline";
import type { Certainty, ReconstructionSite } from "./site";
import type { ReconstructionController } from "./useReconstruction";

const CERTAINTY_TEXT: Record<Certainty, string> = {
  documented: "documented",
  inferred: "inferred",
  planned: "planned, not built",
};

/** Source titles by id, linked where the site file gives an address. */
export function SourceList({ site, ids, label }: { site: ReconstructionSite; ids: string[]; label?: string }) {
  return (
    <ul className="recon-sources" aria-label={label}>
      {ids.map((id) => {
        const source = site.sources.find((entry) => entry.id === id);
        if (!source) return null;
        return (
          <li key={id}>
            {source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : source.title}
          </li>
        );
      })}
    </ul>
  );
}

function StructureList({ site, visible }: { site: ReconstructionSite; visible: VisibleState[] }) {
  return (
    <ul className="recon-structures">
      {visible.map(({ structure, state, timingUncertain, timingLabels }) => (
        <li key={`${structure.id}/${state.label}`} data-certainty={state.certainty}>
          <strong>{structure.name}</strong>: {state.label}
          <span className="recon-certainty">
            {CERTAINTY_TEXT[state.certainty]}{timingUncertain ? ` · timing uncertain (${timingLabels.join("; ")})` : ""}
          </span>
          <SourceList site={site} ids={state.sources} />
        </li>
      ))}
    </ul>
  );
}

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
            <select aria-label="Reconstruction site" value={site.id} onChange={(event) => controller.selectSite(event.target.value)}>
              {catalog.sites.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </select>
          </label>

          <div className="recon-transport">
            <button
              type="button"
              className="act"
              disabled={controller.stepIndex === 0}
              onClick={() => controller.goToStep(controller.stepIndex - 1)}
            >
              Previous
            </button>
            <button type="button" className="act" data-on={controller.playing} onClick={() => controller.setPlaying(!controller.playing)}>
              {controller.playing ? "Pause" : "Play"}
            </button>
            <button
              type="button"
              className="act"
              disabled={controller.stepIndex === site.steps.length - 1}
              onClick={() => controller.goToStep(controller.stepIndex + 1)}
            >
              Next
            </button>
            <button type="button" className="act" onClick={controller.refocus}>Show site</button>
          </div>

          <label className="imagery-field">
            <span>Date · {controller.dateLabel}</span>
            <input
              type="range"
              aria-label="Reconstruction date"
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
                  type="button"
                  className="navbtn"
                  data-active={index === controller.stepIndex}
                  aria-current={index === controller.stepIndex ? "step" : undefined}
                  onClick={() => controller.goToStep(index)}
                >
                  <span>{step.title}</span>
                  <span>{step.date.label}</span>
                </button>
              </li>
            ))}
          </ol>

          <label className="recon-check">
            <input type="checkbox" aria-label="Move the camera with each step" checked={controller.follow} onChange={(event) => controller.setFollow(event.target.checked)} />
            Move the camera with each step
          </label>
          <label className="recon-check">
            <input
              type="checkbox"
              aria-label="Compare with an earlier or later date"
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
                aria-label="Left of the divider · Comparison date"
                min={toISODay(range.start)}
                max={toISODay(range.end)}
                value={toISODay(compareDay)}
                onChange={(event) => pickCompareDay(event.target.value)}
              />
            </label>
          )}

          {controller.step && (
            <section className="recon-evidence" aria-label="Current date evidence">
              <h2>{compareDay === null ? "Current date evidence" : "Right date evidence"} · {controller.step.date.label}</h2>
              <strong>{controller.step.title}</strong>
              <p>{controller.step.description}</p>
              <SourceList site={site} ids={controller.step.sources} label="Current step sources" />
            </section>
          )}
          <h2>{compareDay === null ? "Standing on this date" : "Standing on the right date"}</h2>
          <StructureList site={site} visible={controller.visible} />
          <p className="subtle">{controller.groundNote}.</p>
          {compareDay !== null && controller.compareStep && (
            <section className="recon-evidence" aria-label="Left date evidence">
              <h2>Left date evidence · {controller.compareStep.date.label}</h2>
              <strong>{controller.compareStep.title}</strong>
              <p>{controller.compareStep.description}</p>
              <SourceList site={site} ids={controller.compareStep.sources} label="Left step sources" />
              <h2>Standing on the left date</h2>
              <StructureList site={site} visible={controller.compareVisible} />
              <p className="subtle">{controller.compareGroundNote}.</p>
            </section>
          )}
        </>
      )}
    </section>
  );
}
