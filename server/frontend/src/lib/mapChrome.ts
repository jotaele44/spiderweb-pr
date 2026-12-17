// The Spatial map covers the whole window (federation GUI standard 4.1) and
// everything else floats over it, the classification banner included. These
// figures say how much of its top edge is covered, for the map's own controls,
// its camera, and the rail and inspector (--chrome-top, overlay-shell.css).

/** Height of the classification banner, which is overlaid on the top of the map. */
export const BANNER_PX = 18;

/**
 * Map pixels covered at the top. With the chrome showing, that is everything
 * above the workspace (banner, command bar and tab strip); in immersive view,
 * only the banner. `workspaceTop` is in window coordinates, which are the map's.
 */
export function mapTopInset(workspaceTop: number, immersive: boolean): number {
  return immersive ? BANNER_PX : Math.max(BANNER_PX, Math.round(workspaceTop));
}
