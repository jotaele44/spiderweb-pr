import * as Cesium from "cesium";
// Sizes the Cesium widget/canvas to fill its container (among other base
// chrome styling) — without it the canvas stays at the browser's default
// 300×150 intrinsic size. Imported here (not injected via a <link> tag) so
// Vite code-splits it into this lazy chunk's CSS output alongside the JS —
// it doesn't load until 3D mode is actually used, matching everything else
// in this file.
import "cesium/Build/Cesium/Widgets/widgets.css";
import { CESIUM_ION_TOKEN } from "../../config";
import { ARCHIPELAGO_ATTRIBUTION, ARCHIPELAGO_COLOR, loadArchipelago, type CoastLine } from "../config/archipelago";
import { clampRegionalCameraHeight, REGIONAL_CAMERA_CONSTRAINTS } from "../config/regionalScene";
import { framedCameraDestination, viewCenterOnGround } from "./cameraFraming";
import { ReconstructionLayer } from "./cesiumReconstruction";
import type { GroundStatus, ReconstructionCamera, ReconstructionScene } from "./reconstructionScene";
import { EMPTY_OVERLAYS, type SceneOverlays, type SceneSiteTone } from "./sceneOverlays";
import type { CameraView, SpatialRuntime, SpatialSceneConfig, Unsubscribe, ViewInsets } from "./SpatialRuntime";

// Cesium resolves Workers/ThirdParty/Assets/Widgets via runtime string paths
// (Web Workers, textures) rather than import statements, so Rollup can't
// bundle them — they're copied to public/cesium/ by
// scripts/copy-cesium-assets.mjs (postinstall) and served as plain static
// files. This must be set before any Cesium code that spawns a worker or
// loads a static asset runs — module-load time, before the Viewer is
// constructed, is early enough. See vite.config.ts for why this isn't
// vite-plugin-cesium's job.
(globalThis as { CESIUM_BASE_URL?: string }).CESIUM_BASE_URL = "/cesium/";

// The token is a public browser credential and must be URL-restricted and
// read-only. An empty value deliberately selects the deterministic grid shell.
Cesium.Ion.defaultAccessToken = CESIUM_ION_TOKEN;

// Rough zoom(0-22, MapLibre-style)→altitude(meters) mapping so the same
// SpatialSceneConfig.initialView works for both runtimes. This is NOT a
// precise equivalence with MapLibre's Web Mercator zoom — it's anchored so
// zoom 0 is roughly a full-globe view and each level halves the altitude,
// which is close enough for "start looking at roughly the same place at
// roughly the same scale." Do not rely on it for anything that needs exact
// parity between 2D and 3D camera framing.
const ZOOM0_ALTITUDE_M = 40_000_000;
const GOOGLE_TILESET_LOAD_TIMEOUT_MS = 15_000;
// After a tile fails, wait this long for sibling requests to show up in flight
// before judging that the tileset has stalled.
const GOOGLE_STALL_CHECK_MS = 300;

// createGooglePhotorealistic3DTileset keeps one module-level cached ion resource
// (asset 2275207) and hands that same Resource object to every
// Cesium3DTileset.fromUrl call, so two overlapping calls collide: the second
// rejects with "The Resource is already being fetched". Overlap happens whenever
// a runtime is re-created mid-load (React StrictMode in dev; a 2D/3D toggle or
// tab switch in production), and the live runtime is the one that loses, which
// would send it to the grid. Chain the calls so each starts only after the
// previous one has settled. A superseded runtime's tileset is still discarded by
// the generation guard, and each runtime's own startup timeout bounds its wait.
let googleTilesetCreation: Promise<unknown> = Promise.resolve();

function createGoogleTileset(): Promise<Cesium.Cesium3DTileset> {
  const creation = googleTilesetCreation.then(() =>
    // Fresh option objects per call: Cesium fills defaults into them in place.
    Cesium.createGooglePhotorealistic3DTileset({
      onlyUsingWithGoogleGeocoder: true,
    }, {
      showCreditsOnScreen: true,
    }),
  );
  googleTilesetCreation = creation.catch(() => undefined);
  return creation;
}

