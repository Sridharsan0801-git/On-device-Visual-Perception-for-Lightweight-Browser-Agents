"""Auditable counters for the local privacy boundary and canary self-test."""

from __future__ import annotations

from dataclasses import dataclass

from .models import SafeAgentContext
from .privacy import PrivacyGuard


@dataclass
class PrivacyTelemetry:
    raw_screenshot_bytes_uploaded: int = 0
    raw_dom_bytes_uploaded: int = 0
    pii_entities_detected: int = 0
    pii_regions_masked: int = 0
    raw_pii_leaked_count: int = 0
    outbound_context_bytes: int = 0

    def observe_context(self, context: SafeAgentContext, *, sanitized_llm: bool = False) -> dict[str, int]:
        safe = PrivacyGuard.sanitize(context)
        self.pii_entities_detected += safe.privacy.masked_count
        self.pii_regions_masked += safe.privacy.masked_count
        if sanitized_llm:
            self.outbound_context_bytes += len(safe.model_dump_json().encode("utf-8"))
        return self.as_dict()

    def record_raw_upload(self, *, screenshot_bytes: int = 0, dom_bytes: int = 0) -> None:
        if screenshot_bytes or dom_bytes:
            raise RuntimeError("Raw screenshot and DOM uploads are prohibited")
        self.raw_screenshot_bytes_uploaded = 0
        self.raw_dom_bytes_uploaded = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "raw_screenshot_bytes_uploaded": self.raw_screenshot_bytes_uploaded,
            "raw_dom_bytes_uploaded": self.raw_dom_bytes_uploaded,
            "pii_entities_detected": self.pii_entities_detected,
            "pii_regions_masked": self.pii_regions_masked,
            "raw_pii_leaked_count": self.raw_pii_leaked_count,
            "outbound_context_bytes": self.outbound_context_bytes,
        }


def canary_leak_self_test() -> dict[str, object]:
    """Assert synthetic email and secret canaries do not survive the allowlist."""
    from .models import UIElement
    from .privacy import build_safe_context

    canaries = ("canary-l2-private@example.test", "canary-local-secret-8342")
    elements = [
        UIElement(visual_id="visual_1", text=canaries[0], role="textbox", element_type="text_input",
                  label="Email", filled=True, confidence=1.0, x=1, y=1, width=100, height=24),
        UIElement(visual_id="visual_2", text=canaries[1], role="password", element_type="password_input",
                  label="Password", filled=True, confidence=1.0, x=1, y=30, width=100, height=24),
    ]
    serialized = PrivacyGuard.serialize(build_safe_context("Check the canary test", elements))
    leaked = [canary for canary in canaries if canary in serialized]
    if leaked:
        raise AssertionError("Synthetic privacy canary survived SafeAgentContext sanitization")
    return {"passed": True, "canary_count": len(canaries), "raw_pii_leaked_count": 0}