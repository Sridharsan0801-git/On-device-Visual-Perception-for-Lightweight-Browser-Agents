import { ShieldCheck, ShieldAlert } from "lucide-react";
import type { AgentEvent, SafeAgentContext } from "../types";

interface Props { events: AgentEvent[]; context?: SafeAgentContext; screenshot?: string; payloadJson?: string; }

export default function PrivacyPanel({ events, context, screenshot, payloadJson }: Props) {
  const categories = context?.privacy.masked_categories ?? [];
  return <div className="privacy-grid">
    <section className="privacy-preview">
      <div className="section-heading"><div><div className="section-label">LOCAL REDACTION</div><h2>Masked screen</h2></div><span className="safe-badge"><ShieldCheck size={14} /> Safe preview</span></div>
      {screenshot ? <img className="masked-preview" src={`data:image/png;base64,${screenshot}`} alt="Locally masked browser screenshot" /> : <div className="preview-empty"><ShieldCheck size={22} />A masked capture appears after the first observation.</div>}
      <div className="privacy-stats"><div><span>Masked values</span><strong>{context?.privacy.masked_count ?? 0}</strong></div><div><span>Raw image uploads</span><strong>0 bytes</strong></div><div><span>PII categories</span><strong>{categories.length}</strong></div></div>
      <div className="category-row">{categories.length ? categories.map((item) => <span className="category-tag" key={item}>{item.replaceAll("_", " ")}</span>) : <span className="muted">No sensitive values detected in the latest capture.</span>}</div>
    </section>
    <section className="context-pane"><div className="section-heading"><div><div className="section-label">OUTBOUND ALLOWLIST</div><h2>Planner payload</h2></div><ShieldAlert size={18} className="muted-icon" /></div>
      <p className="caption">Exact validated SafeAgentContext serialized for the selected planner. No image, DOM tree, or pixel bounds.</p>
      <pre className="json-view">{payloadJson ?? (context ? JSON.stringify(context, null, 2) : "// Waiting for a safe observation")}</pre>
      <div className="context-foot"><span>{events.filter((event) => event.type === "action").length} planner decisions</span><span>raw_pii_included: false</span></div>
    </section>
  </div>;
}