function addDeterministicGrid(viewer: Cesium.Viewer): Cesium.ImageryLayer {
  return viewer.imageryLayers.addImageryProvider(new Cesium.GridImageryProvider({
    cells: 8,
    color: Cesium.Color.fromCssColorString("#3b8793").withAlpha(0.75),
    glowColor: Cesium.Color.fromCssColorString("#06111a").withAlpha(0.35),
    glowWidth: 2,
    backgroundColor: Cesium.Color.fromCssColorString("#0a2633"),
  }));
}

/**
 * Destination and orientation for a view that looks at `center`. The camera is
 * placed behind the centre (see cameraFraming.ts) instead of directly above it,
 * so the centre is what the pitched view actually shows. Height, heading and
 * pitch are the unchanged regional constants.
 */
function framedView(center: readonly [number, number], heightM: number) {
  const heading = Cesium.Math.toRadians(REGIONAL_CAMERA_CONSTRAINTS.cesium.headingDegrees);
  const pitch = Cesium.Math.toRadians(REGIONAL_CAMERA_CONSTRAINTS.cesium.pitchDegrees);
  return {
    destination: framedCameraDestination(center, heightM, heading, pitch),
    orientation: { heading, pitch, roll: 0 },
  };
}

function zoomToAltitude(zoom: number): number {
  return ZOOM0_ALTITUDE_M / Math.pow(2, zoom);
}

function altitudeToZoom(altitudeM: number): number {
  return Math.log2(ZOOM0_ALTITUDE_M / Math.max(altitudeM, 1));
}

/**
 * Regional 3D visualization. A URL-restricted ion token enables Google's
 * Photorealistic 3D Tiles through Cesium ion. Without it the token-free grid
 * shell remains available. The Google mesh is display-only context and never
 * satisfies analytical GEBCO/datum certification or offline source needs.
 */
const SITE_COLORS: Record<SceneSiteTone, string> = {
  anomaly: "#ff5d5d",
  sensitive: "#f4b740",
  default: "#4dc4d6",
};
const BOUNDARY_COLOR = "#ffe08a";
// On the grid globe, which has no terrain to drape on, the outlines and the
// shoreline are drawn flat at this height above the surface.
const GRID_BOUNDARY_HEIGHT_M = 60;
// Site names appear once the camera is this close; from further out they pile up.
const SITE_LABEL_MAX_DISTANCE_M = 160_000;

export class CesiumRegionalRuntime implements SpatialRuntime {
  private viewer: Cesium.Viewer | null = null;
  private firstFrame: number | null = null;
  private initialCenter: [number, number] | null = null;
  private basemapFailed = false;
  private providerLoadTimeout: number | null = null;
  private providerLoadGeneration = 0;
  private providerTileset: Cesium.Cesium3DTileset | null = null;
  private detachTilesetListeners: (() => void) | null = null;
  private readonly basemapErrorListeners = new Set<() => void>();
  // Kept so overlays handed over before the viewer exists are drawn once it does.
  private overlays: SceneOverlays = EMPTY_OVERLAYS;
  private overlayEntities: Cesium.Entity[] = [];
  // The pinned shoreline: fetched once per viewer, redrawn when the base changes.
  private coastLines: CoastLine[] = [];
  private coastEntities: Cesium.Entity[] = [];
  private coastUnavailable = false;
  private coastAbort: AbortController | null = null;
  // True while Google's mesh is the ground; false on the grid globe.
  private googleBase = false;
  private gridLayer: Cesium.ImageryLayer | null = null;
  private reconstruction: ReconstructionLayer | null = null;
  private insets: ViewInsets = { top: 0, right: 0, bottom: 0, left: 0 };
  private readonly pickListeners = new Set<(id: string) => void>();
  private readonly modelErrorListeners = new Set<(pickId: string) => void>();
  private readonly groundStatusListeners = new Set<(datasetId: string, status: GroundStatus) => void>();

