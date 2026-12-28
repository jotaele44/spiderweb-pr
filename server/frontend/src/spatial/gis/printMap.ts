/**
 * Map print/export: a PNG of the current map canvas with scale, north arrow,
 * attribution and extent text composited in, plus a JSON sidecar recording
 * what the image shows (extent, zoom, layers, source contract) for provenance.
 */
import type * as maplibregl from "maplibre-gl";

export interface PrintSidecar {
  contract: "spiderweb-map-print/1.0";
  producer_repo: string;
  generated_at: string;
  bbox: [number, number, number, number];
  center: [number, number];
  zoom: number;
  bearing: number;
  pitch: number;
  layers: { layer_id: string; opacity: number }[];
  attribution: string;
  scale_text: string;
}

/**
 * Plain text of a source attribution (which MapLibre styles carry as HTML,
 * e.g. `<a href=…>© OpenStreetMap</a>`). Parsed into an inert DOMParser
 * document — never executed, never inserted into the page — and only its text
 * content is kept (minus any angle brackets), so no markup survives into the
 * print footer or sidecar.
 */
export function plainTextAttribution(html: string): string {
  const text = new DOMParser().parseFromString(html, "text/html").body.textContent;
  // Drop every angle bracket left in the text so nothing tag-shaped survives
  // even if a later consumer renders this string as HTML.
  return text.replace(/[<>]/g, "").replace(/\s+/g, " ").trim();
}

/** Metres per CSS pixel at the map centre (Web Mercator). */
export function metresPerPixel(lat: number, zoom: number): number {
  return (156543.03392 * Math.cos((lat * Math.PI) / 180)) / 2 ** zoom;
}

/** A round scale-bar length (1/2/5 × 10^n m) no wider than maxPx pixels. */
export function scaleBar(lat: number, zoom: number, maxPx = 120): { px: number; label: string } {
  const mpp = metresPerPixel(lat, zoom);
  const maxM = mpp * maxPx;
  const magnitude = 10 ** Math.floor(Math.log10(maxM));
  const step = [5, 2, 1].map((f) => f * magnitude).find((m) => m <= maxM) ?? magnitude;
  return { px: step / mpp, label: step >= 1000 ? `${step / 1000} km` : `${step} m` };
}

export function buildPrintSidecar(input: {
  producerRepo: string;
  bbox: [number, number, number, number];
  center: [number, number];
  zoom: number;
  bearing: number;
  pitch: number;
  layers: Record<string, number>;
  attribution: string;
  now?: Date;
}): PrintSidecar {
  return {
    contract: "spiderweb-map-print/1.0",
    producer_repo: input.producerRepo,
    generated_at: (input.now ?? new Date()).toISOString(),
    bbox: input.bbox,
    center: input.center,
    zoom: Math.round(input.zoom * 100) / 100,
    bearing: Math.round(input.bearing),
    pitch: Math.round(input.pitch),
    layers: Object.entries(input.layers).map(([layer_id, opacity]) => ({ layer_id, opacity })),
    attribution: input.attribution,
    scale_text: scaleBar(input.center[1], input.zoom).label,
  };
}

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadBlob(blob: Blob, filename: string) {
  download(blob, filename);
}

/** Wrap every token, including long source URLs, without silently truncating. */
export function wrapPrintText(text: string, maxWidth: number, measure: (text: string) => number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of text.trim().split(/\s+/)) {
    if (!word) continue;
    const candidate = line ? `${line} ${word}` : word;
    if (measure(candidate) <= maxWidth) { line = candidate; continue; }
    if (line) { lines.push(line); line = ""; }
    for (const char of word) {
      if (line && measure(line + char) > maxWidth) { lines.push(line); line = ""; }
      line += char;
    }
  }
  if (line) lines.push(line);
  return lines;
}

/** Capture the map on its next render (the drawing buffer is valid inside the render event). */
export function printMap(map: maplibregl.Map, sidecar: PrintSidecar): Promise<void> {
  return new Promise((resolve, reject) => {
    map.once("render", () => {
      try {
        const source = map.getCanvas();
        if (!source.width || !source.height || !source.clientWidth) throw new Error("Map canvas unavailable");
        const ratio = source.width / source.clientWidth;
        const out = document.createElement("canvas");
        out.width = source.width;
        const ctx = out.getContext("2d");
        if (!ctx) throw new Error("2D canvas unavailable");
        const font = `${Math.max(1, Math.round(12 * ratio))}px sans-serif`;
        const pad = Math.round(12 * ratio);
        const lineHeight = Math.round(18 * ratio);
        ctx.font = font;
        const maxWidth = out.width - 2 * pad;
        if (source.clientWidth < 240) throw new Error("Map canvas too narrow to print");
        const [w, s, e, n] = sidecar.bbox.map((v) => v.toFixed(4));
        const lines = [
          `Extent W ${w} S ${s} E ${e} N ${n}`,
          `Zoom ${sidecar.zoom} · bearing ${sidecar.bearing}° · pitch ${sidecar.pitch}°`,
          `Generated ${sidecar.generated_at}`,
          ...(sidecar.pitch ? ["Scale is approximate at the map center."] : []),
          sidecar.attribution || "Attribution unavailable",
          "Canvas capture; sidecar records catalog layers, not separate overlays.",
        ].flatMap((line) => wrapPrintText(line, maxWidth, (value) => ctx.measureText(value).width));
        const footer = pad * 2 + lineHeight * (lines.length + 1);
        out.height = source.height + footer;
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, out.width, out.height);
        ctx.drawImage(source, 0, 0);
        ctx.fillStyle = "#000000";
        ctx.strokeStyle = "#000000";
        ctx.font = font;
        ctx.textBaseline = "middle";
        const bar = scaleBar(sidecar.center[1], sidecar.zoom);
        const y = source.height + pad + lineHeight / 2;
        ctx.fillRect(pad, y, Math.round(bar.px * ratio), Math.max(2, Math.round(3 * ratio)));
        ctx.fillText(bar.label, pad + Math.round((6 + bar.px) * ratio), y);
        // Vector points north relative to the rotated map, never always up.
        ctx.save();
        ctx.translate(out.width - pad - 11 * ratio, y);
        ctx.rotate(-sidecar.bearing * Math.PI / 180);
        ctx.lineWidth = Math.max(1, 1.5 * ratio);
        ctx.beginPath();
        ctx.moveTo(0, 6 * ratio); ctx.lineTo(0, -6 * ratio);
        ctx.lineTo(-3 * ratio, -2 * ratio); ctx.moveTo(0, -6 * ratio); ctx.lineTo(3 * ratio, -2 * ratio);
        ctx.stroke(); ctx.restore();
        ctx.fillText("N", out.width - pad - 29 * ratio, y);
        lines.forEach((line, i) => ctx.fillText(line, pad, y + lineHeight * (i + 1)));
        const stamp = sidecar.generated_at.replace(/[:.]/g, "-");
        out.toBlob((blob) => {
          if (!blob) {
            reject(new Error("canvas export failed"));
            return;
          }
          download(blob, `${sidecar.producer_repo}-map-${stamp}.png`);
          download(new Blob([JSON.stringify(sidecar, null, 2)], { type: "application/json" }), `${sidecar.producer_repo}-map-${stamp}.json`);
          resolve();
        }, "image/png");
      } catch (error) {
        reject(error instanceof Error ? error : new Error(String(error)));
      }
    });
    map.triggerRepaint();
  });
}
