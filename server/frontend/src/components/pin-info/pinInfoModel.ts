// Pure helpers behind the pin information panel: which side of the map the
// panel goes on, and how a pin's properties are sorted into content previews,
// sources and typed fields. No React, no MapLibre: everything here is unit
// tested on plain values.

const URL_RE = /^https?:\/\/\S+$/i;
const IMAGE_EXT_RE = /\.(png|jpe?g|gif|webp|avif|svg)(?:[?#].*)?$/i;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;
const SOURCE_KEY_RE = /(source|provenance|agency|origin|reference|citation|dataset|feed|publisher|provider|attribution|reported_by|collected_by|url|link|href|doi)/i;
const PREVIEW_KEY_RE = /(description|summary|narrative|note|comment|detail|text|body|abstract|excerpt|caption|headline|image|photo|thumbnail|picture|media)/i;
const IMAGE_KEY_RE = /(image|photo|thumbnail|picture|img)/i;
const TITLE_KEYS = ["title", "name", "label", "display_name", "case_id", "asset_id", "id"];
const LONG_TEXT = 80;

/** A pin's record: whatever the map feature or the page's data holds for it. */
export type PinProperties = Record<string, unknown>;

/** The data type a value is shown as. */
export type PinValueType = "text" | "number" | "boolean" | "date" | "url" | "image" | "list" | "object" | "empty";

/** Which edge of the uncovered map the panel sits against. */
export type PanelSide = "left" | "right";

/** How much of each map edge is covered by chrome, in CSS pixels. */
export interface PanelInsets {
  top?: number;
  right?: number;
  bottom?: number;
  left?: number;
}

/** Every string the panel shows; pass `labels` to translate any of them. */
export interface PinInfoLabels {
  preview: string;
  details: string;
  close: string;
  overlapping: string;
  previous: string;
  next: string;
  choose: string;
  jump: string;
  jumpPlaceholder: string;
  hideEmpty: string;
  raw: string;
  previews: string;
  sources: string;
  fields: string;
  noPreviews: string;
  noSources: string;
  noMatch: string;
  filterType: string;
  allTypes: string;
  field: string;
  type: string;
  value: string;
  of: string;
  imagePreview: string;
  clickHint: string;
  openFull: string;
  untitled: string;
  types: Record<PinValueType, string>;
}

/** Translations for some or all of the panel's strings. */
export type PinInfoLabelOverrides = Partial<Omit<PinInfoLabels, "types">> & {
  types?: Partial<Record<PinValueType, string>>;
};

export const PIN_INFO_LABELS: PinInfoLabels = {
  preview: "Preview",
  details: "Details",
  close: "Close location panel",
  overlapping: "Overlapping locations",
  previous: "Previous location",
  next: "Next location",
  choose: "Choose location",
  jump: "Jump to section",
  jumpPlaceholder: "Jump to section…",
  hideEmpty: "Hide empty",
  raw: "Raw JSON",
  previews: "Content previews",
  sources: "Sources",
  fields: "Data types",
  noPreviews: "No text, image or media fields on this record.",
  noSources: "No source or provenance fields on this record.",
  noMatch: "No fields match.",
  filterType: "Filter by data type",
  allTypes: "All types",
  field: "Field",
  type: "Type",
  value: "Value",
  of: "of",
  imagePreview: "{label} preview",
  clickHint: "Click the pin for the full panel.",
  openFull: "Open full panel",
  untitled: "Untitled location",
  types: {
    text: "text",
    number: "number",
    boolean: "boolean",
    date: "date",
    url: "link",
    image: "image",
    list: "list",
    object: "object",
    empty: "empty",
  },
};

/** The sections of the panel body, in order; labels are PIN_INFO_LABELS keys. */
export const PANEL_SECTIONS = ["previews", "sources", "fields"] as const;
export type PanelSection = (typeof PANEL_SECTIONS)[number];

/** True only for absolute http(s) URLs, the only kind ever rendered as a link
 *  or image (a `javascript:` value must never reach an href). */
export function isSafeUrl(value: unknown): boolean {
  if (typeof value !== "string" || !URL_RE.test(value.trim())) return false;
  try {
    const { protocol } = new URL(value.trim());
    return protocol === "http:" || protocol === "https:";
  } catch {
    return false;
  }
}

/** MapLibre flattens nested feature properties to JSON strings; undo that. */
export function parseMaybeJson(value: unknown): unknown {
  if (typeof value !== "string") return value;
  const text = value.trim();
  if (!(text.startsWith("{") && text.endsWith("}")) && !(text.startsWith("[") && text.endsWith("]"))) return value;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return value;
  }
}

/** `case_id` -> "Case id", `sourceUrl` -> "Source url". */
export function humanizeKey(key: string): string {
  const words = key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_\-.]+/g, " ")
    .trim()
    .toLowerCase();
  return words ? words[0].toUpperCase() + words.slice(1) : key;
}

