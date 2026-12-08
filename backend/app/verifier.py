"""Authentication barriers and local post-action visual state verification."""

from __future__ import annotations

import re

from .models import PlannerAction, ScreenState


AUTH_TERMS = re.compile(r"password|sign in|log in|login|two.?factor|one.?time.?code|\botp\b|verify your identity", re.I)


def authentication_required(text: str, url: str, roles: list[str]) -> bool:
    if any(role in {"password", "credential"} for role in roles):
        return True
    if re.search(r"login|signin|sign-in|authenticate", url, re.I) and AUTH_TERMS.search(text):
        return True
    return bool(AUTH_TERMS.search(text))


def verify_transition(before: ScreenState, after: ScreenState, action: PlannerAction, goal: str) -> tuple[bool, str]:
    if "submit" in goal.lower() and after.landmarks:
        return True, "Expected completion landmark visible"
    before_text = " ".join(element.text.lower() for element in before.elements)
    after_text = " ".join(element.text.lower() for element in after.elements)
    if "submit" in goal.lower() and any(term in after_text for term in ("form submitted", "submitted successfully", "registration complete")):
        return True, "Expected completion landmark visible"
    if before.url != after.url:
        return True, "Page URL changed after action"
    if before.screen_signature and before.screen_signature != after.screen_signature:
        return True, "Visible screen state changed after action"
    if before_text != after_text:
        return True, "Visible OCR text changed after action"
    if action.kind.value == "WAIT":
        return True, "Wait completed"
    return False, "No visible state transition detected"