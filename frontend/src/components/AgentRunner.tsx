import { useState } from "react";
import { CirclePause, CirclePlay, RotateCcw, Square, Wifi } from "lucide-react";
import type { AgentEvent } from "../types";

const presets = [
  { label: "Travel registration", goal: "Submit the travel registration form", url: "http://127.0.0.1:8000/demos/travel_form.html" },
  { label: "Authentication barrier", goal: "Continue with the requested task", url: "http://127.0.0.1:8000/demos/auth_mock.html" },
  { label: "Search query", goal: "Search for coastal rail routes", url: "http://127.0.0.1:8000/demos/search_mock.html" },
];

interface Props {
  status: string;
  runId: string | null;
  connected: boolean;
  events: AgentEvent[];
  onStart: (url: string, goal: string, visible: boolean, planner: string, profile: string) => Promise<void>;
  onControl: (command: "stop" | "pause" | "resume") => Promise<void>;
}

export default function AgentRunner({ status, runId, connected, events, onStart, onControl }: Props) {
  const [goal, setGoal] = useState(presets[0].goal);
  const [url, setUrl] = useState(presets[0].url);
  const [visible, setVisible] = useState(true);
  const [planner, setPlanner] = useState("local_only");
  const [profile, setProfile] = useState("balanced_cpu");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function start() {
    setBusy(true);
    setError("");
    try { await onStart(url, goal, visible, planner, profile); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to start run"); }
    finally { setBusy(false); }
  }

  return (
    <div className="live-grid">
      <section className="control-pane">
        <div className="section-label">RUN CONFIGURATION</div>
        <label className="field-label" htmlFor="scenario">Scenario</label>
        <select id="scenario" onChange={(event) => {
          const chosen = presets.find((item) => item.label === event.target.value);
          if (chosen) { setGoal(chosen.goal); setUrl(chosen.url); }
        }}>
          {presets.map((preset) => <option key={preset.label}>{preset.label}</option>)}
        </select>
        <label className="field-label" htmlFor="target">Local target</label>
        <input id="target" value={url} onChange={(event) => setUrl(event.target.value)} />
        <label className="field-label" htmlFor="goal">Agent goal</label>
        <textarea id="goal" rows={3} value={goal} onChange={(event) => setGoal(event.target.value)} />
        <div className="setting-row">
          <label htmlFor="visibility">Browser</label>
          <select id="visibility" value={visible ? "visible" : "headless"} onChange={(event) => setVisible(event.target.value === "visible")}>
            <option value="visible">Visible</option><option value="headless">Headless</option>
          </select>
        </div>
        <div className="setting-row">
          <label htmlFor="planner">Planning mode</label>
          <select id="planner" value={planner} onChange={(event) => setPlanner(event.target.value)}>
            <option value="local_only">Local-only · offline</option><option value="sanitized_llm">Sanitized LLM · optional</option>
          </select>
        </div>
        <div className="setting-row">
          <label htmlFor="profile">CPU profile</label>
          <select id="profile" value={profile} onChange={(event) => setProfile(event.target.value)}>
            <option value="fast_cpu">Fast CPU</option><option value="balanced_cpu">Balanced CPU</option>
            <option value="high_accuracy_cpu">High accuracy CPU</option><option value="auto_adaptive">Auto adaptive</option>
          </select>
        </div>
        {error && <p className="inline-error">{error}</p>}
        <div className="button-row">
          <button className="button-primary" onClick={start} disabled={busy || status === "RUNNING"}>
            <CirclePlay size={16} /> Run agent
          </button>
          {status === "PAUSED" ? <button className="button-icon" title="Resume" onClick={() => void onControl("resume")}><RotateCcw size={17} /></button> :
            <button className="button-icon" title="Pause" disabled={!runId || status !== "RUNNING"} onClick={() => void onControl("pause")}><CirclePause size={17} /></button>}
          <button className="button-icon stop-button" title="Stop" disabled={!runId || !["RUNNING", "PAUSED"].includes(status)} onClick={() => void onControl("stop")}><Square size={15} /></button>
        </div>
        <div className="run-meta"><span><i className={`connection-dot ${connected ? "online" : ""}`} />{connected ? "Live stream" : "Not connected"}</span><span>{runId ? `RUN ${runId}` : "NO ACTIVE RUN"}</span></div>
      </section>
      <section className="timeline-pane">
        <div className="section-heading"><div><div className="section-label">LIVE EXECUTION</div><h2>Action timeline</h2></div><div className="status-chip"><span className={`status-mark ${status.toLowerCase()}`} />{status.replaceAll("_", " ")}</div></div>
        {status === "PAUSED_AUTH" && <div className="auth-banner"><strong>Authentication required</strong><span>User authentication required — waiting for user. No credentials were entered.</span></div>}
        {(() => {
          const verification = events.slice().reverse().find((event) => event.type === "verification");
          if (!verification) return null;
          const before = String(verification.details.before_masked_screenshot ?? "");
          const after = String(verification.details.after_masked_screenshot ?? "");
          return <div className="verification-card">
            <div className="section-heading"><div><div className="section-label">MULTI-SIGNAL CHECK</div><h2>Action verification</h2></div>
              <span className={`verdict-badge ${String(verification.details.verdict ?? "").toLowerCase()}`}>{String(verification.details.verdict ?? "UNKNOWN").replaceAll("_", " ")}</span>
            </div>
            <div className="verification-images">
              {[{ label: "Before", image: before }, { label: "After", image: after }].map((item) => <div key={item.label}>
                <span>{item.label}</span>{item.image ? <img src={`data:image/png;base64,${item.image}`} alt={`${item.label} masked observation`} /> : <i>No image</i>}
              </div>)}
            </div>
            <div className="verification-stats"><span>SSIM <b>{Number(verification.details.ssim ?? 1).toFixed(3)}</b></span>
              <span>Pixel diff <b>{(Number(verification.details.pixel_diff_ratio ?? 0) * 100).toFixed(1)}%</b></span>
              <span>Confidence <b>{(Number(verification.details.confidence ?? 0) * 100).toFixed(0)}%</b></span>
            </div>
            <p>{String(verification.details.message ?? "")}</p>
          </div>;
        })()}
        {events.length === 0 ? <div className="empty-state"><Wifi size={24} /><span>Start a run to stream local observations and decisions.</span></div> :
          <ol className="timeline">{events.filter((event) => ["status", "action", "verification", "planner_error"].includes(event.type)).slice().reverse().map((event, index) => <li key={`${event.timestamp}-${index}`} className="timeline-item">
            <span className={`timeline-marker ${event.type}`} />
            <div className="timeline-copy"><div className="timeline-title">{event.type === "action" ? `${event.action?.kind ?? "Action"}${event.action?.visual_id ? ` · ${event.action.visual_id}` : ""}` : event.type === "verification" ? "Visual verification" : event.type === "planner_error" ? "Planner unavailable" : event.status?.replaceAll("_", " ") ?? "Status"}</div>
              <div className="timeline-detail">{event.type === "verification" ? String(event.details.message ?? "") : event.action?.reason ?? String(event.details.message ?? "")}</div>
            </div><time>{new Date(event.timestamp * 1000).toLocaleTimeString()}</time>
          </li>)}</ol>}
      </section>
    </div>
  );
}