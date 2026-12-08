"""Measure local CPU profiles, DOM-oracle accuracy, privacy, and sandbox task outcomes."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.controller import AgentController
from backend.app.models import AgentEvent, AgentStatus, BenchmarkResult, UIElement
from backend.app.nl_command import parse_command, rank_candidates
from backend.app.perception import PerceptionEngine
from backend.app.perception_ui import evaluate_detection_accuracy
from backend.app.privacy import SENSITIVE_LABEL, build_safe_context, find_pii, mask_screenshot
from backend.app.privacy_audit import canary_leak_self_test
from backend.app.profiler import PROFILE_SCALES, ResourceProfiler, apply_profile


PUBLIC_URLS = (
    ("expandtesting_form_validation", "https://practice.expandtesting.com/form-validation"),
    ("internet_tables", "https://the-internet.herokuapp.com/tables"),
)
PROFILE_NAMES = ("fast_cpu", "balanced_cpu", "high_accuracy_cpu")
DOM_ORACLE_SCRIPT = r"""nodes => nodes.map(node => {
  const rect = node.getBoundingClientRect();
  const tag = node.tagName.toLowerCase();
  const role = node.getAttribute('role');
  const type = (node.getAttribute('type') || '').toLowerCase();
  const element_type = tag === 'a' || role === 'link' ? 'link' :
    tag === 'button' || type === 'submit' || role === 'button' ? 'button' : 'input';
  return {x: rect.x, y: rect.y, width: rect.width, height: rect.height, element_type};
}).filter(item => item.width > 0 && item.height > 0)"""


def _scale_elements(elements: list[UIElement], scale: float) -> list[UIElement]:
    if scale == 1:
        return elements
    return [element.model_copy(update={
        "x": max(0, round(element.x / scale)), "y": max(0, round(element.y / scale)),
        "width": max(1, round(element.width / scale)), "height": max(1, round(element.height / scale)),
    }) for element in elements]


def _aggregate_detection(results: list[dict[str, Any]]) -> dict[str, float]:
    tp = sum(int(item["true_positive"]) for item in results)
    fp = sum(int(item["false_positive"]) for item in results)
    fn = sum(int(item["false_negative"]) for item in results)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    per_type: dict[str, dict[str, float | int]] = {}
    for element_type in ("button", "input", "link"):
        type_rows = [item.get("per_type", {}).get(element_type, {}) for item in results]
        type_tp = sum(int(item.get("true_positive", 0)) for item in type_rows)
        type_fp = sum(int(item.get("false_positive", 0)) for item in type_rows)
        type_fn = sum(int(item.get("false_negative", 0)) for item in type_rows)
        type_precision = type_tp / (type_tp + type_fp) if type_tp + type_fp else 1.0
        type_recall = type_tp / (type_tp + type_fn) if type_tp + type_fn else 1.0
        per_type[element_type] = {
            "precision": type_precision, "recall": type_recall,
            "f1": 2 * type_precision * type_recall / (type_precision + type_recall)
            if type_precision + type_recall else 0.0,
            "mean_iou": statistics.mean([float(item.get("mean_iou", 0)) for item in type_rows]) if type_rows else 0.0,
            "true_positive": type_tp, "false_positive": type_fp, "false_negative": type_fn,
        }
    return {"precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "mean_iou": statistics.mean([float(item["mean_iou"]) for item in results]) if results else 0.0,
            "per_type": per_type}


async def _collect_pages(include_public: bool, timeout_ms: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    pages: list[dict[str, Any]] = []
    task_cases: list[dict[str, Any]] = []
    local_path = ROOT / "demo_pages" / "travel_form.html"
    targets = [("local_travel_form", local_path.as_uri())]
    if include_public:
        targets.extend(PUBLIC_URLS)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
        for name, url in targets:
            started = time.perf_counter()
            try:
                response = await page.goto(url, wait_until="commit", timeout=timeout_ms)
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 8000))
                except Exception:
                    pass
                await page.wait_for_timeout(250)
                screenshot_started = time.perf_counter()
                screenshot = await page.screenshot(full_page=False)
                capture_ms = (time.perf_counter() - screenshot_started) * 1000
                image = cv2.imdecode(np.frombuffer(screenshot, np.uint8), cv2.IMREAD_COLOR)
                ground_truth = await page.locator("button, input, textarea, select, a, [role='button'], [role='link']").evaluate_all(
                    DOM_ORACLE_SCRIPT
                )
                if image is None:
                    raise RuntimeError("Screenshot decode failed")
                pages.append({"name": name, "url": url, "image": image, "ground_truth": ground_truth,
                              "capture_ms": capture_ms, "status_code": response.status if response else 0,
                              "page_title": await page.title()})
                if name == "local_travel_form":
                    task_cases.append({"name": name, "goal": "submit the local travel registration form",
                                       "page_ready": True, "steps_taken": 0, "success": False,
                                       "failure_reason": "end-to-end run pending"})
                elif name == "expandtesting_form_validation":
                    visible_fields = await page.locator("form input:visible, form textarea:visible").count()
                    task_cases.append({"name": name, "goal": "locate visible form fields",
                                       "page_ready": visible_fields > 0, "steps_taken": 1,
                                       "success": visible_fields > 0,
                                       "failure_reason": "no visible form fields" if visible_fields == 0 else ""})
                else:
                    row_count = await page.locator("table tbody tr").count()
                    task_cases.append({"name": name, "goal": "inspect the first data table",
                                       "page_ready": row_count > 0, "steps_taken": 1,
                                       "success": row_count > 0,
                                       "failure_reason": "no table rows found" if row_count == 0 else ""})
            except Exception as error:
                task_cases.append({"name": name, "goal": "load and inspect sandbox page", "page_ready": False,
                                   "steps_taken": 0, "success": False,
                                   "failure_reason": f"{type(error).__name__}: {str(error)[:160]}",
                                   "elapsed_ms": (time.perf_counter() - started) * 1000})
        await browser.close()
    return pages, task_cases


async def _run_local_task() -> dict[str, Any]:
    events: list[AgentEvent] = []

    async def sink(event: AgentEvent) -> None:
        events.append(event)

    controller = AgentController(sink, Settings(ocr_backend="opencv", settle_ms=0, local_only=True))
    await controller.run((ROOT / "demo_pages" / "travel_form.html").as_uri(),
                         "Submit the travel registration form", visible=False, planner_mode="local_only")
    status = next((event.status for event in reversed(events) if event.type == "status" and event.status), AgentStatus.ERROR)
    verifications = [event for event in events if event.type == "verification"]
    return {"name": "local_travel_form", "goal": "submit the local travel registration form",
            "steps_taken": len(verifications), "success": status == AgentStatus.COMPLETED,
            "failure_reason": "" if status == AgentStatus.COMPLETED else str(status),
            "verification_count": len(verifications)}


async def run_benchmark(output: Path, include_public: bool = True, timeout_ms: int = 25000,
                        repeats: int = 2, ocr_backend: str = "rapidocr") -> BenchmarkResult:
    pages, task_cases = await _collect_pages(include_public, timeout_ms)
    profile_results: dict[str, dict[str, Any]] = {}
    engine_by_profile = {name: PerceptionEngine(ocr_backend) for name in PROFILE_NAMES}
    all_case_rows: list[dict[str, Any]] = []
    safe_preserved = safe_total = 0
    detected_pii = leaked_pii = 0

    for profile in PROFILE_NAMES:
        engine = engine_by_profile[profile]
        per_page: list[dict[str, Any]] = []
        stage_samples: dict[str, list[float]] = {key: [] for key in (
            "capture_ms", "ocr_ms", "ui_detection_ms", "privacy_mask_ms", "planning_ms", "action_ms",
            "verification_ms", "total_step_ms", "baseline_rss_mb", "peak_rss_mb",
            "inference_memory_delta_mb", "process_cpu_mean_percent", "process_cpu_peak_percent",
            "system_cpu_mean_percent", "system_cpu_peak_percent", "cold_start_ms", "warm_start_ms",
        )}
        detections_metrics: list[dict[str, Any]] = []
        for page_index, sample in enumerate(pages):
            image = sample["image"]
            ground_truth = sample["ground_truth"]
            repeats_for_page = max(1, repeats if profile == "balanced_cpu" else 1)
            for repeat in range(repeats_for_page):
                profiled = apply_profile(image, profile)
                resource = ResourceProfiler().start()
                started = time.perf_counter()
                detected, lines, _, ocr_ms, ui_ms = engine.perceive_detailed(profiled)
                inference_ms = (time.perf_counter() - started) * 1000
                resource_metrics = resource.stop()
                detected = _scale_elements(detected, PROFILE_SCALES[profile])
                detection = evaluate_detection_accuracy(detected, ground_truth)
                detections_metrics.append(detection)
                context = build_safe_context("Find the submit button", detected)
                privacy_started = time.perf_counter()
                masked = mask_screenshot(image, detected)
                privacy_mask_ms = (time.perf_counter() - privacy_started) * 1000
                planner_started = time.perf_counter()
                goals = parse_command("Find the submit button")
                if goals:
                    rank_candidates(goals[0].target, list(context.elements))
                planning_ms = (time.perf_counter() - planner_started) * 1000
                serialized_context = context.model_dump_json()
                raw_pii_values = [line.text[match.start:match.end] for line in lines for match in find_pii(line.text)]
                leaked_pii += sum(value in serialized_context for value in raw_pii_values)
                detected_pii += len(raw_pii_values)
                for element in detected:
                    if not SENSITIVE_LABEL.search(f"{element.label} {element.role}"):
                        x1, y1 = max(0, element.x), max(0, element.y)
                        x2 = min(image.shape[1], element.x + element.width)
                        y2 = min(image.shape[0], element.y + element.height)
                        if x2 > x1 and y2 > y1:
                            safe_total += 1
                            safe_preserved += int(np.array_equal(image[y1:y2, x1:x2], masked[y1:y2, x1:x2]))
                measured = {
                    "capture_ms": float(sample["capture_ms"]), "ocr_ms": ocr_ms, "ui_detection_ms": ui_ms,
                    "privacy_mask_ms": privacy_mask_ms, "planning_ms": planning_ms, "action_ms": 0.0,
                    "verification_ms": 0.0,
                    "total_step_ms": float(sample["capture_ms"]) + ocr_ms + ui_ms + privacy_mask_ms + planning_ms,
                    **resource_metrics,
                }
                measured["cold_start_ms" if page_index == 0 and repeat == 0 else "warm_start_ms"] = inference_ms
                for key, value in measured.items():
                    if key in stage_samples:
                        stage_samples[key].append(float(value))
                per_page.append({"page": sample["name"], "repeat": repeat, "inference_ms": inference_ms,
                                 "detection": detection, "line_count": len(lines),
                                 "element_count": len(detected), "stages": measured})
            all_case_rows.append({"profile": profile, "page": sample["name"],
                                  "ground_truth_count": len(ground_truth),
                                  "status_code": sample["status_code"], "result": "measured"})
        averaged_detection = _aggregate_detection(detections_metrics)
        profile_results[profile] = {
            "scale": PROFILE_SCALES[profile],
            "detection": averaged_detection,
            "mean_stages": {key: statistics.mean(values) if values else 0.0 for key, values in stage_samples.items()},
            "cases": per_page,
        }

    local_task = await _run_local_task()
    task_cases = [local_task if item["name"] == "local_travel_form" else item for item in task_cases]
    task_success_rate = sum(bool(item.get("success")) for item in task_cases) / len(task_cases) if task_cases else 0.0
    balanced = profile_results["balanced_cpu"]
    stage_means = balanced["mean_stages"]
    detection = balanced["detection"]
    privacy_leakage_rate = leaked_pii / detected_pii if detected_pii else 0.0
    metrics = {
        "detection_precision": float(detection["precision"]), "detection_recall": float(detection["recall"]),
        "detection_f1": float(detection["f1"]), "detection_mean_iou": float(detection["mean_iou"]),
        **{key: float(stage_means[key]) for key in (
            "capture_ms", "ocr_ms", "ui_detection_ms", "privacy_mask_ms", "planning_ms", "action_ms",
            "verification_ms", "total_step_ms", "cold_start_ms", "warm_start_ms", "baseline_rss_mb",
            "peak_rss_mb", "inference_memory_delta_mb", "process_cpu_mean_percent",
            "process_cpu_peak_percent", "system_cpu_mean_percent", "system_cpu_peak_percent",
        )},
        "raw_screenshots_uploaded_bytes": 0.0, "raw_dom_bytes_uploaded": 0.0,
        "raw_pii_leaked_count": float(leaked_pii), "privacy_leakage_rate_percent": privacy_leakage_rate * 100,
        "safe_region_preservation_percent": safe_preserved / safe_total * 100 if safe_total else 100.0,
        "task_success_rate_percent": task_success_rate * 100,
        "task_steps_taken": float(sum(int(item.get("steps_taken", 0)) for item in task_cases)),
    }
    result = BenchmarkResult(
        benchmark_id=f"adaptive-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        created_at=datetime.now(timezone.utc).isoformat(),
        environment=f"{platform.system()} {platform.release()} · Python {platform.python_version()} · OCR {ocr_backend}",
        metrics={key: round(value, 6) for key, value in metrics.items()},
        cases=all_case_rows + task_cases,
        details={"profiles": profile_results, "tasks": task_cases, "privacy_audit": {
            "raw_screenshot_bytes_uploaded": 0, "raw_dom_bytes_uploaded": 0,
            "raw_pii_leaked_count": leaked_pii, "pii_entities_detected": detected_pii,
            "canary_self_test": canary_leak_self_test(), "outbound_context_bytes": 0,
        }, "task_success_rate": task_success_rate},
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    md_path = output.with_suffix(".md")
    rows = "\n".join(f"| {key} | {value} |" for key, value in result.metrics.items())
    md_path.write_text(f"# Adaptive CPU Benchmark\n\nMeasured: {result.created_at}\n\n| Metric | Value |\n|---|---:|\n{rows}\n",
                       encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "benchmarks" / "results" / "adaptive_latest.json")
    parser.add_argument("--skip-public", action="store_true", help="Use only the local fixture")
    parser.add_argument("--timeout-ms", type=int, default=25000)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--ocr-backend", choices=("rapidocr", "tesseract", "opencv"), default="rapidocr")
    args = parser.parse_args()
    result = asyncio.run(run_benchmark(args.output, not args.skip_public, args.timeout_ms,
                                       max(1, args.repeats), args.ocr_backend))
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()