  initialize(container: HTMLElement, config: SpatialSceneConfig): Promise<void> {
    const realWorldEnabled = CESIUM_ION_TOKEN.length > 0;
    const loadGeneration = ++this.providerLoadGeneration;
    container.dataset.spatialBasemap = realWorldEnabled ? "google-loading" : "grid";
    const viewer = new Cesium.Viewer(container, {
      baseLayer: false,
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: false,
      infoBox: false,
      selectionIndicator: false,
      shouldAnimate: false,
    });
    viewer.scene.backgroundColor = Cesium.Color.fromCssColorString("#06111a");
    viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString("#0a1a2a");
    // Google's textured 3D mesh supplies both surface and buildings. Hiding
    // the globe prevents z-fighting and ensures no other basemap is combined
    // with Google content. The token-free fallback keeps the globe visible.
    this.googleBase = realWorldEnabled;
    this.applyBase(viewer);
    if (!realWorldEnabled) {
      this.gridLayer = addDeterministicGrid(viewer);
    } else {
      // The scene exposes no geocoder. If one is added later, Google's usage
      // rules require that it be the Google geocoder; keep this acknowledgment
      // explicit so a Cesium default cannot be introduced silently.
      this.loadGoogleProvider(viewer, container, loadGeneration, 1);
      this.providerLoadTimeout = window.setTimeout(
        () => this.activateGridFallback(viewer, container, loadGeneration),
        GOOGLE_TILESET_LOAD_TIMEOUT_MS,
      );
    }
    const controller = viewer.scene.screenSpaceCameraController;
    controller.minimumZoomDistance = REGIONAL_CAMERA_CONSTRAINTS.cesium.minimumHeightMeters;
    controller.maximumZoomDistance = REGIONAL_CAMERA_CONSTRAINTS.cesium.maximumHeightMeters;

    this.viewer = viewer;
    const [longitude, latitude] = config.initialView.center;
    this.initialCenter = [longitude, latitude];
    viewer.camera.setView(
      framedView([longitude, latitude], REGIONAL_CAMERA_CONSTRAINTS.cesium.initialHeightMeters),
    );
    this.drawOverlays(viewer);
    this.loadCoastline(viewer);
    viewer.resize();
    viewer.scene.requestRender();
    this.firstFrame = window.requestAnimationFrame(() => {
      this.firstFrame = null;
      viewer.resize();
      viewer.scene.render();
    });
    return Promise.resolve();
  }

  destroy(): void {
    this.clearProviderLoadTimeout();
    this.detachTilesetListeners?.();
    this.detachTilesetListeners = null;
    this.providerTileset = null;
    this.providerLoadGeneration += 1;
    if (this.firstFrame !== null) window.cancelAnimationFrame(this.firstFrame);
    this.firstFrame = null;
    // The viewer takes everything the reconstruction added with it.
    this.reconstruction = null;
    this.groundStatusListeners.clear();
    this.gridLayer = null;
    this.googleBase = false;
    this.viewer?.destroy();
    this.viewer = null;
    // The viewer took its entities with it; the overlay data is kept for a re-initialize.
    this.overlayEntities = [];
    this.coastAbort?.abort();
    this.coastAbort = null;
    this.coastLines = [];
    this.coastEntities = [];
    this.coastUnavailable = false;
    this.initialCenter = null;
    this.basemapFailed = false;
    this.basemapErrorListeners.clear();
  }

  resetView(options?: { animate?: boolean }): void {
    if (!this.viewer || !this.initialCenter) return;
    const { destination, orientation } = framedView(
      this.initialCenter,
      REGIONAL_CAMERA_CONSTRAINTS.cesium.initialHeightMeters,
    );
    if (options?.animate === false) this.viewer.camera.setView({ destination, orientation });
    else void this.viewer.camera.flyTo({ destination, orientation, duration: 1.2 });
  }

