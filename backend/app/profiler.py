"""CPU-only perception profiles and process resource sampling."""

from __future__ import annotations

import threading
import time
import tracemalloc
from dataclasses import dataclass

import cv2
import numpy as np
import psutil


PROFILE_SCALES = {"fast_cpu": 0.6, "balanced_cpu": 1.0, "high_accuracy_cpu": 1.25}


def apply_profile(image: np.ndarray, profile: str) -> np.ndarray:
    if profile not in PROFILE_SCALES:
        raise ValueError(f"Unknown perception profile: {profile}")
    scale = PROFILE_SCALES[profile]
    if scale == 1.0:
        return image
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=interpolation)


class ResourceProfiler:
    """Sample process/system CPU and RSS while tracking Python allocation peak."""

    def __init__(self, interval_seconds: float = 0.1) -> None:
        self.process = psutil.Process()
        self.interval_seconds = max(0.02, interval_seconds)
        self.samples: list[tuple[float, float, float]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._owns_tracemalloc = False
        self.baseline_rss_mb = 0.0
        self.peak_rss_mb = 0.0
        self.tracemalloc_peak_mb = 0.0

    def _sample(self) -> None:
        try:
            rss = self.process.memory_info().rss / (1024 * 1024)
            process_cpu = self.process.cpu_percent(interval=None)
            system_cpu = psutil.cpu_percent(interval=None)
            self.samples.append((process_cpu, system_cpu, rss))
            self.peak_rss_mb = max(self.peak_rss_mb, rss)
        except (psutil.Error, OSError):
            return

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            self._sample()

    def start(self) -> "ResourceProfiler":
        self.baseline_rss_mb = self.process.memory_info().rss / (1024 * 1024)
        self.peak_rss_mb = self.baseline_rss_mb
        self.process.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None)
        self._owns_tracemalloc = not tracemalloc.is_tracing()
        if self._owns_tracemalloc:
            tracemalloc.start()
        tracemalloc.reset_peak()
        self._sample()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> dict[str, float]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(0.2, self.interval_seconds * 3))
        self._sample()
        if tracemalloc.is_tracing():
            _, peak = tracemalloc.get_traced_memory()
            self.tracemalloc_peak_mb = peak / (1024 * 1024)
            if self._owns_tracemalloc:
                tracemalloc.stop()
        process_cpu = [item[0] for item in self.samples]
        system_cpu = [item[1] for item in self.samples]
        return {
            "baseline_rss_mb": self.baseline_rss_mb,
            "peak_rss_mb": max(self.peak_rss_mb, *(item[2] for item in self.samples)),
            "inference_memory_delta_mb": max(0.0, self.peak_rss_mb - self.baseline_rss_mb),
            "tracemalloc_peak_mb": self.tracemalloc_peak_mb,
            "process_cpu_mean_percent": sum(process_cpu) / len(process_cpu) if process_cpu else 0.0,
            "process_cpu_peak_percent": max(process_cpu, default=0.0),
            "system_cpu_mean_percent": sum(system_cpu) / len(system_cpu) if system_cpu else 0.0,
            "system_cpu_peak_percent": max(system_cpu, default=0.0),
        }


def choose_adaptive_profile(
    image: np.ndarray,
    engine: object,
    *,
    accuracy_budget: float = 0.85,
    latency_budget_ms: float = 800.0,
) -> tuple[str, list[dict[str, float | str]]]:
    """Benchmark all profiles locally and choose the fastest meeting configured budgets."""
    measurements: list[dict[str, float | str]] = []
    reference_count = 0
    for profile in ("fast_cpu", "balanced_cpu", "high_accuracy_cpu"):
        profiled_image = apply_profile(image, profile)
        resource = ResourceProfiler().start()
        started = time.perf_counter()
        result = engine.perceive_detailed(profiled_image)  # type: ignore[attr-defined]
        elapsed_ms = (time.perf_counter() - started) * 1000
        resource_metrics = resource.stop()
        count = len(result[0])
        reference_count = max(reference_count, count)
        measurements.append({"profile": profile, "latency_ms": elapsed_ms, "candidate_count": float(count),
                             **resource_metrics})
    for item in measurements:
        count = float(item["candidate_count"])
        item["accuracy_proxy"] = count / reference_count if reference_count else 1.0
    eligible = [item for item in measurements if float(item["accuracy_proxy"]) >= accuracy_budget
                and float(item["latency_ms"]) <= latency_budget_ms]
    selected = min(eligible or measurements, key=lambda item: float(item["latency_ms"]))
    return str(selected["profile"]), measurements