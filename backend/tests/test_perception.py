import cv2
import numpy as np

from backend.app.perception import PerceptionEngine


def test_opencv_detects_button_like_regions_without_ocr_dependency():
    image = np.full((300, 600, 3), 255, dtype=np.uint8)
    cv2.rectangle(image, (40, 60), (260, 110), (20, 20, 20), 2)
    cv2.putText(image, "SUBMIT", (75, 95), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    engine = PerceptionEngine("opencv")

    elements, lines, contours = engine.perceive(image)

    assert contours
    assert all(width >= 30 and height >= 14 for _, _, width, height in contours)
    assert lines == []
    assert elements == []


def test_safe_fallback_returns_empty_ocr_and_valid_contour_data():
    image = np.full((120, 320, 3), 245, dtype=np.uint8)
    cv2.rectangle(image, (30, 40), (180, 80), (0, 0, 0), 2)
    engine = PerceptionEngine("unknown-backend")

    elements, lines, contours = engine.perceive(image)

    assert elements == []
    assert lines == []
    assert isinstance(contours, list)