  setView(view: CameraView, options?: { animate?: boolean; speed?: number }): void {
    if (!this.viewer) return;
    // Orientation must be explicit: setView/flyTo inherit the camera's current
    // pitch when it's omitted, so moving to a low regional altitude while the
    // camera still holds the default global-view pitch aims it at the horizon
    // (empty space) instead of the ground — a black scene, not an error.
    // framedView also places the camera behind view.center so the centre (a
    // selected site, for example) is what the pitched view shows.
    const { destination, orientation } = framedView(
      view.center,
      clampRegionalCameraHeight(zoomToAltitude(view.zoom)),
    );
    if (options?.animate === false) {
      this.viewer.camera.setView({ destination, orientation });
    } else {
      void this.viewer.camera.flyTo({
        destination,
        orientation,
        duration: options?.speed ? Math.min(3, 1 / options.speed) : 1.5,
      });
    }
  }

  getView(): CameraView {
    if (!this.viewer) return { center: [0, 0], zoom: 0 };
    const { camera, canvas } = this.viewer;
    const carto = Cesium.Cartographic.fromCartesian(camera.position);
    return {
      // The centre is the ground point the view is aimed at, matching setView.
      center: viewCenterOnGround(camera, canvas.clientWidth, canvas.clientHeight),
      zoom: altitudeToZoom(carto.height),
    };
  }

  setInsets(insets: ViewInsets): void {
    // Only a reconstruction uses these. The regional 3D camera frames a ground
    // point by pitch and height, and has no screen-space offset to apply, so
    // its flights centre on the whole viewport, not on the uncovered area.
    this.insets = insets;
    this.viewer?.scene.requestRender();
  }

  resize(): void {
    this.viewer?.resize();
  }

  setOverlays(overlays: SceneOverlays): void {
    this.overlays = overlays;
    if (this.viewer && !this.viewer.isDestroyed()) {
      this.drawOverlays(this.viewer);
      this.viewer.scene.requestRender();
    }
  }

  /**
   * Fetches the pinned shoreline and draws it once it has been checked against
   * its pinned line count, coordinate count and extent. A file that fails the
   * check, or does not arrive, is not drawn: the scene says the shoreline is
   * unavailable instead of showing a stand-in shape.
   */
  private loadCoastline(viewer: Cesium.Viewer): void {
    const controller = new AbortController();
    this.coastAbort = controller;
    const isCurrent = (): boolean => !controller.signal.aborted && this.viewer === viewer && !viewer.isDestroyed();
    loadArchipelago(controller.signal).then(
      (lines) => {
        if (!isCurrent()) return;
        this.coastLines = lines;
        viewer.creditDisplay.addStaticCredit(new Cesium.Credit(ARCHIPELAGO_ATTRIBUTION, true));
        this.drawCoastline(viewer);
        viewer.scene.requestRender();
      },
      (error: unknown) => {
        if (!isCurrent()) return;
        console.warn("Shoreline not drawn:", error);
        this.coastUnavailable = true;
        this.drawCoastline(viewer);
        viewer.scene.requestRender();
      },
    );
  }

