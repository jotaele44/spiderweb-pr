import type { Slice } from "./land";
import type { LayerOnCut } from "./landBlock";
import { SourceList } from "./SourceList";
import type { ReconstructionSite } from "./site";
import type { ReconstructionController } from "./useReconstruction";

const CUTS: { axis: Slice["axis"] | null; label: string }[] = [
  { axis: null, label: "Whole" },
  { axis: "north-south", label: "North–south" },
  { axis: "east-west", label: "East–west" },
];
const LAYER_CERTAINTY = {
  documented: "mapped at the surface",
  inferred: "depth estimated",
  unknown: "not known",
} as const;

const metres = (height: number) => `${Math.round(height)} m`;

function extentText({ extent }: LayerOnCut, lowest: boolean): string {
  if (!extent) return "Not on this cut.";
  const altitude = `${metres(extent.topM)} down to ${metres(extent.baseM)} above sea level`;
  return lowest
    ? `On this cut: ${altitude}, where the block ends. The layer goes deeper.`
    : `On this cut: ${altitude}, at most ${metres(extent.thickestM)} thick.`;
}

/** The slice control and the rock layers it shows. */
export function LandSection({ controller, site }: { controller: ReconstructionController; site: ReconstructionSite }) {
  const { slice, layers, selectedLayer } = controller;
  const northSouth = slice?.axis === "north-south";
  return (
    <>
      <h2>Slice the ground</h2>
      <fieldset className="recon-slice">
        <legend>Direction of the cut</legend>
        {CUTS.map(({ axis, label }) => (
          <button
            key={label}
            className="act"
            data-on={(slice?.axis ?? null) === axis}
            aria-pressed={(slice?.axis ?? null) === axis}
            onClick={() => controller.setSlice(axis && { axis, at: slice?.at ?? 0.5 })}
          >
            {label}
          </button>
        ))}
      </fieldset>
      {slice && (
        <label className="imagery-field">
          <span>{northSouth ? "Position, west to east" : "Position, south to north"}</span>
          <input
            type="range"
            min={0}
            max={100}
            step={0.5}
            value={slice.at * 100}
            aria-valuetext={`${Math.round(slice.at * 100)}% of the way ${northSouth ? "east" : "north"}`}
            onChange={(event) => controller.setSlice({ ...slice, at: Number(event.target.value) / 100 })}
          />
        </label>
      )}

      <h2>{slice ? "Rock on this cut" : "Rock on the south side"}</h2>
      <p className="subtle">Boundaries: a solid line is mapped, a dashed line is estimated. Grey is not known.</p>
      <ul className="recon-layers">
        {layers.map((entry, index) => {
          const { layer } = entry;
          const open = layer.id === selectedLayer;
          return (
            <li key={layer.id}>
              <button
                className="navbtn"
                data-active={open}
                aria-expanded={open}
                onClick={() => controller.selectLayer(open ? null : layer.id)}
              >
                <span className="recon-swatch" style={{ background: layer.color }} />
                <span>{layer.name}</span>
                <span className="recon-certainty">{LAYER_CERTAINTY[layer.certainty]}</span>
              </button>
              {open && (
                <div className="recon-layer">
                  <p><strong>{layer.rock}</strong> · {layer.age}</p>
                  <p>{extentText(entry, index === layers.length - 1)}</p>
                  <p>{layer.description}</p>
                  <SourceList site={site} ids={layer.sources} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}
