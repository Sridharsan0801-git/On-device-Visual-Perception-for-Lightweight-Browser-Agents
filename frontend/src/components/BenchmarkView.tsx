import { Activity, Clock3, Gauge, ShieldCheck } from "lucide-react";
import { useBenchmark } from "../hooks/useBenchmark";

const metricLabels: Record<string, string> = {
  pii_precision: "PII precision", pii_recall: "PII recall", pii_f1: "PII F1",
  redaction_preservation: "Redaction preservation", cold_ocr_ms: "Cold OCR", warm_ocr_ms: "Warm OCR",
};

export default function BenchmarkView() {
  const { result, error } = useBenchmark();
  return <section className="benchmark-pane">
    <div className="section-heading"><div><div className="section-label">CONTROLLED LOCAL MEASUREMENTS</div><h2>Benchmarks & metrics</h2></div>{result && <span className="observation-id">{result.benchmark_id}</span>}</div>
    {!result ? <div className="preview-empty">{error || "Loading benchmark result…"}</div> : <>
      <div className="benchmark-meta"><span>Environment: {result.environment}</span><span>Measured: {new Date(result.created_at).toLocaleString()}</span><span>Schema v{result.schema_version}</span></div>
      <div className="metric-grid">{Object.entries(result.metrics).map(([key, value]) => <article className="metric-tile" key={key}>
        {key.includes("ocr") ? <Clock3 size={17} /> : key.includes("pii") ? <ShieldCheck size={17} /> : <Gauge size={17} />}
        <span>{metricLabels[key] ?? key.replaceAll("_", " ")}</span><strong>{key.endsWith("_ms") ? `${value.toFixed(2)} ms` : `${(value * 100).toFixed(1)}%`}</strong>
      </article>)}</div>
      <div className="section-heading case-heading"><div><div className="section-label">FIXTURE RESULTS</div><h2>{result.cases.length} measured cases</h2></div><Activity size={18} className="muted-icon" /></div>
      <div className="table-wrap"><table><thead><tr><th>CASE</th><th>DETECTED</th><th>EXPECTED</th><th>REDACTED</th><th>RESULT</th></tr></thead><tbody>{result.cases.map((row, index) => <tr key={`${String(row.name ?? "case")}-${index}`}><td>{String(row.name ?? `Case ${index + 1}`)}</td><td>{String(row.detected ?? "—")}</td><td>{String(row.expected ?? "—")}</td><td>{String(row.redacted ?? "—")}</td><td>{String(row.result ?? "measured")}</td></tr>)}</tbody></table></div>
    </>}
  </section>;
}