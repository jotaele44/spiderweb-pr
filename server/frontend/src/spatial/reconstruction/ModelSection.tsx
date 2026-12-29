import { PART_CERTAINTY, type ModelInfo, type ModelPartInfo, type PartCertainty } from "./models";
import { SourceList } from "./SourceList";
import type { ReconstructionController } from "./useReconstruction";

function PartList({ controller, info, parts }: { controller: ReconstructionController; info: ModelInfo; parts: ModelPartInfo[] }) {
  return (
    <ul className="recon-layers">
      {parts.map((part) => {
        const id = `${info.id}/${part.id}`;
        const open = controller.selectedPart === id;
        return (
          <li key={part.id}>
            <button
              className="navbtn"
              data-active={open}
              aria-expanded={open}
              onClick={() => controller.selectPart(open ? null : id)}
            >
              <span className="recon-swatch" style={{ background: PART_CERTAINTY[part.certainty].color }} />
              <span>{part.name}</span>
              <span className="recon-certainty">{part.certainty}</span>
            </button>
            {open && (
              <div className="recon-layer">
                <p>Size and shape {PART_CERTAINTY[part.certainty].label}.{part.note ? ` ${part.note}` : ""}</p>
                <SourceList site={info} ids={part.sources} />
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** What the detailed models on screen are made of, and how each part is known. */
export function ModelSection({ controller }: { controller: ReconstructionController }) {
  const { models, showCertainty } = controller;
  if (models.length === 0) return null;
  return (
    <>
      <h2>3D model</h2>
      <label className="recon-check">
        <input type="checkbox" checked={showCertainty} onChange={(event) => controller.setShowCertainty(event.target.checked)} />
        Colour by how each part is known
      </label>
      {models.map(({ info, parts }) => (
        <div key={info.id} className="recon-model">
          <p className="subtle">{info.shows}. Click a part, here or in the scene, for its source.</p>
          <PartList controller={controller} info={info} parts={parts} />
        </div>
      ))}
    </>
  );
}

/** On the picture: what the colours mean, and which part was clicked. */
export function ModelCaption({ controller }: { controller: ReconstructionController }) {
  const { models, selectedPart, showCertainty, modelIssues } = controller;
  const known = Object.entries(PART_CERTAINTY).filter(([certainty]) =>
    models.some(({ parts }) => parts.some((part) => part.certainty === certainty as PartCertainty)));
  const part = models.flatMap(({ info, parts }) => parts.filter(({ id }) => `${info.id}/${id}` === selectedPart))[0];
  return (
    <>
      {showCertainty && known.map(([certainty, { label, color }]) => (
        <span key={certainty} className="recon-known"><span className="recon-swatch" style={{ background: color }} />{label}</span>
      ))}
      {part && <span className="recon-part" role="status"><strong>{part.name}</strong>: {PART_CERTAINTY[part.certainty].label}</span>}
      {modelIssues.map((name) => <span key={name} className="recon-ground-issue">The 3D model could not be loaded ({name})</span>)}
    </>
  );
}
