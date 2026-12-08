"""Shared, privacy-aware data contracts for the local browser agent."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UIElement(BaseModel):
    """Local-only element data. Pixel bounds must never leave the device."""

    model_config = ConfigDict(extra="forbid")

    visual_id: str
    text: str = ""
    role: str = "unknown"
    element_type: str = "unknown"
    label: str = ""
    filled: bool = False
    confidence: float = Field(ge=0, le=1)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class SafeVisualElement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    visual_id: str = Field(pattern=r"^visual_[1-9][0-9]*$")
    safe_text: str = ""
    role: str = "unknown"
    element_type: str = "unknown"
    label: str = ""
    filled: bool = False
    confidence: float = Field(ge=0, le=1)


class PrivacySummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_pii_included: Literal[False] = False
    masked_count: int = Field(ge=0)
    masked_categories: tuple[str, ...] = ()
    raw_image_bytes_uploaded: Literal[0] = 0


class SafeAgentContext(BaseModel):
    """Frozen outbound contract; intentionally excludes pixels and geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    goal: str
    privacy: PrivacySummary
    elements: tuple[SafeVisualElement, ...]
    redaction_legend: tuple[str, ...] = ()


class ScreenState(BaseModel):
    observation_id: str
    url: str = ""
    width: int
    height: int
    elements: list[UIElement] = Field(default_factory=list)
    safe_context: SafeAgentContext | None = None
    masked_screenshot: str | None = None
    auth_required: bool = False
    landmarks: tuple[str, ...] = ()
    screen_signature: str = ""
    captured_at: float


class ActionKind(str, Enum):
    CLICK = "CLICK"
    TYPE = "TYPE"
    PRESS_KEY = "PRESS_KEY"
    WAIT = "WAIT"
    PAUSE_AUTH = "PAUSE_AUTH"
    STOP = "STOP"


class PlannerAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ActionKind
    visual_id: str | None = Field(default=None, pattern=r"^visual_[1-9][0-9]*$")
    value: str | None = None
    reason: str = ""


class AgentStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    PAUSED_AUTH = "PAUSED_AUTH"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


class RunMetrics(BaseModel):
    perception_ms: float = 0
    privacy_ms: float = 0
    planner_ms: float = 0
    verification_ms: float = 0
    capture_ms: float = 0
    ocr_ms: float = 0
    ui_detection_ms: float = 0
    privacy_mask_ms: float = 0
    planning_ms: float = 0
    action_ms: float = 0
    total_step_ms: float = 0
    baseline_rss_mb: float = 0
    peak_rss_mb: float = 0
    inference_memory_delta_mb: float = 0
    tracemalloc_peak_mb: float = 0
    process_cpu_mean_percent: float = 0
    process_cpu_peak_percent: float = 0
    system_cpu_mean_percent: float = 0
    system_cpu_peak_percent: float = 0
    raw_image_bytes_uploaded: Literal[0] = 0
    raw_dom_bytes_uploaded: Literal[0] = 0
    outbound_context_bytes: int = 0


class AgentEvent(BaseModel):
    type: str
    run_id: str
    timestamp: float
    status: AgentStatus | None = None
    step: int | None = None
    observation_id: str | None = None
    before_observation_id: str | None = None
    after_observation_id: str | None = None
    action: PlannerAction | None = None
    metrics: RunMetrics | None = None
    details: dict[str, object] = Field(default_factory=dict)
    safe_context: SafeAgentContext | None = None
    planner_payload_json: str | None = None
    masked_screenshot: str | None = None
    elements: list[UIElement] | None = None


class BenchmarkResult(BaseModel):
    schema_version: Literal[1] = 1
    benchmark_id: str
    created_at: str
    environment: str
    metrics: dict[str, float]
    cases: list[dict[str, object]] = Field(default_factory=list)
    details: dict[str, object] = Field(default_factory=dict)