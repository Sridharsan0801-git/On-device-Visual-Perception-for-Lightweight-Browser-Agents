import { Activity, Eye, Fingerprint, Gauge, LockKeyhole, Radar, Shield } from "lucide-react";
import { useMemo, useState } from "react";
import ActivityLog from "./components/ActivityLog";
import AgentRunner from "./components/AgentRunner";
import BenchmarkView from "./components/BenchmarkView";
import PerceptionCanvas from "./components/PerceptionCanvas";
import PrivacyPanel from "./components/PrivacyPanel";
import { useAgent } from "./hooks/useAgent";

const tabs = [
  { id: "live", title: "Live agent", icon: Radar },
  { id: "privacy", title: "Privacy guard", icon: Shield },
  { id: "perception", title: "Perception", icon: Eye },
  { id: "activity", title: "Activity & audit", icon: Activity },
  { id: "benchmarks", title: "Benchmarks", icon: Gauge },
] as const;

type TabId = (typeof tabs)[number]["id"];

export default function App() {
  const [active, setActive] = useState<TabId>("live");
  const agent = useAgent();
  const latest = useMemo(() => [...agent.events].reverse(), [agent.events]);
  const context = latest.find((event) => event.safe_context)?.safe_context;
  const payloadJson = latest.find((event) => event.planner_payload_json)?.planner_payload_json;
  const screenshot = latest.find((event) => event.masked_screenshot)?.masked_screenshot;
  const elements = latest.find((event) => event.elements)?.elements ?? [];
  const runCount = new Set(agent.events.map((event) => event.run_id)).size;

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><Fingerprint size={22} /></div><div><strong>FIELDWORK</strong><span>LOCAL AGENT LAB</span></div></div>
      <div className="workspace-label">WORKSPACE</div>
      <div className="workspace-name"><span className="workspace-dot" />Privacy runtime <span className="chevron">⌄</span></div>
      <nav aria-label="Dashboard views">{tabs.map(({ id, title, icon: Icon }) => <button key={id} className={`nav-item ${active === id ? "selected" : ""}`} onClick={() => setActive(id)}><Icon size={17} strokeWidth={1.8} /><span>{title}</span>{id === "live" && agent.status === "RUNNING" && <i className="nav-live" />}</button>)}</nav>
      <div className="sidebar-bottom"><div className="device-card"><div className="device-icon"><LockKeyhole size={17} /></div><div><strong>Local boundary</strong><span>Browser + perception</span></div><i className="online-dot" /></div><div className="version-label">SIH26171 <span>·</span> v1.0.0</div></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div className="breadcrumb">On-device perception <span>/</span> <b>{tabs.find((tab) => tab.id === active)?.title}</b></div><div className="topbar-right"><span className="local-indicator"><i /> DEVICE ONLY</span><span className="topbar-divider" /><span className="run-count">{runCount ? `RUN ${agent.runId ?? ""}` : "READY"}</span></div></header>
      <div className="page-content">
        <div className="page-title-row"><div><p className="eyebrow">PRIVACY-PRESERVING VISUAL PERCEPTION</p><h1>{tabs.find((tab) => tab.id === active)?.title}</h1></div><div className="clock-label">{new Date().toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}<span className="clock-divider" /> <span className="privacy-stamp"><LockKeyhole size={13} /> ON DEVICE</span></div></div>
        {active === "live" && <AgentRunner status={agent.status} runId={agent.runId} connected={agent.connected} events={agent.events} onStart={(...args) => agent.start(...args).then(() => undefined)} onControl={agent.control} />}
        {active === "privacy" && <PrivacyPanel events={agent.events} context={context} screenshot={screenshot} payloadJson={payloadJson} />}
        {active === "perception" && <PerceptionCanvas events={agent.events} screenshot={screenshot} elements={elements} />}
        {active === "activity" && <ActivityLog events={agent.events} />}
        {active === "benchmarks" && <BenchmarkView />}
        <footer className="page-footer"><span><i className="footer-pulse" />PERCEPTION ENGINE ACTIVE</span><span>RAW SCREENSHOT TRANSFER <b>DISABLED</b></span></footer>
      </div>
    </main>
  </div>;
}