export interface DescribedValue {
  type: PinValueType;
  value: unknown;
  text: string;
}

/** The data type of one property value and the text it is shown as. */
export function describeValue(raw: unknown): DescribedValue {
  const value = parseMaybeJson(raw);
  if (value === null || value === undefined || (typeof value === "string" && value.trim() === "")) {
    return { type: "empty", value, text: "—" };
  }
  if (typeof value === "boolean") return { type: "boolean", value, text: value ? "true" : "false" };
  if (typeof value === "number") return { type: "number", value, text: String(value) };
  if (Array.isArray(value)) {
    if (value.length === 0) return { type: "empty", value, text: "—" };
    return { type: "list", value, text: JSON.stringify(value, null, 2) };
  }
  if (typeof value === "object") {
    if (Object.keys(value).length === 0) return { type: "empty", value, text: "—" };
    return { type: "object", value, text: JSON.stringify(value, null, 2) };
  }
  // Strings are what is left from data; bigints, symbols and functions can
  // only come from code, and are shown as their own text or their type.
  const text = typeof value === "string"
    ? value
    : typeof value === "bigint" || typeof value === "symbol" ? value.toString() : typeof value;
  if (isSafeUrl(text)) return { type: IMAGE_EXT_RE.test(text) ? "image" : "url", value: text.trim(), text: text.trim() };
  if (ISO_DATE_RE.test(text.trim())) return { type: "date", value: text, text };
  return { type: "text", value: text, text };
}

function firstText(properties: PinProperties, keys: readonly string[]): string | null {
  for (const key of keys) {
    const described = describeValue(properties[key]);
    if (described.type !== "empty" && described.type !== "object" && described.type !== "list") return described.text;
  }
  return null;
}

export interface PinField extends DescribedValue {
  key: string;
  label: string;
  isSource: boolean;
  isPreview: boolean;
}

export interface PinRecord {
  /** null when nothing names the pin; the panel shows its `untitled` label. */
  title: string | null;
  subtitle: string | null;
  fields: PinField[];
  previews: PinField[];
  sources: PinField[];
  types: PinValueType[];
}

export interface PinRecordOptions {
  titleKey?: string;
  subtitleKey?: string;
  sourceKeys?: readonly string[];
  previewKeys?: readonly string[];
  /** MapLibre bookkeeping such as `cluster`; still shown in the raw JSON. */
  hiddenKeys?: readonly string[];
}

/**
 * Sort every property of a pin into the panel's three views. `fields` always
 * holds 100% of the properties, in their original order; `previews` and
 * `sources` are views onto the same entries.
 */
export function buildPinRecord(properties: unknown, options: PinRecordOptions = {}): PinRecord {
  const props: PinProperties = properties && typeof properties === "object" ? (properties as PinProperties) : {};
  const { titleKey, subtitleKey, sourceKeys = [], previewKeys = [], hiddenKeys = [] } = options;
  const fields: PinField[] = [];
  for (const key of Object.keys(props)) {
    if (hiddenKeys.includes(key)) continue;
    const described = describeValue(props[key]);
    const isSource = described.type !== "empty" && (
      sourceKeys.includes(key) || SOURCE_KEY_RE.test(key) || described.type === "url"
    );
    const isPreview = described.type !== "empty" && (
      previewKeys.includes(key)
      || described.type === "image"
      || (described.type === "url" && IMAGE_KEY_RE.test(key))
      || (described.type === "text" && (described.text.length >= LONG_TEXT || PREVIEW_KEY_RE.test(key)))
    );
    fields.push({ key, label: humanizeKey(key), ...described, isSource, isPreview });
  }
  const title = firstText(props, titleKey ? [titleKey, ...TITLE_KEYS] : TITLE_KEYS);
  const subtitle = subtitleKey ? firstText(props, [subtitleKey]) : null;
  return {
    title,
    subtitle,
    fields,
    previews: fields.filter((field) => field.isPreview),
    sources: fields.filter((field) => field.isSource),
    types: [...new Set(fields.map((field) => field.type))],
  };
}