  /** The shoreline, draped or flat by the same rule as the boundary outlines. */
  private drawCoastline(viewer: Cesium.Viewer): void {
    for (const entity of this.coastEntities) viewer.entities.remove(entity);
    this.coastEntities = [];
    if (this.coastUnavailable && this.initialCenter) {
      const [longitude, latitude] = this.initialCenter;
      this.coastEntities.push(
        viewer.entities.add({
          name: "Shoreline unavailable",
          position: Cesium.Cartesian3.fromDegrees(longitude, latitude, 250),
          label: {
            text: "SHORELINE UNAVAILABLE",
            font: "12px monospace",
            fillColor: Cesium.Color.WHITE,
            outlineColor: Cesium.Color.fromCssColorString("#06111a"),
            outlineWidth: 3,
            style: Cesium.LabelStyle.FILL_AND_OUTLINE,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
        }),
      );
      return;
    }
    const drape = this.googleBase;
    const material = Cesium.Color.fromCssColorString(ARCHIPELAGO_COLOR).withAlpha(0.95);
    for (const line of this.coastLines) {
      this.coastEntities.push(
        viewer.entities.add({
          name: ARCHIPELAGO_ATTRIBUTION,
          polyline: {
            positions: drape
              ? Cesium.Cartesian3.fromDegreesArray(line.flat())
              : Cesium.Cartesian3.fromDegreesArrayHeights(line.flatMap(([lng, lat]) => [lng, lat, GRID_BOUNDARY_HEIGHT_M])),
            width: 2,
            material,
            clampToGround: drape,
          },
        }),
      );
    }
  }

  /**
   * Site markers and boundary outlines. Markers are clamped to whatever the
   * scene shows as ground and skip the depth test, so a building or hill in the
   * photorealistic tiles cannot hide one. Outlines are draped on Google's 3D
   * tiles when those are the ground (the globe is hidden then), and drawn as
   * flat lines just above the grid globe otherwise. Redrawn when the base
   * changes, since that changes which of the two applies.
   */
  private drawOverlays(viewer: Cesium.Viewer): void {
    for (const entity of this.overlayEntities) viewer.entities.remove(entity);
    this.overlayEntities = [];
    const outline = Cesium.Color.fromCssColorString("#06111a");
    const drape = this.googleBase;
    for (const line of this.overlays.boundaries) {
      this.overlayEntities.push(
        viewer.entities.add({
          name: "Municipio boundary",
          polyline: {
            positions: drape
              ? Cesium.Cartesian3.fromDegreesArray(line.flat())
              : Cesium.Cartesian3.fromDegreesArrayHeights(line.flatMap(([lng, lat]) => [lng, lat, GRID_BOUNDARY_HEIGHT_M])),
            width: 1.5,
            material: Cesium.Color.fromCssColorString(BOUNDARY_COLOR).withAlpha(0.9),
            clampToGround: drape,
          },
        }),
      );
    }
    for (const site of this.overlays.sites) {
      this.overlayEntities.push(
        viewer.entities.add({
          id: `site:${site.id}`,
          name: site.name,
          position: Cesium.Cartesian3.fromDegrees(site.lng, site.lat),
          point: {
            color: Cesium.Color.fromCssColorString(SITE_COLORS[site.tone]),
            outlineColor: outline,
            outlineWidth: 2,
            pixelSize: 11,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
          label: {
            text: site.name,
            font: "12px sans-serif",
            fillColor: Cesium.Color.WHITE,
            outlineColor: outline,
            outlineWidth: 3,
            pixelOffset: new Cesium.Cartesian2(0, -18),
            style: Cesium.LabelStyle.FILL_AND_OUTLINE,
            heightReference: Cesium.HeightReference.CLAMP_TO_GROUND,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
            distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, SITE_LABEL_MAX_DISTANCE_M),
          },
        }),
      );
    }
  }

  setReconstruction(scene: ReconstructionScene | null): void {
    const viewer = this.viewer;
    if (!viewer || viewer.isDestroyed()) return;
    if (scene) {
      this.reconstruction ??= new ReconstructionLayer(
        viewer,
        () => this.insets,
        (datasetId, status) => this.groundStatusListeners.forEach((listener) => listener(datasetId, status)),
        (id) => this.pickListeners.forEach((listener) => listener(id)),
        (pickId) => this.modelErrorListeners.forEach((listener) => listener(pickId)),
      );
      this.reconstruction.update(scene);
    } else {
      this.reconstruction?.destroy();
      this.reconstruction = null;
    }
    this.applyBase(viewer);
    viewer.scene.requestRender();
  }

  setReconstructionSplit(position: number): void {
    this.reconstruction?.setSplit(position);
    this.viewer?.scene.requestRender();
  }

  flyToReconstruction(view: ReconstructionCamera, options?: { animate?: boolean }): void {
    this.reconstruction?.flyTo(view, options?.animate !== false);
  }

  onReconstructionGroundStatus(listener: (datasetId: string, status: GroundStatus) => void): Unsubscribe {
    this.groundStatusListeners.add(listener);
    return () => this.groundStatusListeners.delete(listener);
  }

  onReconstructionModelError(listener: (pickId: string) => void): Unsubscribe {
    this.modelErrorListeners.add(listener);
    return () => this.modelErrorListeners.delete(listener);
  }

  onReconstructionPick(listener: (id: string) => void): Unsubscribe {
    this.pickListeners.add(listener);
    return () => this.pickListeners.delete(listener);
  }

  /**
   * What the scene stands on. A reconstruction shows a past or planned state,
   * so Google's present-day mesh is hidden while one is open, everywhere and
   * not only at the site: a dated aerial photo may be on the ground, and Google
   * content must not be combined with another base map. While the mesh is still
   * loading it is left alone, because a hidden tileset never loads and would
   * trip the startup timeout; onTileLoad calls back here.
   */
  private applyBase(viewer: Cesium.Viewer): void {
    const reconstructing = this.reconstruction !== null;
    viewer.scene.globe.show = reconstructing || !this.googleBase;
    if (this.gridLayer) this.gridLayer.show = !reconstructing;
    if (this.providerTileset && !this.detachTilesetListeners) this.providerTileset.show = !reconstructing;
  }

  onBasemapError(listener: () => void): Unsubscribe {
    this.basemapErrorListeners.add(listener);
    if (this.basemapFailed) listener();
    return () => this.basemapErrorListeners.delete(listener);
  }

  private reportBasemapFailure(): void {
    this.basemapFailed = true;
    this.basemapErrorListeners.forEach((listener) => listener());
  }

  private clearProviderLoadTimeout(): void {
    if (this.providerLoadTimeout === null) return;
    window.clearTimeout(this.providerLoadTimeout);
    this.providerLoadTimeout = null;
  }

  private isCurrentProvider(viewer: Cesium.Viewer, loadGeneration: number): boolean {
    return (
      this.viewer === viewer
      && !viewer.isDestroyed()
      && loadGeneration === this.providerLoadGeneration
      && !this.basemapFailed
    );
  }

  /**
   * Creates the Google tileset and hands it to the watcher. `attempt` is 1 for
   * the initial load and 2 for the single retry after content stalled. A
   * rejected creation (bad token, no network) is not retried: the ion endpoint
   * answer is cached by Cesium for the page's lifetime anyway.
   */
  private loadGoogleProvider(
    viewer: Cesium.Viewer,
    container: HTMLElement,
    loadGeneration: number,
    attempt: 1 | 2,
  ): void {
    void createGoogleTileset()
      .then((tileset) => {
        if (!this.isCurrentProvider(viewer, loadGeneration)) {
          tileset.destroy();
          return;
        }
        // The root tileset resolving only proves the ion endpoint answered.
        // Keep the startup timeout armed and the marker at google-loading
        // until a tile's content has actually loaded; see watchProviderTileset.
        viewer.scene.primitives.add(tileset);
        this.watchProviderTileset(viewer, container, tileset, loadGeneration, attempt);
        viewer.scene.requestRender();
      })
      .catch(() => this.activateGridFallback(viewer, container, loadGeneration));
  }

  /**
   * Decides when the Google provider counts as usable. Cesium reports tile
   * content failures only through `tileFailed` (never by rejecting the
   * already-resolved creation promise), so without these listeners failing or
   * stalled content would leave an empty scene with the globe hidden.
   *
   * - first `tileLoad`: content is rendering, so mark google-photorealistic and
   *   stop the startup timeout. No primitives are touched here: Cesium raises
   *   `tileLoad` during tileset traversal.
   * - `tileFailed` before any content loaded: one failed tile is not fatal while
   *   siblings are still in flight (Cesium keeps loading them), so judge only
   *   after a short pause, and only if nothing is left in flight and nothing has
   *   loaded (`tilesLoaded`). That is a stall: retry once with a fresh tileset
   *   (a transient failure showed up as a single 400 on the first tile request),
   *   and fall back to the grid if the second attempt stalls as well.
   * - `tileFailed` after content loaded: individual tiles fail routinely and the
   *   scene is still usable, so the listeners are already detached and Cesium's
   *   default console logging applies.
   * - neither event: the startup timeout (still armed across both attempts)
   *   falls back to the grid.
   */
  private watchProviderTileset(
    viewer: Cesium.Viewer,
    container: HTMLElement,
    tileset: Cesium.Cesium3DTileset,
    loadGeneration: number,
    attempt: 1 | 2,
  ): void {
    let stallCheck: number | null = null;
    const onTileLoad = (): void => {
      if (!this.isCurrentProvider(viewer, loadGeneration)) return;
      this.detachTilesetListeners?.();
      this.detachTilesetListeners = null;
      this.clearProviderLoadTimeout();
      container.dataset.spatialBasemap = "google-photorealistic";
      this.applyBase(viewer);
      this.drawOverlays(viewer);
      this.drawCoastline(viewer);
      viewer.scene.requestRender();
    };
    const onTileFailed = (): void => {
      if (stallCheck !== null) return;
      stallCheck = window.setTimeout(() => {
        stallCheck = null;
        if (!this.isCurrentProvider(viewer, loadGeneration) || tileset.isDestroyed()) return;
        // Still loading something: the next failure, a tileLoad or the startup
        // timeout decides.
        if (!tileset.tilesLoaded) return;
        this.failProviderAttempt(viewer, container, loadGeneration, attempt);
      }, GOOGLE_STALL_CHECK_MS);
    };
    tileset.tileLoad.addEventListener(onTileLoad);
    tileset.tileFailed.addEventListener(onTileFailed);
    this.providerTileset = tileset;
    this.detachTilesetListeners = () => {
      if (stallCheck !== null) {
        window.clearTimeout(stallCheck);
        stallCheck = null;
      }
      tileset.tileLoad.removeEventListener(onTileLoad);
      tileset.tileFailed.removeEventListener(onTileFailed);
    };
  }

  /** Content stalled: nothing in flight and nothing loaded. */
  private failProviderAttempt(
    viewer: Cesium.Viewer,
    container: HTMLElement,
    loadGeneration: number,
    attempt: 1 | 2,
  ): void {
    if (!this.isCurrentProvider(viewer, loadGeneration)) return;
    if (attempt === 2) {
      this.activateGridFallback(viewer, container, loadGeneration);
      return;
    }
    this.removeProviderTileset(viewer);
    this.loadGoogleProvider(viewer, container, loadGeneration, 2);
  }

  private removeProviderTileset(viewer: Cesium.Viewer): void {
    this.detachTilesetListeners?.();
    this.detachTilesetListeners = null;
    const tileset = this.providerTileset;
    this.providerTileset = null;
    if (!tileset || viewer.isDestroyed()) return;
    if (!tileset.isDestroyed()) viewer.scene.primitives.remove(tileset);
    if (!tileset.isDestroyed()) tileset.destroy();
  }

  private activateGridFallback(
    viewer: Cesium.Viewer,
    container: HTMLElement,
    loadGeneration: number,
  ): void {
    if (
      this.viewer !== viewer
      || viewer.isDestroyed()
      || loadGeneration !== this.providerLoadGeneration
      || this.basemapFailed
    ) return;
    this.clearProviderLoadTimeout();
    this.removeProviderTileset(viewer);
    this.googleBase = false;
    this.gridLayer = addDeterministicGrid(viewer);
    this.applyBase(viewer);
    container.dataset.spatialBasemap = "grid-fallback";
    this.drawOverlays(viewer);
    this.drawCoastline(viewer);
    viewer.scene.requestRender();
    this.reportBasemapFailure();
  }
}
