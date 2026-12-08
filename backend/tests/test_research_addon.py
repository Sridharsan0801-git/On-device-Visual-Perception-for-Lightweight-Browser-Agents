import asyncio
import base64
import time

import cv2
import numpy as np
import pytest

from backend.app.config import Settings
from backend.app.models import ActionKind, PlannerAction, SafeVisualElement, ScreenState, UIElement
from backend.app.nl_command import parse_command, score_candidate
from backend.app.perception_ui import OCRBox, detect_visual_elements, evaluate_detection_accuracy, merge_ocr_words
from backend.app.perception import PerceptionEngine
from backend.app.planner import LLMPlanner, PlannerError, get_planner
from backend.app.privacy import PrivacySummary, build_safe_context
from backend.app.privacy_audit import PrivacyTelemetry, canary_leak_self_test
from backend.app.controller import AgentController
from backend.app.profiler import ResourceProfiler, choose_adaptive_profile
from backend.app.config import Settings
from backend.app.privacy import PrivacyGuard
from backend.app.verifier import verify_transition_detailed


def test_ocr_words_merge_into_reading_order_lines():
    merged = merge_ocr_words([
        OCRBox("button", 0.9, 65, 20, 42, 16),
        OCRBox("Login", 0.95, 10, 20, 45, 16),
        OCRBox("Email", 0.9, 10, 60, 42, 16),
    ])

    assert [line.text for line in merged] == ["Login button", "Email"]


def test_visual_detection_classifies_action_button_with_spatial_ocr():
    image = np.full((160, 360, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (80, 60), (260, 110), (15, 15, 15), 2)
    elements = detect_visual_elements(image, [OCRBox("Submit", 0.95, 115, 77, 95, 22)])

    assert any(element.element_type == "button" and "Submit" in element.label for element in elements)


def test_detection_accuracy_uses_iou_threshold_and_input_class_mapping():
    visual = UIElement(visual_id="visual_1", element_type="text_input", role="textbox", confidence=0.9,
                       x=10, y=10, width=100, height=30)
    metrics = evaluate_detection_accuracy([visual], [
        {"element_type": "input", "x": 10, "y": 10, "width": 100, "height": 30},
    ])

    assert metrics["precision"] == metrics["recall"] == metrics["f1"] == metrics["mean_iou"] == 1.0


def test_local_parser_extracts_ordered_subgoals_and_matcher_prefers_button():
    goals = parse_command("Find the login button, then fill in the registration form and submit it")
    button = SafeVisualElement(visual_id="visual_1", safe_text="Sign in", role="button", element_type="button",
                               label="Sign in", confidence=0.9)
    textbox = SafeVisualElement(visual_id="visual_2", safe_text="", role="textbox", element_type="text_input",
                                label="Email", confidence=0.9)

    assert [goal.kind for goal in goals] == ["FIND", "FILL_FORM", "SUBMIT"]
    assert score_candidate("login button", button) > score_candidate("login button", textbox)


def _screen(text: str, image: np.ndarray) -> ScreenState:
    encoded, buffer = cv2.imencode(".png", image)
    assert encoded
    return ScreenState(observation_id="obs_1", url="https://example.test/form", width=image.shape[1],
                       height=image.shape[0], captured_at=time.time(),
                       elements=[UIElement(visual_id="visual_1", text=text, label="status", confidence=0.9,
                                           x=5, y=5, width=80, height=20)],
                       masked_screenshot=base64.b64encode(buffer).decode("ascii"))


@pytest.mark.asyncio
async def test_local_only_blocks_llm_before_constructing_http_client(monkeypatch):
    def forbidden_client(*args, **kwargs):
        raise AssertionError("HTTP client must not be constructed in LOCAL_ONLY mode")

    monkeypatch.setattr("backend.app.planner.httpx.AsyncClient", forbidden_client)
    planner = LLMPlanner(Settings(local_only=True, llm_base_url="http://127.0.0.1:11434", llm_model="test"))
    context = build_safe_context("Find submit", [])

    with pytest.raises(PlannerError, match="LOCAL_ONLY"):
        await planner.plan(context)
    with pytest.raises(PlannerError, match="LOCAL_ONLY"):
        get_planner("sanitized_llm", Settings(local_only=True))


def test_canary_self_test_and_privacy_telemetry_keep_raw_uploads_zero():
    result = canary_leak_self_test()
    telemetry = PrivacyTelemetry()
    telemetry.observe_context(build_safe_context("Find submit", []))

    assert result["passed"] is True
    assert telemetry.as_dict()["raw_screenshot_bytes_uploaded"] == 0
    assert telemetry.as_dict()["raw_dom_bytes_uploaded"] == 0
    assert telemetry.as_dict()["outbound_context_bytes"] == 0
    with pytest.raises(RuntimeError, match="prohibited"):
        telemetry.record_raw_upload(screenshot_bytes=1)


@pytest.mark.asyncio
async def test_canary_values_on_local_browser_page_never_enter_planner_input():
    from pathlib import Path

    page_path = Path(__file__).resolve().parents[2] / "demo_pages" / "privacy_canary.html"
    controller = AgentController(lambda event: asyncio.sleep(0), Settings(ocr_backend="opencv", settle_ms=0))
    controller.page = await controller.browser.start(page_path.as_uri(), visible=False)
    try:
        state, _ = await controller.observe("Audit the local privacy canary form")
        planner_input = PrivacyGuard.serialize(state.safe_context)
        assert "canary-person-924@example.test" not in planner_input
        assert "canary-secret-7319" not in planner_input
        assert state.safe_context.privacy.raw_pii_included is False
    finally:
        await controller.browser.close()


def test_detailed_verifier_distinguishes_success_from_validation_error():
    before_image = np.full((80, 120, 3), 255, dtype=np.uint8)
    after_image = before_image.copy()
    cv2.rectangle(after_image, (20, 20), (100, 60), (0, 0, 0), -1)
    before = _screen("Submit", before_image)
    success = _screen("Submitted successfully", after_image)
    error = _screen("Invalid required field", after_image)
    click = PlannerAction(kind=ActionKind.CLICK, visual_id="visual_1")

    success_result = verify_transition_detailed(before, success, click, "Submit form")
    error_result = verify_transition_detailed(before, error, click, "Submit form")

    assert success_result.verdict == "VERIFIED_SUCCESS"
    assert success_result.pixel_diff_ratio > 0
    assert error_result.verdict == "FAILED_VALIDATION"


def test_resource_profiler_reports_rss_and_cpu_metrics():
    profiler = ResourceProfiler(interval_seconds=0.02).start()
    allocation = bytearray(256_000)
    time.sleep(0.06)
    allocation[0] = 1
    metrics = profiler.stop()

    assert metrics["baseline_rss_mb"] > 0
    assert metrics["peak_rss_mb"] >= metrics["baseline_rss_mb"]
    assert metrics["inference_memory_delta_mb"] >= 0
    assert metrics["process_cpu_peak_percent"] >= 0


def test_adaptive_profile_selector_measures_all_cpu_profiles():
    image = np.full((100, 220, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (20, 30), (180, 65), (0, 0, 0), 2)
    selected, measurements = choose_adaptive_profile(image, PerceptionEngine("opencv"))

    assert selected in {"fast_cpu", "balanced_cpu", "high_accuracy_cpu"}
    assert {item["profile"] for item in measurements} == {"fast_cpu", "balanced_cpu", "high_accuracy_cpu"}