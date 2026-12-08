import type { AgentEvent, UIElement } from "../types";

interface Props { events: AgentEvent[]; screenshot?: string; elements: UIElement[]; }

export default function PerceptionCanvas({ events, screenshot, elements }: Props) {
  const observation = [...events].reverse().find((event) => event.type === "observation");
  const contours = (observation?.details.contours as Array<{ x: number; y: number; width: number; height: number }> | undefined) ?? [];
  const width = Number(observation?.details.screen_width) || Math.max(1, ...elements.map((item) => item.x + item.width));
  const height = Number(observation?.details.screen_height) || Math.max(1, ...elements.map((item) => item.y + item.height));
  const colorClass = (elementType: string | undefined) => `visual-box type-${(elementType ?? "unknown").replaceAll("_", "-")}`;
  return <div className="inspector-grid">
    <section className="canvas-pane"><div className="section-heading"><div><div className="section-label">LOCAL GEOMETRY</div><h2>Perception overlay</h2></div><span className="observation-id">{observation?.observation_id ?? "NO OBSERVATION"}</span></div>
      {screenshot ? <div className="screen-stage"><img src={`data:image/png;base64,${screenshot}`} alt="Masked screen with visual element overlay" />
        <div className="overlay-layer" style={{ aspectRatio: `${width} / ${height}` }}>
          {contours.map((box, index) => <div key={`contour-${index}`} className="contour-box" style={{ left: `${box.x / width * 100}%`, top: `${box.y / height * 100}%`, width: `${box.width / width * 100}%`, height: `${box.height / height * 100}%` }} />)}
          {elements.map((item) => <div key={item.visual_id} className={colorClass(item.element_type)} title={`${item.visual_id}: ${item.element_type ?? item.role} · ${Math.round(item.confidence * 100)}% · ${item.text}`} style={{ left: `${item.x / width * 100}%`, top: `${item.y / height * 100}%`, width: `${item.width / width * 100}%`, height: `${item.height / height * 100}%` }}><span>{item.visual_id} · {Math.round(item.confidence * 100)}%</span></div>)}
        </div>
      </div> : <div className="preview-empty">A local screenshot is required before geometry can be inspected.</div>}
      <div className="legend-row"><span><i className="legend-swatch ocr" />OCR region</span><span><i className="legend-swatch contour" />OpenCV contour</span><span>Grounding: <b>visual_perception</b></span></div>
    </section>
    <section className="element-list"><div className="section-heading"><div><div className="section-label">CURRENT OBSERVATION</div><h2>{elements.length} visual elements</h2></div></div>
      {elements.length === 0 ? <p className="muted">No OCR text regions detected.</p> : elements.map((item) => <article className="element-row" key={item.visual_id}>
        <span className="element-index">{item.visual_id.replace("visual_", "")}</span><div className="element-info"><strong>{item.label || item.role}</strong><span>{item.text || "No recognized text"}</span></div><div className="element-confidence">{Math.round(item.confidence * 100)}%<small>{item.element_type ?? item.role}</small></div>
      </article>)}
    </section>
  </div>;
}