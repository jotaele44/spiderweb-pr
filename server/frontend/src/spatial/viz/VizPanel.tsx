import { useEffect, useState, type FormEvent } from "react";
import { errorMessage } from "../accessPoints/accessPointsApi";
import { ReceiptSummary } from "./ReceiptSummary";
import {
  absoluteUrl,
  buildRequest,
  fetchVizSnapshots,
  formatTitle,
  layersForKinds,
  parseExtent,
  parseTransect,
  postVizRender,
  VIEW_TITLES,
  VIEWS,
  type VizRenderResponse,
  type VizSnapshot,
  type VizView,
} from "./vizApi";
import { extentFromCorners, extentText, transectText, type DrawKind, type VizDrawing } from "./useVizDrawing";
import { failedCodesOf, fetchVizScene, type VizScene } from "./vizScene";

type Availability =
  | { status: "checking" }
  | { status: "unavailable" }
  | { status: "ready"; snapshots: VizSnapshot[] };

type RenderState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; response: VizRenderResponse }
  | { status: "error"; message: string };

/**
 * Renders a frozen snapshot with the visualization engine and shows the image
 * next to its receipt. The engine is fixture-certified and the backend routes
 * are off by default, so the panel hides itself when they are not there.
 *
 * `drawing` adds buttons that fill the transect and extent fields from the 2D map.
 * The fields stay editable, so everything also works from the keyboard.
 * `onShowScene` receives a rendered 3D scene to show in the 3D map.
 */
