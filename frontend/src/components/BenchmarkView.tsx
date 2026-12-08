import { Activity, ArrowDownToLine, Clock3, Cpu, Gauge, MemoryStick, ShieldCheck } from "lucide-react";
import { useBenchmark } from "../hooks/useBenchmark";

interface DetectionSummary {
  precision?: number;
  recall?: number;
  f1?: number;
  mean_iou?: number;
  per_type?: Record<string, Record<string, number>>;
}

interface ProfileResult {
  detection?: DetectionSummary;
  mean_stages?: Record<string, number>;
  scale?: number;
}

const stageLabels: Record<string, string> = {
  capture_ms: "Capture", ocr_ms: "OCR", ui_detection_ms: "UI detection", privacy_mask_ms: "Privacy mask",
  planning_ms: "Planning", action_ms: "Action", verification_ms: "Verification",
};

function show(value: number | undefined, digits = 1) {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
}

function escapeLatex(value: string) {
  return value.replaceAll("\\", "\\textbackslash{}").replaceAll("_", "\\_").replaceAll("%", "\\%").replaceAll("&", "\\&");
}

export default function BenchmarkView() {
  const { result, error } = useBenchmark();
  const profiles = (result?.details?.profiles ?? {}) as Record<string, ProfileResult>;
  const profileRows = Object.entries(profiles);
  const metrics = result?.metrics ?? {};
  const stageValues = Object.keys(stageLabels).map((key) => [key, metrics[key]] as const).filter(([, value]) => typeof value === "number");
  const maxStage = Math.max(1, ...stageValues.map(([, value]) => value ?? 0));

  function exportReport(format: "csv" | "md" | "tex") {
    if (!result) return;
    const rows = [
      ["profile", "latency_ms", "detection_f1", "mean_iou", "peak_rss_mb", "process_cpu_mean_percent"],
      ...profileRows.map(([name, profile]) => [name, String(profile.mean_stages?.total_step_ms ?? ""),
        String(profile.detection?.f1 ?? ""), String(profile.detection?.mean_iou ?? ""),
        String(profile.mean_stages?.peak_rss_mb ?? ""), String(profile.mean_stages?.process_cpu_mean_percent ?? "")]),
    ];
    let text = "";
    let mime = "text/plain";
    let extension = format;
    if (format === "csv") {
      text = rows.map((row) => row.map((cell) => `"${cell.replaceAll('"', '""')}"`).join(",")).join("\n");
      mime = "text/csv";
    } else if (format === "md") {
      text = `| ${rows[0].join(" | ")} |\n| ${rows[0].map(() => "---:").join(" | ")} |\n${rows.slice(1).map((row) => `| ${row.join(" | ")} |`).join("\n")}`;
    } else {
      text = `\\begin{tabular}{lrrrrr}\n${rows.map((row) => `${row.map(escapeLatex).join(" & ")} \\\\`).join("\n")}\n\\end{tabular}`;
    }
    const url = window.URL.createObjectURL(new Blob([text], { type: mime }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `adaptive-benchmark.${extension}`;
    link.click();
    window.URL.revokeObjectURL(url);
  }

  return <section className="benchmark-pane">
    <div className="section-heading"><div><div className="section-label">RESEARCH EVALUATION</div><h2>Evaluation & adaptive optimization</h2></div>{result && <span className="observation-id">{result.benchmark_id}</span>}</div>
    {!result ? <div className="preview-empty">{error || "Loading benchmark result…"}</div> : <>
      <div className="benchmark-meta"><span>Environment: {result.environment}</span><span>Measured: {new Date(result.created_at).toLocaleString()}</span><span>Schema v{result.schema_version}</span></div>
      <div className="export-actions" aria-label="Export research table">
        <button className="button-secondary" onClick={() => exportReport("csv")}><ArrowDownToLine size={14} />CSV</button>
        <button className="button-secondary" onClick={() => exportReport("md")}><ArrowDownToLine size={14} />Markdown</button>
        <button className="button-secondary" onClick={() => exportReport("tex")}><ArrowDownToLine size={14} />LaTeX</button>
      </div>

      <div className="studio-grid">
        <section className="studio-section"><div className="section-heading"><div><div className="section-label">BALANCED CPU PROFILE</div><h2>Processing time waterfall</h2></div><Clock3 size={17} className="muted-icon" /></div>
          {stageValues.length ? <div className="waterfall">{stageValues.map(([key, value]) => <div className="waterfall-row" key={key}>
            <span>{stageLabels[key]}</span><div><i style={{ width: `${Math.max(1, (value ?? 0) / maxStage * 100)}%` }} /></div><b>{show(value, 2)} ms</b>
          </div>)}<strong className="waterfall-total">Total step {show(metrics.total_step_ms, 2)} ms</strong></div> : <p className="muted">Stage timings are not present in this benchmark.</p>}
        </section>
        <section className="studio-section"><div className="section-heading"><div><div className="section-label">RESOURCE / PRIVACY</div><h2>Runtime envelope</h2></div><ShieldCheck size={17} className="muted-icon" /></div>
          <div className="runtime-stats">
            <div><MemoryStick size={16} /><span>Baseline RSS</span><strong>{show(metrics.baseline_rss_mb)} MB</strong></div>
            <div><MemoryStick size={16} /><span>Peak RSS</span><strong>{show(metrics.peak_rss_mb)} MB</strong></div>
            <div><MemoryStick size={16} /><span>Inference Δ</span><strong>{show(metrics.inference_memory_delta_mb)} MB</strong></div>
            <div><Cpu size={16} /><span>Mean CPU</span><strong>{show(metrics.process_cpu_mean_percent)}%</strong></div>
            <div><Cpu size={16} /><span>Peak CPU</span><strong>{show(metrics.process_cpu_peak_percent)}%</strong></div>
            <div><ShieldCheck size={16} /><span>Raw bytes uploaded</span><strong>{show(metrics.raw_screenshots_uploaded_bytes, 0)} B</strong></div>
            <div><ShieldCheck size={16} /><span>Raw DOM uploaded</span><strong>{show(metrics.raw_dom_bytes_uploaded, 0)} B</strong></div>
            <div><ShieldCheck size={16} /><span>Raw PII leaks</span><strong>{show(metrics.raw_pii_leaked_count, 0)}</strong></div>
            <div><Gauge size={16} /><span>PII leakage rate</span><strong>{show(metrics.privacy_leakage_rate_percent)}%</strong></div>
            <div><Activity size={16} /><span>Safe-region preserved</span><strong>{show(metrics.safe_region_preservation_percent)}%</strong></div>
            <div><Clock3 size={16} /><span>Cold / warm</span><strong>{show(metrics.cold_start_ms)} / {show(metrics.warm_start_ms)} ms</strong></div>
          </div>
        </section>
      </div>

      <section className="studio-section studio-wide"><div className="section-heading"><div><div className="section-label">PROFILE FRONTIER</div><h2>CPU profile comparison</h2></div><span className="muted">Latency vs. detection F1</span></div>
        {profileRows.length ? <>
          <div className="detection-overview"><div><strong>{show((metrics.detection_precision ?? 0) * 100)}%</strong><span>Precision</span></div>
            <div><strong>{show((metrics.detection_recall ?? 0) * 100)}%</strong><span>Recall</span></div>
            <div><strong>{show((metrics.detection_f1 ?? 0) * 100)}%</strong><span>F1</span></div>
            <div><strong>{show((metrics.detection_mean_iou ?? 0) * 100)}%</strong><span>Mean IoU @ 0.5</span></div>
          </div>
          <div className="table-wrap"><table><thead><tr><th>ELEMENT TYPE</th><th>PRECISION</th><th>RECALL</th><th>F1</th><th>MEAN IoU</th></tr></thead><tbody>
            {Object.entries(profileRows.find(([name]) => name === "balanced_cpu")?.[1].detection?.per_type ?? {})
              .map(([name, values]) => <tr key={name}><td>{name}</td><td>{show(values.precision * 100)}%</td>
                <td>{show(values.recall * 100)}%</td><td>{show(values.f1 * 100)}%</td><td>{show(values.mean_iou * 100)}%</td></tr>)}
          </tbody></table></div>
          <div className="pareto-chart" role="img" aria-label="Pareto chart of profile latency and detection F1">
            <span className="axis-y">F1</span><span className="axis-x">Mean step latency</span>
            <svg viewBox="0 0 640 190" preserveAspectRatio="none">
              <path d="M42 12 V158 H624" />
              {[0, 1, 2, 3, 4].map((line) => <path key={line} className="chart-gridline" d={`M42 ${20 + line * 34} H624`} />)}
              {profileRows.map(([name, profile], index) => {
                const latency = profile.mean_stages?.total_step_ms ?? 0;
                const maxLatency = Math.max(1, ...profileRows.map(([, item]) => item.mean_stages?.total_step_ms ?? 0));
                const f1 = profile.detection?.f1 ?? 0;
                const x = 56 + latency / maxLatency * 540;
                const y = 154 - f1 * 130;
                return <g key={name}><circle cx={x} cy={y} r="6" className={`pareto-point point-${index}`} /><text x={Math.min(x + 9, 550)} y={y - 8}>{name}</text></g>;
              })}
            </svg>
          </div>
          <div className="table-wrap"><table><thead><tr><th>PROFILE</th><th>SCALE</th><th>LATENCY</th><th>F1</th><th>MEAN IoU</th><th>PEAK RSS</th><th>MEAN CPU</th></tr></thead><tbody>
            {profileRows.map(([name, profile]) => <tr key={name}><td>{name}</td><td>{show(profile.scale, 2)}×</td>
              <td>{show(profile.mean_stages?.total_step_ms, 2)} ms</td><td>{show((profile.detection?.f1 ?? 0) * 100)}%</td>
              <td>{show((profile.detection?.mean_iou ?? 0) * 100)}%</td><td>{show(profile.mean_stages?.peak_rss_mb)} MB</td>
              <td>{show(profile.mean_stages?.process_cpu_mean_percent)}%</td></tr>)}
          </tbody></table></div>
        </> : <p className="muted">Profile comparison data is not present in this benchmark.</p>}
      </section>

      <div className="section-heading case-heading"><div><div className="section-label">EVALUATION CASES</div><h2>{result.cases.length} measured cases</h2></div><Activity size={18} className="muted-icon" /></div>
      <div className="evaluation-summary"><strong>{show(metrics.task_success_rate_percent)}%</strong><span>Task success rate</span>
        <i style={{ width: `${Math.max(0, Math.min(100, metrics.task_success_rate_percent ?? 0))}%` }} /></div>
      <div className="table-wrap"><table><thead><tr><th>CASE</th><th>PROFILE</th><th>STATUS</th><th>STEPS</th><th>OUTCOME</th></tr></thead><tbody>{result.cases.map((row, index) => <tr key={`${String(row.name ?? row.page ?? "case")}-${index}`}>
        <td>{String(row.name ?? row.page ?? `Case ${index + 1}`)}</td><td>{String(row.profile ?? "task")}</td>
        <td>{String(row.status_code ?? (row.page_ready === false ? "unavailable" : "measured"))}</td>
        <td>{String(row.steps_taken ?? "—")}</td><td>{String(row.failure_reason || (row.success === true ? "success" : row.result ?? "measured"))}</td>
      </tr>)}</tbody></table></div>
    </>}
  </section>;
}