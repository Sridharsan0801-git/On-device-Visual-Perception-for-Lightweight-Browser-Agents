"""Local PII detection, screenshot masking, and outbound allowlisting."""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np
from pydantic import ValidationError

from .models import PrivacySummary, SafeAgentContext, SafeVisualElement, UIElement


PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    "government_id": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)"),
    "payment_card": re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"),
    "api_key": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AKIA[A-Z0-9]{16})\b"),
    "token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+\S+)\b", re.I),
}
SENSITIVE_LABEL = re.compile(
    r"password|passcode|secret|api.?key|token|credit.?card|card.?number|"
    r"social.?security|\bssn\b|\botp\b|one.?time.?code|phone|email|address|full.?name|\bname\b",
    re.I,
)
AUTH_LABEL = re.compile(r"password|passcode|credential|\botp\b|one.?time.?code|two.?factor|verification.?code", re.I)
REDACTION = "[REDACTED]"


@dataclass(frozen=True)
class Redaction:
    category: str
    start: int
    end: int


def find_pii(text: str) -> list[Redaction]:
    matches = [
        Redaction(category, match.start(), match.end())
        for category, pattern in PII_PATTERNS.items()
        for match in pattern.finditer(text)
    ]
    selected: list[Redaction] = []
    for item in sorted(matches, key=lambda match: (match.start, -(match.end - match.start))):
        if selected and item.start < selected[-1].end:
            continue
        selected.append(item)
    return selected


def redact_text(text: str) -> tuple[str, list[str]]:
    matches = find_pii(text)
    for match in reversed(matches):
        text = text[: match.start] + REDACTION + text[match.end :]
    return text, [match.category for match in matches]


def _safe_semantic(value: str, sensitive: bool) -> str:
    if sensitive:
        return REDACTION
    return redact_text(value)[0]


def build_safe_context(goal: str, elements: list[UIElement]) -> SafeAgentContext:
    safe_goal, goal_categories = redact_text(goal)
    safe_elements: list[SafeVisualElement] = []
    categories = list(goal_categories)
    sensitive_count = 0
    value_count = 0
    for element in elements:
        sensitive = bool(SENSITIVE_LABEL.search(f"{element.label} {element.role}"))
        safe_text, text_categories = redact_text(element.text)
        categories.extend(text_categories)
        redact_control = sensitive and bool(element.filled or element.text)
        sensitive_count += int(redact_control)
        value_count += int(redact_control) if redact_control else len(text_categories)
        safe_elements.append(
            SafeVisualElement(
                visual_id=element.visual_id,
                safe_text=REDACTION if redact_control else safe_text,
                role=element.role,
                element_type=element.element_type,
                label=_safe_semantic(element.label, sensitive),
                filled=element.filled,
                confidence=element.confidence,
            )
        )
    return SafeAgentContext(
        goal=safe_goal,
        privacy=PrivacySummary(
            masked_count=len(goal_categories) + value_count,
            masked_categories=sorted(set(categories)),
        ),
        elements=tuple(safe_elements),
        redaction_legend=("[REDACTED] = sensitive value omitted locally",),
    )


class PrivacyGuard:
    """Validates and emits only the declared planner input schema."""

    @staticmethod
    def sanitize(value: SafeAgentContext | dict[str, object]) -> SafeAgentContext:
        try:
            context = value if isinstance(value, SafeAgentContext) else SafeAgentContext.model_validate(value)
        except ValidationError as error:
            raise ValueError("Planner input failed the SafeAgentContext allowlist") from error
        serialized = context.model_dump_json()
        if any(pattern.search(serialized) for pattern in PII_PATTERNS.values()):
            raise ValueError("Planner input contains a sensitive value")
        if any(
            SENSITIVE_LABEL.search(f"{item.label} {item.role}")
            and item.filled
            and item.safe_text not in {"", REDACTION}
            for item in context.elements
        ):
            raise ValueError("Planner input contains a sensitive field value")
        return context

    @classmethod
    def serialize(cls, value: SafeAgentContext | dict[str, object]) -> str:
        return cls.sanitize(value).model_dump_json()


def mask_screenshot(image: np.ndarray, elements: list[UIElement]) -> np.ndarray:
    """Return a masked copy; sensitive controls are never altered in-place."""
    masked = image.copy()
    height, width = masked.shape[:2]
    for element in elements:
        has_sensitive_content = bool(find_pii(f"{element.label} {element.text}"))
        sensitive_control = bool(SENSITIVE_LABEL.search(f"{element.label} {element.role}") and
                                 (element.filled or element.text))
        if not (has_sensitive_content or sensitive_control):
            continue
        x1 = max(0, min(width, element.x))
        y1 = max(0, min(height, element.y))
        x2 = max(x1, min(width, element.x + element.width))
        y2 = max(y1, min(height, element.y + element.height))
        if x2 > x1 and y2 > y1:
            roi = masked[y1:y2, x1:x2]
            masked[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (31, 31), 0)
    return masked