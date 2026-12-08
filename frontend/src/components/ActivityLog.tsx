import { Download } from "lucide-react";
import type { AgentEvent } from "../types";

export default function ActivityLog({ events }: { events: AgentEvent[] }) {
  function download() {
    const blob = new Blob([events.map((event) => JSON.stringify(event)).join("\n")], { type: "application/x-ndjson" });
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = href; anchor.download = "local-agent-audit.ndjson"; anchor.click();
    URL.revokeObjectURL(href);
  }
  return <section className="audit-pane">
    <div className="section-heading"><div><div className="section-label">STRUCTURED TRACE</div><h2>Activity & audit log</h2></div><button className="button-secondary" onClick={download} disabled={!events.length}><Download size={15} /> Export JSONL</button></div>
    <div className="table-wrap"><table><thead><tr><th>TIME</th><th>EVENT</th><th>STEP</th><th>PERCEPTION</th><th>PRIVACY</th><th>PLANNER</th><th>VERIFICATION / IDS</th></tr></thead><tbody>
      {events.length === 0 ? <tr><td colSpan={7} className="table-empty">Audit events will appear here as the run progresses.</td></tr> : events.slice().reverse().map((event, index) => <tr key={`${event.timestamp}-${index}`}>
        <td>{new Date(event.timestamp * 1000).toLocaleTimeString()}</td><td><span className="event-type">{event.type}</span></td><td>{event.step ?? "—"}</td>
        <td>{event.metrics?.perception_ms ? `${event.metrics.perception_ms.toFixed(1)} ms` : "—"}</td><td>{event.metrics?.privacy_ms ? `${event.metrics.privacy_ms.toFixed(1)} ms` : "—"}</td><td>{event.metrics?.planner_ms ? `${event.metrics.planner_ms.toFixed(1)} ms` : "—"}</td>
        <td>{event.type === "verification" ? `${String(event.details.message ?? "")} · ${event.before_observation_id} → ${event.after_observation_id}` : String(event.details.message ?? event.observation_id ?? "—")}</td>
      </tr>)}
    </tbody></table></div>
  </section>;
}