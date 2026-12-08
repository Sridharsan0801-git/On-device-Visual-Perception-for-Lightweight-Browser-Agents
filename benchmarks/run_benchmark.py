"""Run repeatable local privacy/OCR measurements using the UI benchmark schema."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.models import BenchmarkResult
from backend.app.perception import PerceptionEngine
from backend.app.privacy import find_pii, redact_text


FIXTURE_DIR = ROOT / "benchmarks" / "fixtures"
RESULT_DIR = ROOT / "benchmarks" / "results"


def create_screen(path: Path) -> np.ndarray:
    image = np.full((450, 900, 3), 250, dtype=np.uint8)
    cv2.putText(image, "Local Registration", (38, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (25, 45, 35), 2)
    labels = ["Full name", "Email address", "Phone number", "Departure city", "Submit registration"]
    values = ["Alex Morgan", "alex.morgan@example.test", "+1 503 555 0142", "Portland", ""]
    for index, (label, value) in enumerate(zip(labels, values, strict=True)):
        y = 105 + index * 62
        cv2.putText(image, label, (42, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (30, 45, 38), 1)
        cv2.rectangle(image, (250, y - 22), (670, y + 10), (180, 190, 182), 1)
        if value:
            cv2.putText(image, value, (260, y), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (35, 45, 38), 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)
    return image


def run(output: Path, ocr_backend: str = "rapidocr", repeats: int = 5) -> BenchmarkResult:
    labels = json.loads((FIXTURE_DIR / "labels.json").read_text(encoding="utf-8"))
    tp = fp = fn = 0
    cases: list[dict[str, object]] = []
    preserved = preservation_total = 0
    for sample in labels["samples"]:
        expected = sample["category"]
        detections = find_pii(sample["text"])
        detected_categories = {item.category for item in detections}
        tp += int(bool(expected and expected in detected_categories))
        fp += sum(category != expected for category in detected_categories) if expected else len(detected_categories)
        fn += int(bool(expected and expected not in detected_categories))
        redacted, _ = redact_text(sample["text"])
        phrase = sample["text"] if sample["name"] in {"safe_departure", "safe_landmark"} else ""
        if phrase:
            preservation_total += 1
            preserved += int(phrase in redacted)
        cases.append({
            "name": sample["name"],
            "expected": expected or "no PII",
            "detected": ", ".join(sorted(detected_categories)) or "none",
            "redacted": redacted,
            "result": "pass" if (bool(expected) == bool(detections)) else "miss",
        })

    image = create_screen(FIXTURE_DIR / "synthetic_screen.png")
    engine = PerceptionEngine(ocr_backend)
    started = time.perf_counter()
    engine.perceive(image)
    cold_ms = (time.perf_counter() - started) * 1000
    warm_times = []
    for _ in range(max(1, repeats)):
        started = time.perf_counter()
        engine.perceive(image)
        warm_times.append((time.perf_counter() - started) * 1000)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    created = datetime.now(timezone.utc).isoformat()
    result = BenchmarkResult(
        benchmark_id=f"local-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        created_at=created,
        environment=f"{platform.system()} {platform.release()} · Python {platform.python_version()} · OCR {engine.backend}",
        metrics={
            "pii_precision": round(precision, 6),
            "pii_recall": round(recall, 6),
            "pii_f1": round(f1, 6),
            "redaction_preservation": round(preserved / preservation_total if preservation_total else 1.0, 6),
            "cold_ocr_ms": round(cold_ms, 3),
            "warm_ocr_ms": round(statistics.mean(warm_times), 3),
        },
        cases=cases,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RESULT_DIR / "latest.json")
    parser.add_argument("--ocr-backend", default="rapidocr", choices=("rapidocr", "tesseract", "opencv"))
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    result = run(args.output, args.ocr_backend, max(1, args.repeats))
    table = "\n".join(f"| {key} | {value} |" for key, value in result.metrics.items())
    markdown = f"# Local Benchmark\n\nMeasured: {result.created_at}\n\n| Metric | Value |\n|---|---:|\n{table}\n"
    (RESULT_DIR / "latest.md").write_text(markdown, encoding="utf-8")
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()