export function VizPanel({ drawing, onShowScene }: { drawing?: VizDrawing; onShowScene?: (scene: VizScene) => void }) {
  const [availability, setAvailability] = useState<Availability>({ status: "checking" });
  const [render, setRender] = useState<RenderState>({ status: "idle" });
  const [snapshotId, setSnapshotId] = useState("");
  const [view, setView] = useState<VizView>("xy");
  const [unchecked, setUnchecked] = useState<string[]>([]);
  const [date, setDate] = useState("");
  const [verticalExaggeration, setVerticalExaggeration] = useState("5");
  const [extent, setExtent] = useState("");
  const [transect, setTransect] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchVizSnapshots()
      .then((snapshots) => {
        if (cancelled) return;
        if (snapshots.length === 0) setAvailability({ status: "unavailable" });
        else {
          setAvailability({ status: "ready", snapshots });
          setSnapshotId(snapshots[0].id);
        }
      })
      .catch(() => {
        if (!cancelled) setAvailability({ status: "unavailable" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const shown = availability.status === "ready";
  const cancelDrawing = drawing?.cancel;
  const previewDrawing = drawing?.preview;
  const drawingActive = drawing?.active ?? null;
  // The map shows whatever the field for this view holds, typed or drawn.
  useEffect(() => {
    if (!previewDrawing || !shown || drawingActive) return;
    if (view === "section") {
      const parsed = parseTransect(transect);
      previewDrawing("transect", parsed.ok ? parsed.points : null);
    } else {
      const parsed = view === "xy" ? parseExtent(extent) : null;
      const box = parsed?.ok ? parsed.extent : null;
      previewDrawing("extent", box ? [[box[0], box[1]], [box[2], box[3]]] : null);
    }
  }, [drawingActive, extent, previewDrawing, shown, transect, view]);
  useEffect(() => () => {
    cancelDrawing?.();
    previewDrawing?.("extent", null);
  }, [cancelDrawing, previewDrawing]);

  if (availability.status !== "ready") return null;

  const snapshot = availability.snapshots.find((s) => s.id === snapshotId) ?? availability.snapshots[0];
  const allLayers = layersForKinds(snapshot.layers.map((layer) => layer.kind));
  const layers = allLayers.filter((name) => !unchecked.includes(name));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const built = buildRequest({
      snapshot: snapshot.id,
      view,
      layers,
      allLayers,
      date,
      verticalExaggeration,
      extent,
      transect,
    });
    if (!built.ok) {
      setRender({ status: "error", message: built.message });
      return;
    }
    setRender({ status: "loading" });
    postVizRender(built.request)
      .then((response) => setRender({ status: "ready", response }))
      .catch((reason: unknown) => setRender({ status: "error", message: errorMessage(reason) }));
  };

  return (
    <>
    <div className="hr" />
    <div className="viz-panel">
      <h2>Visualization engine</h2>
      <p className="ap-note" role="note">
        Fixture-certified renderer. Each image carries a receipt; a drawn line is not evidence of a connection.
      </p>
      <form className="viz-form" onSubmit={submit}>
        <label htmlFor="viz-snapshot">Snapshot</label>
        <select
          id="viz-snapshot"
          value={snapshot.id}
          onChange={(e) => {
            setSnapshotId(e.target.value);
            setUnchecked([]);
          }}
        >
          {availability.snapshots.map((s) => (
            <option key={s.id} value={s.id}>
              {s.snapshot_id} {s.version}
            </option>
          ))}
        </select>
        <label htmlFor="viz-view">View</label>
        <select id="viz-view" value={view} onChange={(e) => {
            drawing?.cancel();
            setView(e.target.value as VizView);
          }}>
          {VIEWS.map((v) => (
            <option key={v} value={v}>
              {VIEW_TITLES[v]}
            </option>
          ))}
        </select>
        <fieldset>
          <legend>Layers</legend>
          {allLayers.map((name) => (
            <label key={name} className="viz-check">
              <input
                type="checkbox"
                checked={!unchecked.includes(name)}
                onChange={(e) => setUnchecked(e.target.checked ? unchecked.filter((n) => n !== name) : [...unchecked, name])}
              />
              {name}
            </label>
          ))}
        </fieldset>
        <label htmlFor="viz-date">Measurement date (optional)</label>
        <input id="viz-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        {view !== "xy" && (
          <>
            <label htmlFor="viz-ve">Vertical exaggeration (1–50)</label>
            <input
              id="viz-ve"
              type="number"
              min={1}
              max={50}
              step={0.5}
              value={verticalExaggeration}
              onChange={(e) => setVerticalExaggeration(e.target.value)}
            />
          </>
        )}
        {view === "xy" && (
          <>
            <label htmlFor="viz-extent">Extent west,south,east,north (optional)</label>
            <input id="viz-extent" type="text" value={extent} placeholder={snapshot.extent.join(",")} onChange={(e) => setExtent(e.target.value)} />
            <DrawControls
              drawing={drawing}
              kind="extent"
              onPoints={(points) => setExtent(extentText(extentFromCorners(...points)))}
              onView={(box) => setExtent(extentText(box))}
            />
          </>
        )}
        {view === "section" && (
          <>
            <label htmlFor="viz-transect">Transect lon,lat; lon,lat</label>
            <input id="viz-transect" type="text" value={transect} onChange={(e) => setTransect(e.target.value)} />
            <DrawControls drawing={drawing} kind="transect" onPoints={(points) => setTransect(transectText(points))} />
          </>
        )}
        <button type="submit" className="act" disabled={render.status === "loading"}>
          Render
        </button>
      </form>
      {render.status === "loading" && <p role="status">Rendering…</p>}
      {render.status === "error" && (
        <p className="ap-alert" role="alert">
          Render failed: {render.message}
        </p>
      )}
      {render.status === "ready" && <RenderResult key={render.response.receipt.receipt_sha256} response={render.response} onShowScene={onShowScene} />}
    </div>
    </>
  );
}

const DRAW_STEPS: Record<DrawKind, [string, string]> = {
  transect: ["Click the start of the transect (A).", "Click its end (A')."],
  extent: ["Click one corner of the extent.", "Click the opposite corner."],
};

function DrawControls(props: {
  drawing: VizDrawing | undefined;
  kind: DrawKind;
  onPoints: (points: [[number, number], [number, number]]) => void;
  onView?: (extent: [number, number, number, number]) => void;
}) {
  const { drawing, kind, onPoints, onView } = props;
  const [viewProblem, setViewProblem] = useState(false);
  if (!drawing?.available) return null;
  const active = drawing.active === kind;
  return (
    <div className="viz-draw">
      <button
        type="button"
        className="act"
        aria-pressed={active}
        onClick={() => (active ? drawing.cancel() : drawing.start(kind, onPoints))}
      >
        {active ? "Cancel drawing" : `Draw ${kind} on map`}
      </button>
      {onView && (
        <button
          type="button"
          className="act"
          onClick={() => {
            const box = drawing.currentView();
            setViewProblem(!box);
            if (!box) return;
            drawing.cancel();
            onView(box);
          }}
        >
          Use current view
        </button>
      )}
      <p className="ap-note" role="status">
        {active ? `${DRAW_STEPS[kind][drawing.placed > 0 ? 1 : 0]} Escape cancels.` : viewProblem ? "The current view cannot be used as one box." : ""}
      </p>
    </div>
  );
}

function RenderResult({ response, onShowScene }: { response: VizRenderResponse; onShowScene?: (scene: VizScene) => void }) {
  const { receipt } = response;
  const [format, setFormat] = useState("");
  const failed = response.status === "FAIL";
  const isImage = receipt.output.file.endsWith(".svg");
  const artifact = absoluteUrl(response.artifact_url);
  const failedCodes = failedCodesOf(response);
  const [sceneState, setSceneState] = useState<{ loading: boolean; problem: string }>({ loading: false, problem: "" });
  const showScene = (show: (scene: VizScene) => void) => {
    setSceneState({ loading: true, problem: "" });
    fetchVizScene(response)
      .then((scene) => {
        setSceneState({ loading: false, problem: "" });
        show(scene);
      })
      .catch((reason: unknown) => setSceneState({ loading: false, problem: errorMessage(reason) }));
  };
  return (
    <div className="viz-result">
      {failed && (
        <p className="ap-alert" role="alert">
          Validation failed ({failedCodes.join(", ")}). The image is watermarked and cannot be exported.
        </p>
      )}
      {isImage ? (
        <img className="viz-artifact" src={artifact} alt={`${VIEW_TITLES[receipt.view]} of ${receipt.inputs.snapshot_id}`} />
      ) : (
        <div className="viz-export">
          {onShowScene && (
            <button type="button" className="act" disabled={sceneState.loading} onClick={() => showScene(onShowScene)}>
              Show in the 3D map
            </button>
          )}
          <a href={artifact} download>
            Download the 3D scene (glTF)
          </a>
          {sceneState.problem && (
            <p className="ap-alert" role="alert">
              3D scene not shown: {sceneState.problem}
            </p>
          )}
        </div>
      )}
      {response.publication_ready ? (
        <div className="viz-export">
          <label htmlFor="viz-format">Export format</label>
          <select id="viz-format" value={format} onChange={(e) => setFormat(e.target.value)}>
            <option value="">{isImage ? "SVG drawing" : "glTF scene"}</option>
            {(receipt.outputs ?? []).map((output) => (
              <option key={output.format} value={output.format}>
                {formatTitle(output.format)}
              </option>
            ))}
          </select>
          <a
            className="act"
            href={absoluteUrl(response.export_url) + (format && `?format=${encodeURIComponent(format)}`)}
            download
          >
            Export publication
          </a>
        </div>
      ) : (
        <button type="button" className="act" disabled>
          Export blocked
        </button>
      )}
      <ReceiptSummary receipt={receipt} />
    </div>
  );
}
