"""On-device OCR and OpenCV contour-based screen element extraction."""

from __future__ import annotations

import importlib.util
import re
from dataclasses import dataclass

import cv2
import numpy as np

from .models import UIElement


@dataclass(frozen=True)
class OCRLine:
    text: str
    confidence: float
    x: int
    y: int
    width: int
    height: int


class PerceptionEngine:
    """OCR backend is loaded lazily; screenshots remain local to this process."""

    def __init__(self, backend: str = "rapidocr") -> None:
        self.backend = backend
        self._ocr: object | None = None

    def _read_ocr(self, image: np.ndarray) -> list[OCRLine]:
        if self.backend == "rapidocr":
            try:
                if self._ocr is None:
                    try:
                        from rapidocr_onnxruntime import RapidOCR
                    except ImportError:
                        from rapidocr import RapidOCR

                    self._ocr = RapidOCR()
                result = self._ocr(image)  # type: ignore[operator]
                if isinstance(result, tuple):
                    result = result[0]
                if hasattr(result, "txts"):
                    boxes, texts, scores = result.boxes, result.txts, result.scores
                    detections = zip(
                        boxes if boxes is not None else [],
                        texts if texts is not None else [],
                        scores if scores is not None else [],
                        strict=False,
                    )
                    return [self._line(box, text, score) for box, text, score in detections]
                return [self._line(item[0], item[1], item[2]) for item in (result or [])]
            except (ImportError, OSError, RuntimeError, TypeError, ValueError):
                self.backend = "opencv"
        if self.backend == "tesseract" and importlib.util.find_spec("pytesseract"):
            import pytesseract
            from pytesseract import Output

            data = pytesseract.image_to_data(image, output_type=Output.DICT)
            lines: list[OCRLine] = []
            for index, text in enumerate(data["text"]):
                text = text.strip()
                try:
                    confidence = float(data["conf"][index]) / 100
                except (TypeError, ValueError):
                    continue
                if text and confidence > 0:
                    lines.append(OCRLine(text, min(confidence, 1), data["left"][index], data["top"][index],
                                          max(1, data["width"][index]), max(1, data["height"][index])))
            return lines
        return []

    @staticmethod
    def _line(box: object, text: object, score: object) -> OCRLine:
        points = np.asarray(box, dtype=np.float32).reshape(-1, 2)
        x1, y1 = points.min(axis=0)
        x2, y2 = points.max(axis=0)
        return OCRLine(
            text=str(text), confidence=max(0.0, min(float(score), 1.0)),
            x=max(0, int(x1)), y=max(0, int(y1)),
            width=max(1, int(x2 - x1)), height=max(1, int(y2 - y1)),
        )

    @staticmethod
    def _contours(image: np.ndarray) -> list[tuple[int, int, int, int]]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 40, 130)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        height, width = gray.shape
        regions: list[tuple[int, int, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if 30 <= w <= width * 0.95 and 14 <= h <= height * 0.3 and w / max(h, 1) >= 1.25:
                if not any(abs(x - rx) < 4 and abs(y - ry) < 4 and abs(w - rw) < 8 and abs(h - rh) < 8
                           for rx, ry, rw, rh in regions):
                    regions.append((x, y, w, h))
        return regions

    @staticmethod
    def _role(text: str) -> str:
        lowered = text.lower()
        if re.search(r"password|passcode|one.?time|\botp\b", lowered):
            return "password" if "password" in lowered or "passcode" in lowered else "credential"
        if re.search(r"submit|search|continue|next|sign in|log in|register|save", lowered):
            return "button"
        if re.search(r"email|name|phone|address|query|message", lowered):
            return "textbox"
        return "text"

    def perceive(self, image: np.ndarray) -> tuple[list[UIElement], list[OCRLine], list[tuple[int, int, int, int]]]:
        lines = self._read_ocr(image)
        contours = self._contours(image)
        height, width = image.shape[:2]
        elements: list[UIElement] = []
        for index, line in enumerate(lines, start=1):
            containing = [box for box in contours if box[0] - 4 <= line.x <= box[0] + box[2]
                          and box[1] - 8 <= line.y <= box[1] + box[3]]
            x, y, w, h = min(containing, key=lambda box: box[2] * box[3]) if containing else (
                line.x, line.y, line.width, line.height
            )
            elements.append(UIElement(
                visual_id=f"visual_{index}", text=line.text, role=self._role(line.text), label=line.text,
                filled=False, confidence=line.confidence, x=max(0, x), y=max(0, y),
                width=max(1, min(w, width - x)), height=max(1, min(h, height - y)),
            ))
        return elements, lines, contours

    def perceive_detailed(self, image: np.ndarray) -> tuple[
        list[UIElement], list[OCRLine], list[tuple[int, int, int, int]], float, float
    ]:
        """Return typed visual candidates and separate OCR/detection timings."""
        import time

        from .perception_ui import OCRBox, detect_visual_elements

        started = time.perf_counter()
        lines = self._read_ocr(image)
        ocr_ms = (time.perf_counter() - started) * 1000
        boxes = [OCRBox(line.text, line.confidence, line.x, line.y, line.width, line.height) for line in lines]
        detection_started = time.perf_counter()
        elements = detect_visual_elements(image, boxes)
        contours = self._contours(image)
        detection_ms = (time.perf_counter() - detection_started) * 1000
        return elements, lines, contours, ocr_ms, detection_ms