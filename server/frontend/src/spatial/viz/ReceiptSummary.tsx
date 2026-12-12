import { shortHash } from "../accessPoints/accessPointsApi";
import { EVIDENCE_CLASSES, type VizReceipt } from "./vizApi";

export const NOT_EVIDENCE_SENTENCE = "A drawn line is not evidence of a connection; the receipt records what each element rests on.";

/** What a render was built from and whether it passed validation. */
export function ReceiptSummary({ receipt }: { receipt: VizReceipt }) {
  const errors = receipt.validation.issues.filter((issue) => issue.severity === "error");
  const warnings = receipt.validation.issues.filter((issue) => issue.severity === "warning");
  return (
    <div className="viz-receipt">
      <h3>Receipt</h3>
      <dl className="viz-facts">
        <dt>Validation</dt>
        <dd>{receipt.validation.status}</dd>
        <dt>Snapshot</dt>
        <dd>
          {receipt.inputs.snapshot_id} {receipt.inputs.snapshot_version} ({shortHash(receipt.inputs.manifest_sha256)})
        </dd>
        <dt>Reference frame</dt>
        <dd>
          {receipt.reference_frame.crs}, vertical datum {receipt.reference_frame.vertical_datum}
        </dd>
        <dt>Evidence</dt>
        <dd>{EVIDENCE_CLASSES.map((name) => `${name} ${receipt.evidence_counts[name]}`).join(" · ")}</dd>
        <dt>Observation dates</dt>
        <dd>{receipt.observation_dates.length > 0 ? receipt.observation_dates.join(", ") : "none recorded"}</dd>
        <dt>Output</dt>
        <dd>
          {receipt.output.file} ({shortHash(receipt.output.sha256)})
        </dd>
        <dt>Render</dt>
        <dd>{shortHash(receipt.render_id)}</dd>
      </dl>
      {errors.length > 0 && (
        <ul className="viz-issues" aria-label="Validation errors">
          {errors.map((issue, index) => (
            <li key={`${issue.code}-${index}`}>
              <strong>{issue.code}</strong>: {issue.message}
            </li>
          ))}
        </ul>
      )}
      {warnings.length > 0 && (
        <ul className="viz-issues viz-warnings" aria-label="Validation warnings">
          {warnings.map((issue, index) => (
            <li key={`${issue.code}-${index}`}>
              <strong>{issue.code}</strong> (warning): {issue.message}
            </li>
          ))}
        </ul>
      )}
      <details>
        <summary>Processing steps</summary>
        <ol>
          {receipt.processing_steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      </details>
      <p className="subtle">{NOT_EVIDENCE_SENTENCE}</p>
    </div>
  );
}
