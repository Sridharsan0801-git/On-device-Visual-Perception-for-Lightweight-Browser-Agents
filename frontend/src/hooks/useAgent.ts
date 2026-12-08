import { useState } from "react";
import type { AgentEvent, AgentStatus } from "../types";

const API = import.meta.env.VITE_API_BASE ?? "";

export function useAgent() {
  const [runId, setRunId] = useState<string | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [status, setStatus] = useState<AgentStatus>("IDLE");
  const [connected, setConnected] = useState(false);

  async function start(target_url: string, goal: string, visible: boolean, planner_mode: string, perception_profile: string) {
    const response = await fetch(`${API}/api/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_url, goal, visible, planner_mode, perception_profile }),
    });
    if (!response.ok) throw new Error((await response.text()).slice(0, 240));
    const payload = (await response.json()) as { run_id: string };
    setRunId(payload.run_id);
    setEvents([]);
    setStatus("RUNNING");
    const socketBase = API || window.location.origin;
    const socket = new WebSocket(`${socketBase.replace(/^http/, "ws")}/api/runs/${payload.run_id}/events`);
    socket.onopen = () => setConnected(true);
    socket.onclose = () => setConnected(false);
    socket.onmessage = (message) => {
      const event = JSON.parse(message.data) as AgentEvent;
      setEvents((current) => [...current.slice(-199), event]);
      if (event.status) setStatus(event.status);
    };
    return payload.run_id;
  }

  async function control(command: "stop" | "pause" | "resume") {
    if (!runId) return;
    const response = await fetch(`${API}/api/runs/${runId}/${command}`, { method: "POST" });
    if (!response.ok) throw new Error(`Could not ${command} the run`);
  }

  return { runId, events, status, connected, start, control };
}