import type { PriisData, QueryResponse } from "../types/priis";

const normalize = (text: string) => text.trim().normalize("NFC").toLocaleLowerCase("en-US");

/** A literal lookup of the loaded records, never a semantic or evidence-ranking model. */
export function runPriisQuery(query: string, data: PriisData): Promise<QueryResponse> {
  const normalized = normalize(query);
  const exact = normalized ? data.anomalies.filter((a) => normalize(a.id) === normalized) : [];
  const matches = exact.length ? exact : normalized
    ? data.anomalies.filter((a) => [a.title, a.category].some((field) => normalize(field).includes(normalized)))
    : [];
  const breakdown = { T1: 0, T2: 0, T3: 0, T4: 0 };
  const relevant = matches.length === 1 ? matches[0] : undefined;
  const events = relevant ? data.events.filter((event) => relevant.events.includes(event.id)) : [];
  let untieredCount = 0;
  const evidence = events.map((event) => {
    const tier = event.tier && Object.prototype.hasOwnProperty.call(breakdown, event.tier) ? event.tier : null;
    if (tier) breakdown[tier] += 1;
    else untieredCount += 1;
    return {
      tier,
      label: event.label,
      detail: `${event.kind} event at ${event.siteId} on ${event.at}`,
      entity: { kind: "event" as const, id: event.id },
    };
  });
  return Promise.resolve({
    finding: relevant
      ? `Matched loaded record ${relevant.id}: ${relevant.title}. Literal lookup only, not an independently verified finding.`
      : !normalized ? "Enter an anomaly ID, title phrase or category."
      : matches.length > 1 ? `${matches.length} loaded records match. Enter an exact anomaly ID to disambiguate.`
      : "No matching anomaly in the loaded records. This does not establish absence in the underlying sources.",
    evidence,
    sourceTierBreakdown: breakdown,
    untieredCount,
    confidence: relevant?.confidence ?? null,
    contradictions: relevant?.contradictions ?? [],
    missingData: relevant ? ["Verify linked records and source provenance before drawing conclusions."] : [],
    recommendedAction: relevant ? "Inspect the matched record and its source ledger."
      : "Refine the lookup using a loaded anomaly ID, title phrase or category."
  });
}
