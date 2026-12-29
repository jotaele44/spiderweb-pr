import { useEffect, useEffectEvent, useMemo, useState, type RefObject } from "react";

import { eriTileUrlTemplate, fetchEriCatalog, formatAcquired, type EriCatalog } from "../imagery/eriApi";
import type { GroundStatus, SceneGround, SceneSide } from "../runtime/reconstructionScene";
import type { SpatialRuntime } from "../runtime/SpatialRuntime";
import { DAY_MS, formatDay } from "./dates";
import type { Slice } from "./land";
import { keptBounds, landBlock, layersOnCut, type LayerOnCut } from "./landBlock";
import { SITE_CATALOG, type ReconstructionSite, type ReconstructionStep, type SiteCatalog } from "./site";
import { MODELS, type ModelInfo, type ModelPartInfo } from "./models";
import { activeStepIndex, groundAt, groundPad, measureLines, modelsShown, sceneShapes, siteRange, statesAt, type VisibleState } from "./timeline";

/** How long playback stays on a step, including the camera flight to it. */
export const STEP_PLAY_MS = 5_000;

type PhotoState = { status: "idle" } | { status: "ready"; catalog: EriCatalog } | { status: "error" };

function photoDataset(photos: PhotoState, id: string | null) {
  return photos.status === "ready" ? photos.catalog.datasets.find((entry) => entry.id === id) : undefined;
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export interface ReconstructionController {
  catalog: SiteCatalog;
  site: ReconstructionSite | null;
  selectSite: (id: string) => void;
  range: { start: number; end: number };
  day: number;
  setDay: (day: number) => void;
  step: ReconstructionStep | null;
  stepIndex: number;
  goToStep: (index: number) => void;
  /** The date as its source gives it on a step, the plain day between steps. */
  dateLabel: string;
  visible: VisibleState[];
  compareVisible: VisibleState[];
  compareStep: ReconstructionStep | null;
  compareGroundNote: string | null;
  /** Something planned is on screen, on either side of a comparison. */
  plannedShown: boolean;
  playing: boolean;
  setPlaying: (playing: boolean) => void;
  follow: boolean;
  setFollow: (follow: boolean) => void;
  refocus: () => void;
  /** Left-hand day of the comparison, or null when not comparing. */
  compareDay: number | null;
  setCompareDay: (day: number | null) => void;
  /** Divider position, percent across the area no panel covers. */
  split: number;
  setSplit: (split: number) => void;
  /** What the ground shows: aerial photo and its own date, or the plain base. */
  groundNote: string;
  /** Aerial photos on screen, on either side, that are missing in part or whole. */
  groundIssues: string[];
  /** Where the ground is cut open, or null for the whole block. Only for a site with land. */
  slice: Slice | null;
  setSlice: (slice: Slice | null) => void;
  /** Rock layers, top to bottom, with their extent on the cut, or on the south side when nothing is cut. */
  layers: LayerOnCut[];
  /** Id of the layer picked in the scene or the list. */
  selectedLayer: string | null;
  selectLayer: (id: string | null) => void;
  /** Detailed models on screen on the main date, with the parts of them that stand. */
  models: { info: ModelInfo; parts: ModelPartInfo[] }[];
  /** Colour models by how each part is known. */
  showCertainty: boolean;
  setShowCertainty: (show: boolean) => void;
  /** `<model>/<part>` picked in the scene or the list, while it stands. */
  selectedPart: string | null;
  selectPart: (id: string | null) => void;
  /** Names of models whose file could not be loaded. */
  modelIssues: string[];
}

/** Looking straight at a cut face, from far enough to see all of it. */
const SLICE_VIEW = { "north-south": 270, "east-west": 0 } as const;
const SLICE_PITCH_DEGREES = -14;

/**
 * State of the Reconstruction tool, and the one place that pushes it into the
 * 3D runtime. While `active` is false the runtime shows its normal scene.
 */
export function useReconstruction({ runtimeRef, active, catalog = SITE_CATALOG }: {
  runtimeRef: RefObject<SpatialRuntime | null>;
  active: boolean;
  catalog?: SiteCatalog;
}): ReconstructionController {
  const [siteId, setSiteId] = useState(catalog.sites[0]?.id ?? null);
  const site = catalog.sites.find((entry) => entry.id === siteId) ?? null;
  const range = useMemo(() => (site ? siteRange(site) : { start: 0, end: 0 }), [site]);
  const [day, setDayState] = useState(range.start);
  const [compareDay, setCompareDay] = useState<number | null>(null);
  const [wantsPlay, setPlayingState] = useState(false);
  const [follow, setFollow] = useState(true);
  const [split, setSplit] = useState(50);
  const [photos, setPhotos] = useState<PhotoState>({ status: "idle" });
  // By flight, since the last time the tool opened.
  const [groundStatus, setGroundStatus] = useState<Partial<Record<string, GroundStatus>>>({});
  const [slice, setSliceState] = useState<Slice | null>(site?.steps[0].slice ?? null);
  const [selectedLayer, selectLayer] = useState<string | null>(null);
  const [showCertainty, setShowCertainty] = useState(false);
  const [pickedPart, selectPart] = useState<string | null>(null);
  const [failedModels, setFailedModels] = useState<string[]>([]);
  const playing = wantsPlay && active;

  const stepIndex = site ? activeStepIndex(site, day) : 0;
  const step = site?.steps[stepIndex] ?? null;
  const compareStep = site && compareDay !== null ? site.steps[activeStepIndex(site, compareDay)] : null;

  function flyToStep(index: number) {
    const target = site?.steps[index];
    if (target) runtimeRef.current?.flyToReconstruction?.(target.camera, { animate: !prefersReducedMotion() });
  }

  function moveTo(next: number) {
    if (!site || !Number.isFinite(next)) return;
    const clamped = Math.min(range.end, Math.max(range.start, Math.floor(next / DAY_MS) * DAY_MS));
    const nextIndex = activeStepIndex(site, clamped);
    setDayState(clamped);
    if (follow && nextIndex !== stepIndex) {
      setSliceState(site.steps[nextIndex].slice ?? null);
      flyToStep(nextIndex);
    }
  }

  // The drawn scene.
  const wantsPhotos = active && site !== null && site.ground.length > 0;
  useEffect(() => {
    if (!wantsPhotos) return;
    const controller = new AbortController();
    fetchEriCatalog(controller.signal)
      .then((loaded) => { if (!controller.signal.aborted) setPhotos({ status: "ready", catalog: loaded }); })
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setPhotos({ status: "error" });
      });
    return () => controller.abort();
  }, [wantsPhotos]);

  // Apart from the rest: moving through time leaves the ground as it is.
  const land = useMemo(
    () => (site?.land ? landBlock(site.land, site.bounds, slice, selectedLayer) : null),
    [site, slice, selectedLayer],
  );
  const layers = useMemo(() => (site?.land ? layersOnCut(site.land, site.bounds, slice) : []), [site, slice]);

  const scene = useMemo(() => {
    if (!site) return null;
    const { volumes, meshes, lines, models } = sceneShapes(site, day, compareDay, keptBounds(site.bounds, slice));
    const rightStep = site.steps[activeStepIndex(site, day)];
    const leftStep = compareDay === null ? null : site.steps[activeStepIndex(site, compareDay)];
    if (!leftStep || leftStep === rightStep) lines.push(...measureLines(rightStep));
    else lines.push(...measureLines(leftStep, "left"), ...measureLines(rightStep, "right"));
    if (land) {
      return { bounds: site.bounds, volumes, meshes: [...land.meshes, ...meshes], lines: [...land.lines, ...lines], models, showCertainty, ground: [] };
    }
    const ground: SceneGround[] = [];
    const lay = (side: SceneSide, on: number) => {
      const datasetId = groundAt(site, on);
      const dataset = photoDataset(photos, datasetId);
      if (!dataset || photos.status !== "ready" || groundStatus[dataset.id] === "failed") {
        volumes.push(groundPad(site, side));
        return;
      }
      ground.push({
        datasetId: dataset.id,
        urlTemplate: eriTileUrlTemplate(dataset.id),
        minZoom: dataset.min_zoom,
        maxZoom: dataset.max_zoom,
        attribution: photos.catalog.attribution,
        side,
      });
    };
    if (compareDay === null || groundAt(site, day) === groundAt(site, compareDay)) lay("both", day);
    else {
      lay("left", compareDay);
      lay("right", day);
    }
    return { bounds: site.bounds, volumes, meshes, lines, models, showCertainty, ground };
  }, [site, day, compareDay, photos, groundStatus, slice, land, showCertainty]);

  useEffect(() => {
    if (!active || !scene) return;
    runtimeRef.current?.setReconstruction?.(scene);
  }, [active, scene, runtimeRef]);
  useEffect(() => {
    if (active) runtimeRef.current?.setReconstructionSplit?.(split / 100);
  }, [active, split, runtimeRef]);
  // Opening the tool, or another site, always frames the site. On the next
  // frame, because the panel that opens with the tool is measured in a layout
  // effect, and React runs this effect before the re-render that hands the
  // runtime its size: aimed now, the site would end up partly behind it.
  const frameSite = useEffectEvent(() => flyToStep(stepIndex));
  useEffect(() => {
    if (!active || !siteId) return;
    const frame = requestAnimationFrame(() => frameSite());
    return () => cancelAnimationFrame(frame);
  }, [active, siteId]);
  useEffect(() => {
    if (!active) return;
    const runtime = runtimeRef.current;
    const unsubscribe = runtime?.onReconstructionGroundStatus?.((datasetId, status) =>
      setGroundStatus((current) => ({ ...current, [datasetId]: status })));
    const stopPicking = runtime?.onReconstructionPick?.((id) => {
      if (id.startsWith("model/")) selectPart(id.slice("model/".length));
      else selectLayer(id);
    });
    const stopModelErrors = runtime?.onReconstructionModelError?.((id) =>
      setFailedModels((current) => (current.includes(id) ? current : [...current, id])));
    return () => {
      unsubscribe?.();
      setPlayingState(false); // closing, leaving the tab, or switching to 2D cancels playback
      stopPicking?.();
      stopModelErrors?.();
      runtime?.setReconstruction?.(null);
      setGroundStatus({});
      setFailedModels([]);
    };
  }, [active, runtimeRef]);

  // Playback: one timer per step, so pausing or dragging simply replaces it.
  const advance = useEffectEvent(() => {
    const next = site?.steps[stepIndex + 1];
    if (next) moveTo(next.date.earliest);
    else setPlayingState(false);
  });
  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => advance(), STEP_PLAY_MS);
    return () => window.clearTimeout(timer);
  }, [playing, day]);

  const visible = useMemo(() => (site ? statesAt(site, day) : []), [site, day]);

  const models = useMemo(() => modelsShown(visible), [visible]);
  const selectedPart = models.some(({ info, parts }) => parts.some(({ id }) => `${info.id}/${id}` === pickedPart)) ? pickedPart : null;

  const compared = useMemo(() => (compareDay !== null && site ? statesAt(site, compareDay) : []), [site, compareDay]);
  const plannedShown = [...visible, ...compared].some(({ state }) => state.certainty === "planned");

  function groundNoteAt(on: number, side: SceneSide): string {
    if (site?.land) return site.land.groundNote;
    const datasetId = site ? groundAt(site, on) : null;
    const drawn = scene?.ground.some((photo) => photo.datasetId === datasetId && (photo.side === "both" || photo.side === side));
    const dataset = drawn ? photoDataset(photos, datasetId) : undefined;
    if (dataset) {
      const note = `Aerial photo: ${dataset.label}, taken ${formatAcquired(dataset.acquired)}`;
      return groundStatus[dataset.id] === "partial" ? `${note}, part of it could not be loaded` : note;
    }
    if (datasetId && photos.status === "idle") return "Loading aerial photo…";
    if (datasetId) return "Aerial photo unavailable, showing a plain base";
    return "Plain base, no aerial photo for this date";
  }

  const datasetId = site ? groundAt(site, day) : null;
  const comparedId = site && compareDay !== null ? groundAt(site, compareDay) : null;
  const groundIssues = [...new Set([comparedId, datasetId])].flatMap((id) => {
    const shown = photoDataset(photos, id);
    const status = shown && groundStatus[shown.id];
    if (status === "partial") return [`Part of the aerial photo could not be loaded (${shown?.label})`];
    if (status === "failed") return [`Aerial photo unavailable, showing a plain base (${shown?.label})`];
    return [];
  });

  return {
    catalog,
    site,
    selectSite: (id) => {
      const next = catalog.sites.find((entry) => entry.id === id);
      if (!next) return;
      setSiteId(id);
      setDayState(siteRange(next).start);
      setCompareDay(null);
      setPlayingState(false);
      setSliceState(next.steps[0].slice ?? null);
      selectLayer(null);
      selectPart(null);
    },
    range,
    day,
    setDay: (next) => {
      setPlayingState(false);
      moveTo(next);
    },
    step,
    stepIndex,
    goToStep: (index) => {
      const target = site?.steps[index];
      if (!target) return;
      setPlayingState(false);
      moveTo(target.date.earliest);
    },
    dateLabel: step?.date.earliest === day ? step.date.label : formatDay(day),
    visible,
    compareVisible: compared,
    compareStep,
    compareGroundNote: compareDay === null ? null : groundNoteAt(compareDay, "left"),
    plannedShown,
    playing,
    setPlaying: (next) => {
      if (!active) return;
      // Play from the last step starts over.
      if (next && site && stepIndex === site.steps.length - 1) moveTo(range.start);
      setPlayingState(next);
    },
    follow,
    setFollow,
    refocus: () => flyToStep(stepIndex),
    compareDay,
    setCompareDay: (next) => {
      if (next === null) setCompareDay(null);
      else if (Number.isFinite(next)) setCompareDay(Math.min(range.end, Math.max(range.start, Math.floor(next / DAY_MS) * DAY_MS)));
    },
    split,
    setSplit: (next) => { if (Number.isFinite(next)) setSplit(Math.min(98, Math.max(2, next))); },
    groundNote: groundNoteAt(day, "right"),
    groundIssues,
    slice,
    setSlice: (next) => {
      setPlayingState(false);
      setSliceState(next);
      // Turn to a newly opened cut, but leave the camera alone while it is moved.
      if (!next || next.axis === slice?.axis || !step) return;
      runtimeRef.current?.flyToReconstruction?.(
        { ...step.camera, headingDegrees: SLICE_VIEW[next.axis], pitchDegrees: SLICE_PITCH_DEGREES },
        { animate: !prefersReducedMotion() },
      );
    },
    layers,
    selectedLayer,
    selectLayer,
    models,
    showCertainty,
    setShowCertainty,
    selectedPart,
    selectPart,
    modelIssues: failedModels.filter((id) => scene?.models.some((model) => model.pickId === id)).map((id) => MODELS.get(id)?.name ?? id),
  };
}
