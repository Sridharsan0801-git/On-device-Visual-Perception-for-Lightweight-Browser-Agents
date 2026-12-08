"""Local visual UI classification and evaluation-only geometry matching."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from .models import UIElement


@dataclass(frozen=True)
class OCRBox:
    text: str
    confidence: float
    x: int
    y: int
    width: int
    height: int


def merge_ocr_words(words: Sequence[OCRBox], row_tolerance: float = 0.6) -> list[OCRBox]:
    """Merge adjacent OCR word boxes into reading-order line boxes."""
    rows: list[list[OCRBox]] = []
    for word in sorted(words, key=lambda item: (item.y + item.height / 2, item.x)):
        row = next((candidate for candidate in rows if abs(
            (sum(item.y + item.height / 2 for item in candidate) / len(candidate))
            - (word.y + word.height / 2)
        ) <= max(4, min(word.height, max(item.height for item in candidate)) * row_tolerance)), None)
        if row is None:
            rows.append([word])
        else:
            row.append(word)

    merged: list[OCRBox] = []
    for row in sorted(rows, key=lambda items: min(item.y for item in items)):
        line: list[OCRBox] = []
        for word in sorted(row, key=lambda item: item.x):
            if line and word.x - (line[-1].x + line[-1].width) > max(18, int(word.height * 1.8)):
                merged.append(_join_words(line))
                line = []
            line.append(word)
        if line:
            merged.append(_join_words(line))
    return merged


def _join_words(words: Sequence[OCRBox]) -> OCRBox:
    x1 = min(item.x for item in words)
    y1 = min(item.y for item in words)
    x2 = max(item.x + item.width for item in words)
    y2 = max(item.y + item.height for item in words)
    return OCRBox(" ".join(item.text.strip() for item in words if item.text.strip()),
                  sum(item.confidence for item in words) / len(words), x1, y1, x2 - x1, y2 - y1)


def _overlap(box: tuple[int, int, int, int], line: OCRBox) -> bool:
    x, y, width, height = box
    return x < line.x + line.width and x + width > line.x and y < line.y + line.height and y + height > line.y


def _candidate_regions(image: np.ndarray) -> list[tuple[int, int, int, int]]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 35, 120)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    height, width = gray.shape
    candidates: list[tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, box_width, box_height = cv2.boundingRect(contour)
        if box_width < 16 or box_height < 12 or box_width > width * 0.96 or box_height > height * 0.42:
            continue
        if box_width * box_height > width * height * 0.3:
            continue
        box = (x, y, box_width, box_height)
        if any(_box_iou(box, existing) > 0.78 for existing in candidates):
            continue
        candidates.append(box)
    return sorted(candidates, key=lambda box: (box[1], box[0], box[2] * box[3]))


def _box_iou(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    intersection = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def _nearby_label(box: tuple[int, int, int, int], lines: Sequence[OCRBox]) -> str:
    x, y, width, height = box
    inside = [line for line in lines if _overlap(box, line)]
    if inside:
        return max(inside, key=lambda item: item.confidence).text
    candidates = [
        (line, max(0, x - (line.x + line.width)) + max(0, line.x - (x + width))
         + max(0, y - (line.y + line.height)) + max(0, line.y - (y + height)))
        for line in lines
    ]
    nearby = [(line, distance) for line, distance in candidates if distance <= max(100, height * 2, width * 0.3)]
    return min(nearby, key=lambda item: item[1])[0].text if nearby else ""


def _classify(box: tuple[int, int, int, int], label: str, image: np.ndarray) -> tuple[str, str, float]:
    x, y, width, height = box
    lowered = label.lower()
    aspect = width / max(height, 1)
    if re.search(r"password|passcode|one.?time|verification code|\botp\b", lowered):
        return "password_input", "password", 0.88
    if re.search(r"alert|error|success|warning|submitted", lowered) and width > image.shape[1] * 0.35:
        return "banner_alert", "alert", 0.78
    if re.search(r"home|about|contact|tables|help|menu|dashboard|settings", lowered) and aspect > 1.6:
        return ("menu_item", "menuitem", 0.72) if "menu" in lowered else ("link", "link", 0.70)
    if aspect < 1.45 and 12 <= height <= 52:
        crop = image[y:min(image.shape[0], y + height), x:min(image.shape[1], x + width)]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.size else np.empty((0, 0), dtype=np.uint8)
        circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1.2, max(8, height // 2), param1=80,
                                   param2=18, minRadius=5, maxRadius=max(6, height // 2)) if gray.size else None
        return ("radio", "radio", 0.78) if circles is not None else ("checkbox", "checkbox", 0.76)
    if aspect > 2.0 and height >= 16:
        if re.search(r"select|choose|country|state|category|option", lowered):
            return "dropdown", "combobox", 0.78
        if re.search(r"submit|search|continue|next|sign.?in|log.?in|register|save|cancel|send|apply", lowered):
            return "button", "button", 0.82
        if 18 <= height <= 78:
            return "text_input", "textbox", 0.68
        return "button", "button", 0.58
    return "container", "container", 0.5


def detect_visual_elements(image: np.ndarray, ocr_lines: Sequence[OCRBox]) -> list[UIElement]:
    """Detect typed candidates from pixels and spatially associate local OCR labels."""
    lines = merge_ocr_words(ocr_lines)
    height, width = image.shape[:2]
    elements: list[UIElement] = []
    for box in _candidate_regions(image):
        x, y, box_width, box_height = box
        label = _nearby_label(box, lines)
        element_type, role, confidence = _classify(box, label, image)
        if element_type == "container" and label and re.search(r"^\s*(https?://)?[\w.-]+\.[a-z]{2,}", label, re.I):
            element_type, role, confidence = "link", "link", 0.66
        elements.append(UIElement(
            visual_id=f"visual_{len(elements) + 1}", text=label, role=role, element_type=element_type,
            label=label, confidence=confidence, x=max(0, x), y=max(0, y),
            width=max(1, min(box_width, width - x)), height=max(1, min(box_height, height - y)),
        ))
    return elements


def _class_key(value: str) -> str:
    if value in {"text_input", "password_input", "input", "textbox"}:
        return "input"
    if value in {"link", "menu_item"}:
        return "link"
    return value


def evaluate_detection_accuracy(
    predicted: Sequence[UIElement],
    ground_truth: Sequence[Mapping[str, object]],
    iou_threshold: float = 0.5,
) -> dict[str, object]:
    """Greedily match local visual boxes against evaluation-only DOM boxes by class and IoU."""
    truth = [item for item in ground_truth if _class_key(str(item.get("element_type", item.get("type", ""))))
             in {"button", "input", "link"}]
    detections = [item for item in predicted if _class_key(item.element_type) in {"button", "input", "link"}]
    candidates: list[tuple[float, int, int]] = []
    for pred_index, pred in enumerate(detections):
        for truth_index, item in enumerate(truth):
            if _class_key(pred.element_type) != _class_key(str(item.get("element_type", item.get("type", "")))):
                continue
            box = (float(item.get("x", 0)), float(item.get("y", 0)),
                   float(item.get("width", 0)), float(item.get("height", 0)))
            px1, py1 = pred.x, pred.y
            ix = max(0.0, min(px1 + pred.width, box[0] + box[2]) - max(px1, box[0]))
            iy = max(0.0, min(py1 + pred.height, box[1] + box[3]) - max(py1, box[1]))
            union = pred.width * pred.height + box[2] * box[3] - ix * iy
            iou = ix * iy / union if union > 0 else 0.0
            candidates.append((iou, pred_index, truth_index))
    matched_predictions: set[int] = set()
    matched_truth: set[int] = set()
    matched_ious: list[float] = []
    matched_types: dict[str, list[float]] = {name: [] for name in ("button", "input", "link")}
    prediction_types = [_class_key(item.element_type) for item in detections]
    truth_types = [_class_key(str(item.get("element_type", item.get("type", "")))) for item in truth]
    for iou, pred_index, truth_index in sorted(candidates, reverse=True):
        if iou < iou_threshold or pred_index in matched_predictions or truth_index in matched_truth:
            continue
        matched_predictions.add(pred_index)
        matched_truth.add(truth_index)
        matched_ious.append(iou)
        matched_types[prediction_types[pred_index]].append(iou)
    true_positive = len(matched_ious)
    false_positive = len(detections) - true_positive
    false_negative = len(truth) - true_positive
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 1.0
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    per_type: dict[str, dict[str, float | int]] = {}
    for element_type in ("button", "input", "link"):
        type_tp = len(matched_types[element_type])
        type_fp = sum(kind == element_type for kind in prediction_types) - type_tp
        type_fn = sum(kind == element_type for kind in truth_types) - type_tp
        type_precision = type_tp / (type_tp + type_fp) if type_tp + type_fp else 1.0
        type_recall = type_tp / (type_tp + type_fn) if type_tp + type_fn else 1.0
        per_type[element_type] = {
            "true_positive": type_tp, "false_positive": type_fp, "false_negative": type_fn,
            "precision": type_precision, "recall": type_recall,
            "f1": 2 * type_precision * type_recall / (type_precision + type_recall)
            if type_precision + type_recall else 0.0,
            "mean_iou": sum(matched_types[element_type]) / type_tp if type_tp else 0.0,
        }
    return {
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "mean_iou": sum(matched_ious) / len(matched_ious) if matched_ious else 0.0,
        "iou_threshold": iou_threshold,
        "per_type": per_type,
    }