/** A pin's screen position; a cluster weighs its point count. */
export interface ScreenPoint {
  x: number;
  y?: number | null;
  weight?: number;
}

/**
 * Panel widths in CSS pixels. pinInfo.css lays the panel out with the same
 * numbers (`--pin-info-w`, `--pin-info-min-w`); change both together.
 */
export const PIN_PANEL_WIDTHS = Object.freeze({ preview: 340, full: 420, min: 220 });

/**
 * How far past a pin's centre its marker reaches; a panel edge closer than this
 * to the pointer still covers the pin.
 */
const PIN_CLEARANCE = 8;

export interface PanelWidthInput {
  width: number;
  insets?: PanelInsets;
  gap?: number;
  mode?: "preview" | "full";
}

/**
 * The width the panel takes in a map `width` pixels wide, exactly as
 * pinInfo.css lays it out: at most its nominal width, never wider than the
 * uncovered frame, and a preview no wider than half that frame (but at least
 * `PIN_PANEL_WIDTHS.min`), so the half away from the pointer stays clear.
 */
export function pinPanelWidth({ width, insets = {}, gap = 12, mode = "preview" }: PanelWidthInput): number {
  const room = Math.max(0, (width || 0) - (insets.left ?? 0) - (insets.right ?? 0) - gap * 2);
  if (mode === "full") return Math.min(PIN_PANEL_WIDTHS.full, room);
  return Math.min(PIN_PANEL_WIDTHS.preview, Math.max(PIN_PANEL_WIDTHS.min, room / 2), room);
}

export interface PanelSideInput {
  points?: readonly (ScreenPoint | null | undefined)[];
  width: number;
  height?: number | null;
  insets?: PanelInsets;
  pointerX?: number | null;
  panelWidth?: number | null;
  gap?: number;
}

/**
 * The side of the uncovered map frame with fewer pins on it. Ties go opposite
 * the pointer. Given the panel's width (`panelWidth`, as pinPanelWidth reports
 * it, and the `gap` it keeps from the frame's edge), a side whose panel would
 * cover the pointer, and so the pin under it, gives way to the other side when
 * that one leaves the pointer clear.
 */
export function choosePanelSide({
  points = [],
  width,
  height = null,
  insets = {},
  pointerX = null,
  panelWidth = null,
  gap = 12,
}: PanelSideInput): PanelSide {
  const left = insets.left ?? 0;
  const right = width - (insets.right ?? 0);
  const top = insets.top ?? 0;
  const bottom = height == null ? Infinity : height - (insets.bottom ?? 0);
  if (!(right > left)) return "right";
  const mid = (left + right) / 2;
  let leftWeight = 0;
  let rightWeight = 0;
  for (const point of points) {
    if (!point || !Number.isFinite(point.x) || point.x < left || point.x > right) continue;
    if (typeof point.y === "number" && Number.isFinite(point.y) && (point.y < top || point.y > bottom)) continue;
    const weight = typeof point.weight === "number" && Number.isFinite(point.weight) && point.weight > 0 ? point.weight : 1;
    if (point.x < mid) leftWeight += weight;
    else rightWeight += weight;
  }
  const pointer = typeof pointerX === "number" && Number.isFinite(pointerX) ? pointerX : null;
  let side: PanelSide = "right";
  if (leftWeight < rightWeight) side = "left";
  else if (rightWeight < leftWeight) side = "right";
  else if (pointer != null) side = pointer < mid ? "right" : "left";
  if (pointer == null || panelWidth == null || !(panelWidth > 0)) return side;
  const covers = (candidate: PanelSide) => {
    const start = candidate === "left" ? left + gap : right - gap - panelWidth;
    return pointer >= start - PIN_CLEARANCE && pointer <= start + panelWidth + PIN_CLEARANCE;
  };
  const other: PanelSide = side === "left" ? "right" : "left";
  return covers(side) && !covers(other) ? other : side;
}
