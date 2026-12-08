"""Bounded local perception-planning-action loop with WebSocket event delivery."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import time
import uuid
from collections.abc import Awaitable, Callable

import cv2
import numpy as np
from playwright.async_api import Page

from .browser import LocalBrowser
from .config import Settings, settings
from .models import ActionKind, AgentEvent, AgentStatus, PlannerAction, RunMetrics, ScreenState, UIElement
from .perception import PerceptionEngine
from .planner import Planner, PlannerError, get_planner, PrivacyGuardPatterns
from .privacy import AUTH_LABEL, PrivacyGuard, build_safe_context, mask_screenshot
from .privacy_audit import PrivacyTelemetry
from .profiler import PROFILE_SCALES, ResourceProfiler, apply_profile, choose_adaptive_profile
from .verifier import authentication_required, verify_transition_detailed


MAX_STEPS = 10
EventSink = Callable[[AgentEvent], Awaitable[None]]


class AgentController:
    def __init__(self, sink: EventSink, config: Settings = settings) -> None:
        self.sink = sink
        self.config = config
        self.stop_event = asyncio.Event()
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.run_id = uuid.uuid4().hex[:12]
        self.browser = LocalBrowser()
        self.page: Page | None = None
        self.perception = PerceptionEngine(config.ocr_backend)
        self.used_observations: set[str] = set()
        self.profile = config.perception_profile
        self.resolved_profile: str | None = None
        self.adaptive_measurements: list[dict[str, float | str]] = []
        self.active_planner_mode = "local_only"
        self.privacy_telemetry = PrivacyTelemetry()
        self.resource_profiler = ResourceProfiler()

    async def emit(self, event_type: str, **kwargs: object) -> None:
        await self.sink(AgentEvent(type=event_type, run_id=self.run_id, timestamp=time.time(), **kwargs))

    async def stop(self) -> None:
        self.stop_event.set()
        self.pause_event.set()

    def pause(self) -> None:
        self.pause_event.clear()

    def resume(self) -> None:
        self.pause_event.set()

    async def observe(self, goal: str) -> tuple[ScreenState, RunMetrics]:
        if not self.page:
            raise RuntimeError("Browser page is not active")
        capture_started = time.perf_counter()
        raw_png = await self.page.screenshot(full_page=False)
        image = cv2.imdecode(np.frombuffer(raw_png, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Local screenshot decode failed")
        capture_ms = (time.perf_counter() - capture_started) * 1000
        profile = self.resolved_profile or self.profile
        if profile == "auto_adaptive":
            profile, self.adaptive_measurements = await asyncio.to_thread(
                choose_adaptive_profile, image, self.perception,
                accuracy_budget=self.config.accuracy_budget, latency_budget_ms=self.config.latency_budget_ms,
            )
            self.resolved_profile = profile
        if profile not in PROFILE_SCALES:
            raise RuntimeError(f"Unsupported CPU perception profile: {profile}")
        profiled_image = apply_profile(image, profile)
        perception_started = time.perf_counter()
        elements, lines, contours, ocr_ms, ui_detection_ms = await asyncio.to_thread(
            self.perception.perceive_detailed, profiled_image
        )
        scale = PROFILE_SCALES[profile]
        if scale != 1.0:
            for element in elements:
                element.x = max(0, round(element.x / scale))
                element.y = max(0, round(element.y / scale))
                element.width = max(1, round(element.width / scale))
                element.height = max(1, round(element.height / scale))
            contours = [(round(x / scale), round(y / scale), max(1, round(w / scale)), max(1, round(h / scale)))
                        for x, y, w, h in contours]
        perception_ms = (time.perf_counter() - perception_started) * 1000
        controls = await self.page.locator("input, button, textarea, select, a, [role='button'], [role='link']").evaluate_all(
            r"""nodes => nodes.map(node => {
              const rect = node.getBoundingClientRect();
              const type = (node.getAttribute('type') || '').toLowerCase();
              const label = [node.getAttribute('aria-label'), node.labels ? Array.from(node.labels).map(item => item.innerText).join(' ') : '', node.getAttribute('placeholder'), node.getAttribute('name'), node.innerText].filter(Boolean).join(' ').trim();
              const sensitive = /password|passcode|secret|api.?key|token|credit.?card|card.?number|ssn|otp|one.?time.?code|phone|email|address|full.?name|\bname\b/i.test(label + ' ' + type);
                            const value = 'value' in node && type !== 'password' ? String(node.value || '') : '';
                            return { x: rect.x, y: rect.y, width: rect.width, height: rect.height, type, label, value,
                                filled: Boolean(('value' in node && node.value) || node.checked), tag: node.tagName.toLowerCase(),
                                explicitRole: node.getAttribute('role'), sensitive };
            }).filter(item => item.width > 0 && item.height > 0)"""
        )
        for control in controls:
            x, y = int(control["x"]), int(control["y"])
            width, height = max(1, int(control["width"])), max(1, int(control["height"]))
            matching = next((element for element in elements
                             if element.x < x + width and element.x + element.width > x
                             and element.y < y + height and element.y + element.height > y), None)
            kind = control["type"]
            label = str(control["label"] or "")
            role = "password" if kind == "password" else "credential" if AUTH_LABEL.search(label) else (
                "button" if control["tag"] == "button" or control["type"] == "submit" or control["explicitRole"] == "button"
                else "checkbox" if kind == "checkbox" else "textbox"
            )
            if control["tag"] == "select":
                role = "combobox"
            element_type = (
                "password_input" if kind == "password" else "checkbox" if kind == "checkbox"
                else "radio" if kind == "radio" else "dropdown" if control["tag"] == "select"
                else "button" if role == "button" else "link" if control["tag"] == "a"
                else "text_input" if role in {"textbox", "credential"} else "container"
            )
            label = label or role
            if matching:
                matching.role = role
                matching.element_type = element_type
                matching.label = label
                matching.filled = bool(control["filled"])
                if control["value"]:
                    matching.text = str(control["value"])
            else:
                elements.append(UIElement(
                    visual_id=f"visual_{len(elements) + 1}", text=str(control["value"]), role=role,
                    element_type=element_type, label=label, filled=bool(control["filled"]), confidence=1.0,
                    x=max(0, x), y=max(0, y),
                    width=width, height=height,
                ))
        privacy_started = time.perf_counter()
        context = PrivacyGuard.sanitize(build_safe_context(goal, elements))
        privacy_audit = self.privacy_telemetry.observe_context(
            context, sanitized_llm=self.active_planner_mode == "sanitized_llm"
        )
        masked = mask_screenshot(image, elements)
        encoded, buffer = cv2.imencode(".png", masked)
        if not encoded:
            raise RuntimeError("Masked screenshot encoding failed")
        privacy_ms = (time.perf_counter() - privacy_started) * 1000
        visible_text = " ".join(line.text for line in lines)
        page_text = await self.page.locator("body").inner_text()
        auth = authentication_required(f"{visible_text} {page_text}", self.page.url, [element.role for element in elements])
        normalized_page_text = " ".join(page_text.lower().split())
        known_landmarks = ("form submitted", "submitted successfully", "registration complete")
        landmarks = tuple(term for term in known_landmarks if term in normalized_page_text)
        safe_by_id = {element.visual_id: element for element in context.elements}
        display_elements = [
            element.model_copy(update={
                "text": safe_by_id[element.visual_id].safe_text,
                "label": safe_by_id[element.visual_id].label,
            })
            for element in elements if element.visual_id in safe_by_id
        ]
        state = ScreenState(
            observation_id=uuid.uuid4().hex[:12], url=self.page.url,
            width=image.shape[1], height=image.shape[0], elements=elements,
            safe_context=context, masked_screenshot=base64.b64encode(buffer).decode("ascii"),
            auth_required=auth, landmarks=landmarks, captured_at=time.time(),
            screen_signature=hashlib.sha256(normalized_page_text.encode("utf-8")).hexdigest(),
        )
        await self.emit(
            "observation", status=AgentStatus.RUNNING, observation_id=state.observation_id,
            safe_context=context, planner_payload_json=PrivacyGuard.serialize(context),
            masked_screenshot=state.masked_screenshot, elements=display_elements,
            details={"screen_width": image.shape[1], "screen_height": image.shape[0],
                     "contours": [{"x": x, "y": y, "width": w, "height": h} for x, y, w, h in contours],
                     "browser_source": self.browser.browser_source, "line_count": len(lines),
                     "profile": profile, "adaptive_measurements": self.adaptive_measurements,
                     "privacy_audit": privacy_audit},
            metrics=RunMetrics(perception_ms=perception_ms, privacy_ms=privacy_ms, capture_ms=capture_ms,
                               ocr_ms=ocr_ms, ui_detection_ms=ui_detection_ms, privacy_mask_ms=privacy_ms),
        )
        return state, RunMetrics(perception_ms=perception_ms, privacy_ms=privacy_ms, capture_ms=capture_ms,
                                 ocr_ms=ocr_ms, ui_detection_ms=ui_detection_ms, privacy_mask_ms=privacy_ms)

    async def execute(self, action: PlannerAction, state: ScreenState) -> str:
        if not self.page:
            raise RuntimeError("Browser page is not active")
        if state.observation_id in self.used_observations:
            raise RuntimeError("Observation binding has already been consumed")
        self.used_observations.add(state.observation_id)
        if action.kind in {ActionKind.WAIT, ActionKind.STOP, ActionKind.PAUSE_AUTH}:
            if action.kind == ActionKind.WAIT:
                await self.page.wait_for_timeout(min(max(int(action.value or "500"), 0), 5000))
            return "visual_perception"
        element = next((item for item in state.elements if item.visual_id == action.visual_id), None)
        if element is None:
            raise RuntimeError("Action visual ID is not in the bound observation")
        if action.kind == ActionKind.TYPE:
            if element.role in {"password", "credential"}:
                raise RuntimeError("Typing into authentication controls is prohibited")
            if action.value is None or any(pattern.search(action.value) for pattern in PrivacyGuardPatterns):
                raise RuntimeError("Sensitive or missing typing value rejected")
        await self.page.mouse.click(element.x + element.width // 2, element.y + element.height // 2)
        if action.kind == ActionKind.TYPE:
            await self.page.keyboard.insert_text(action.value or "")
        elif action.kind == ActionKind.PRESS_KEY:
            await self.page.keyboard.press(action.value or "Enter")
        return "visual_perception"

    async def run(self, target_url: str, goal: str, visible: bool = True, planner_mode: str = "local_only",
                  profile: str | None = None) -> None:
        status = AgentStatus.RUNNING
        self.active_planner_mode = planner_mode
        self.profile = profile or self.config.perception_profile
        self.resource_profiler.start()
        self.privacy_telemetry.record_raw_upload()
        await self.emit("status", status=status, details={"message": "Starting local browser"})
        try:
            self.page = await self.browser.start(target_url, visible)
            state, _ = await self.observe(goal)
            for step in range(1, MAX_STEPS + 1):
                await self.pause_event.wait()
                if self.stop_event.is_set():
                    status = AgentStatus.STOPPED
                    break
                if state.auth_required:
                    status = AgentStatus.PAUSED_AUTH
                    await self.emit("status", status=status,
                                    details={"message": "User authentication required — waiting for user"})
                    return
                if not state.safe_context:
                    raise RuntimeError("Missing validated safe context")
                planner: Planner = get_planner(planner_mode, self.config)
                planner_started = time.perf_counter()
                try:
                    action = await planner.plan(PrivacyGuard.sanitize(state.safe_context))
                except PlannerError as error:
                    status = AgentStatus.ERROR
                    await self.emit("planner_error", status=status, step=step,
                                    details={"message": str(error), "planner_mode": planner_mode})
                    return
                planner_ms = (time.perf_counter() - planner_started) * 1000
                metrics = RunMetrics(planner_ms=planner_ms, planning_ms=planner_ms)
                await self.emit("action", status=status, step=step, observation_id=state.observation_id,
                                action=action, metrics=metrics,
                                details={"grounding": "visual_perception"})
                if action.kind == ActionKind.STOP:
                    status = AgentStatus.COMPLETED
                    break
                if action.kind == ActionKind.PAUSE_AUTH:
                    status = AgentStatus.PAUSED_AUTH
                    await self.emit("status", status=status,
                                    details={"message": "User authentication required — waiting for user"})
                    return
                await self.pause_event.wait()
                if self.stop_event.is_set():
                    status = AgentStatus.STOPPED
                    break
                before_id = state.observation_id
                action_started = time.perf_counter()
                await self.execute(action, state)
                action_ms = (time.perf_counter() - action_started) * 1000
                await self.page.wait_for_timeout(self.config.settle_ms)
                after, metrics = await self.observe(goal)
                verify_started = time.perf_counter()
                detailed = verify_transition_detailed(state, after, action, goal)
                verified = detailed.verdict == "VERIFIED_SUCCESS" or ("submit" in goal.lower() and bool(after.landmarks))
                message = ("Expected completion landmark visible" if "submit" in goal.lower() and after.landmarks
                           else "; ".join(detailed.evidence))
                metrics.verification_ms = (time.perf_counter() - verify_started) * 1000
                metrics.action_ms = action_ms
                metrics.planning_ms = planner_ms
                metrics.planner_ms = planner_ms
                metrics.total_step_ms = (metrics.capture_ms + metrics.ocr_ms + metrics.ui_detection_ms
                                         + metrics.privacy_mask_ms + planner_ms + action_ms + metrics.verification_ms)
                await self.emit("verification", status=status, step=step,
                                before_observation_id=before_id, after_observation_id=after.observation_id,
                                metrics=metrics, details={"verified": verified, "message": message,
                                                         "grounding": "visual_perception", **detailed.as_dict(),
                                                         "before_masked_screenshot": state.masked_screenshot,
                                                         "after_masked_screenshot": after.masked_screenshot})
                state = after
                if state.auth_required:
                    status = AgentStatus.PAUSED_AUTH
                    await self.emit("status", status=status,
                                    details={"message": "User authentication required — waiting for user"})
                    return
                if verified and "completion landmark" in message.lower():
                    status = AgentStatus.COMPLETED
                    break
                if verified and action.kind == ActionKind.CLICK and any(word in goal.lower() for word in ("search", "find", "look up")):
                    status = AgentStatus.COMPLETED
                    break
            else:
                status = AgentStatus.COMPLETED
            await self.emit("status", status=status,
                            details={"message": "Run stopped" if status == AgentStatus.STOPPED else "Run complete"})
        except Exception as error:
            status = AgentStatus.ERROR
            await self.emit("status", status=status,
                            details={"message": f"{type(error).__name__}: {str(error)[:200]}"})
        finally:
            await self.browser.close()
            resources = self.resource_profiler.stop()
            await self.emit("run_metrics", status=status,
                            metrics=RunMetrics(**resources),
                            details={"privacy_audit": self.privacy_telemetry.as_dict(),
                                     "profile": self.resolved_profile or self.profile,
                                     "planner_mode": planner_mode, "local_only": self.config.local_only})