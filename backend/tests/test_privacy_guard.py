import json

import numpy as np
import pytest

from backend.app.models import UIElement
from backend.app.privacy import PrivacyGuard, build_safe_context, find_pii, mask_screenshot


def test_context_strips_pii_and_never_contains_pixels_or_geometry():
    raw_email = "private.person@example.test"
    raw_password = "hunter2-local-only"
    elements = [
        UIElement(visual_id="visual_1", text=raw_email, role="textbox", label="Email", filled=True,
                  confidence=0.99, x=10, y=20, width=100, height=25),
        UIElement(visual_id="visual_2", text=raw_password, role="password", label="Password", filled=True,
                  confidence=0.98, x=10, y=60, width=100, height=25),
    ]
    pixels = np.full((100, 200, 3), 255, dtype=np.uint8)
    masked = mask_screenshot(pixels, elements)
    serialized = PrivacyGuard.serialize(build_safe_context("submit as private.person@example.test", elements))
    planner_input = json.loads(serialized)

    assert raw_email not in serialized
    assert raw_password not in serialized
    assert "x" not in planner_input["elements"][0]
    assert "screenshot" not in serialized.lower()
    assert planner_input["privacy"]["raw_pii_included"] is False
    assert planner_input["privacy"]["raw_image_bytes_uploaded"] == 0
    assert masked.shape == pixels.shape
    assert np.array_equal(pixels, np.full_like(pixels, 255))


def test_guard_rejects_raw_dom_pixels_and_unknown_fields():
    safe = build_safe_context("Find submit", [])
    payload = safe.model_dump()
    payload["raw_dom"] = {"email": "private.person@example.test"}
    with pytest.raises(ValueError, match="allowlist"):
        PrivacyGuard.sanitize(payload)
        pixel_payload = safe.model_dump()
        pixel_payload["screenshot_bytes"] = bytes([0, 1, 2, 255])
        with pytest.raises(ValueError, match="allowlist"):
            PrivacyGuard.sanitize(pixel_payload)


def test_guard_rejects_sensitive_string_even_inside_allowed_goal():
    safe = build_safe_context("Find submit", [])
    payload = safe.model_dump()
    payload["goal"] = "Contact private.person@example.test"
    with pytest.raises(ValueError, match="sensitive value"):
        PrivacyGuard.sanitize(payload)


def test_government_identifier_is_not_misclassified_as_phone():
    assert [item.category for item in find_pii("ID 123-45-6789")] == ["government_id"]