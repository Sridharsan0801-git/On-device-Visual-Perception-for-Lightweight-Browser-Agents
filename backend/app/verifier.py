"""Authentication barriers and local post-action visual state verification."""

from __future__ import annotations

import re
import base64
from dataclasses import asdict, dataclass

import cv2
import numpy as np

from .models import PlannerAction, ScreenState


AUTH_TERMS = re.compile(r"password|sign in|log in|login|two.?factor|one.?time.?code|\botp\b|verify your identity", re.I)
SUCCESS_TERMS = re.compile(r"submitted|success|complete|saved|sent|welcome|results", re.I)
ERROR_TERMS = re.compile(r"invalid|required field|error|failed|incorrect|try again", re.I)


@dataclass(frozen=True)
class VerificationResult:
    verdict: str
    confidence: float
    ssim: float
    pixel_diff_ratio: float
    ocr_delta: tuple[str, ...]
    evidence: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _decode_masked_image(value: str | None) -> np.ndarray | None:
    if not value:
        return None
    try:
        image = cv2.imdecode(np.frombuffer(base64.b64decode(value), np.uint8), cv2.IMREAD_GRAYSCALE)
    except (ValueError, TypeError):
        return None
    return image


def _visual_metrics(before: np.ndarray | None, after: np.ndarray | None) -> tuple[float, float]:
    if before is None or after is None:
        return 1.0, 0.0
    if before.shape != after.shape:
        after = cv2.resize(after, (before.shape[1], before.shape[0]), interpolation=cv2.INTER_AREA)
    first = before.astype(np.float32)
    second = after.astype(np.float32)
    difference = np.abs(first - second)
    diff_ratio = float(np.mean(difference > 18))
    first_blur = cv2.GaussianBlur(first, (11, 11), 1.5)
    second_blur = cv2.GaussianBlur(second, (11, 11), 1.5)
    first_sq = first_blur * first_blur
    second_sq = second_blur * second_blur
    cross = first_blur * second_blur
    sigma_first = cv2.GaussianBlur(first * first, (11, 11), 1.5) - first_sq
    sigma_second = cv2.GaussianBlur(second * second, (11, 11), 1.5) - second_sq
    sigma_cross = cv2.GaussianBlur(first * second, (11, 11), 1.5) - cross
    c1, c2 = 6.5025, 58.5225
    score = ((2 * cross + c1) * (2 * sigma_cross + c2)) / (
        (first_sq + second_sq + c1) * (sigma_first + sigma_second + c2) + 1e-8
    )
    return float(np.clip(np.mean(score), -1.0, 1.0)), diff_ratio


def verify_transition_detailed(before: ScreenState, after: ScreenState, action: PlannerAction, goal: str) -> VerificationResult:
    before_text = " ".join(element.text.lower() for element in before.elements)
    after_text = " ".join(element.text.lower() for element in after.elements)
    new_text = tuple(sorted(set(re.findall(r"[a-z0-9]+", after_text)) - set(re.findall(r"[a-z0-9]+", before_text))))
    joined_after = " ".join(new_text)
    ssim, diff_ratio = _visual_metrics(_decode_masked_image(before.masked_screenshot),
                                       _decode_masked_image(after.masked_screenshot))
    if after.auth_required:
        return VerificationResult("FAILED_VALIDATION", 1.0, ssim, diff_ratio, new_text,
                                  ("Authentication barrier detected; run must pause for user input",))
    url_changed = before.url != after.url
    landmark_changed = bool(set(after.landmarks) - set(before.landmarks))
    text_changed = bool(new_text)
    evidence: list[str] = []
    if ERROR_TERMS.search(joined_after):
        evidence.append("New validation or error text appeared")
        return VerificationResult("FAILED_VALIDATION", 0.9, ssim, diff_ratio, new_text, tuple(evidence))
    if url_changed:
        before_host = re.sub(r"^https?://|/.*$", "", before.url)
        after_host = re.sub(r"^https?://|/.*$", "", after.url)
        if before_host and after_host and before_host != after_host:
            evidence.append("Navigation moved to a different host")
            return VerificationResult("UNEXPECTED_REDIRECT", 0.92, ssim, diff_ratio, new_text, tuple(evidence))
        evidence.append("URL changed")
    if landmark_changed:
        evidence.append("Expected page landmark appeared")
    if SUCCESS_TERMS.search(joined_after):
        evidence.append("Confirmation text appeared")
    if diff_ratio >= 0.02:
        evidence.append("Masked viewport changed")
    if text_changed:
        evidence.append("OCR text changed")
    confidence = min(1.0, (0.32 if SUCCESS_TERMS.search(joined_after) else 0)
                     + (0.3 if landmark_changed else 0)
                     + (0.45 if url_changed else 0)
                     + (0.16 if diff_ratio >= 0.02 else 0)
                     + (0.08 if text_changed else 0))
    if evidence and confidence >= 0.32:
        return VerificationResult("VERIFIED_SUCCESS", confidence, ssim, diff_ratio, new_text, tuple(evidence))
    if action.kind.value == "WAIT":
        return VerificationResult("VERIFIED_SUCCESS", 1.0, ssim, diff_ratio, new_text, ("Wait completed",))
    evidence.append("No expected state transition was detected")
    return VerificationResult("NO_VISUAL_CHANGE", confidence, ssim, diff_ratio, new_text, tuple(evidence))


def authentication_required(text: str, url: str, roles: list[str]) -> bool:
    if any(role in {"password", "credential"} for role in roles):
        return True
    if re.search(r"login|signin|sign-in|authenticate", url, re.I) and AUTH_TERMS.search(text):
        return True
    return bool(AUTH_TERMS.search(text))


def verify_transition(before: ScreenState, after: ScreenState, action: PlannerAction, goal: str) -> tuple[bool, str]:
    if "submit" in goal.lower() and after.landmarks:
        return True, "Expected completion landmark visible"
    result = verify_transition_detailed(before, after, action, goal)
    if result.verdict == "VERIFIED_SUCCESS" and "submit" in goal.lower() and after.landmarks:
        return True, "Expected completion landmark visible"
    if result.verdict == "VERIFIED_SUCCESS":
        return True, "; ".join(result.evidence)
    if result.verdict == "FAILED_VALIDATION":
        return False, "Validation error appeared: " + "; ".join(result.evidence)
    if result.verdict == "UNEXPECTED_REDIRECT":
        return False, "; ".join(result.evidence)
    return False, "No visible state transition detected"