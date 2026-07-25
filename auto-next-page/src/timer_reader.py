from __future__ import annotations

import re
from functools import lru_cache
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytesseract


@dataclass(frozen=True)
class TimerValue:
    hours: int
    minutes: int
    seconds: int

    @property
    def is_zero(self) -> bool:
        return self.hours == 0 and self.minutes == 0 and self.seconds == 0

    def __str__(self) -> str:
        return f"{self.hours} giờ, {self.minutes} phút, {self.seconds} giây"


class TimerReadError(RuntimeError):
    pass


@dataclass(frozen=True)
class OcrCandidate:
    value: int
    raw: str
    digit_count: int
    crop_index: int
    config_index: int


@dataclass(frozen=True)
class TemplateCandidate:
    digit: int
    score: float


@dataclass(frozen=True)
class TimerCircle:
    x: int
    y: int
    radius: int


def preprocess_timer_image(image: np.ndarray) -> np.ndarray:
    if image is None or image.size == 0:
        raise ValueError("image is empty")

    if image.ndim == 2:
        bgr = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    else:
        bgr = image.copy()

    # The timer digits are blue on a gray circle. Isolating blue keeps the
    # circle border and labels from overwhelming Tesseract.
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    blue_mask = cv2.inRange(hsv, np.array([85, 45, 40]), np.array([135, 255, 255]))
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    contrast = cv2.subtract(cv2.GaussianBlur(gray, (0, 0), 9), gray)
    contrast_mask = cv2.threshold(contrast, 18, 255, cv2.THRESH_BINARY)[1]
    mask = cv2.bitwise_or(blue_mask, contrast_mask)

    scale = 3
    resized = cv2.resize(mask, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    kernel = np.ones((2, 2), np.uint8)
    cleaned = cv2.morphologyEx(resized, cv2.MORPH_OPEN, kernel)
    cleaned = cv2.dilate(cleaned, kernel, iterations=1)
    _, binary = cv2.threshold(cleaned, 127, 255, cv2.THRESH_BINARY)
    return cv2.bitwise_not(binary)


def detect_timer_circles(image: np.ndarray) -> list[TimerCircle]:
    if image is None or image.size == 0:
        return []

    source = image
    detect_scale = 1.0
    if image.shape[1] > 1000:
        detect_scale = 900.0 / image.shape[1]
        source = cv2.resize(
            image,
            (900, max(1, int(round(image.shape[0] * detect_scale)))),
            interpolation=cv2.INTER_AREA,
        )

    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY) if source.ndim == 3 else source
    blurred = cv2.medianBlur(gray, 5)
    min_dimension = min(gray.shape[:2])
    min_radius = max(10, int(min_dimension * 0.03))
    if image.shape[1] > 1000:
        max_radius = max(min_radius + 4, int(min_dimension * 0.13))
    else:
        max_radius = max(min_radius + 4, min(180, int(min_dimension * 0.45)))
    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(30, min_radius),
        param1=80,
        param2=24,
        minRadius=min_radius,
        maxRadius=max_radius,
    )
    if circles is None:
        return []

    detected = [
        TimerCircle(
            x=int(round(x / detect_scale)),
            y=int(round(y / detect_scale)),
            radius=int(round(radius / detect_scale)),
        )
        for x, y, radius in circles[0]
    ]
    if len(detected) < 3:
        return []

    best_group: list[TimerCircle] | None = None
    best_score: float | None = None
    for i in range(len(detected)):
        for j in range(i + 1, len(detected)):
            for k in range(j + 1, len(detected)):
                group = sorted([detected[i], detected[j], detected[k]], key=lambda item: item.x)
                ys = np.array([item.y for item in group], dtype=float)
                radii = np.array([item.radius for item in group], dtype=float)
                d1 = group[1].x - group[0].x
                d2 = group[2].x - group[1].x
                mean_x = float(np.mean([item.x for item in group]))
                mean_y = float(np.mean([item.y for item in group]))
                if not (image.shape[1] * 0.25 <= mean_x <= image.shape[1] * 0.85):
                    continue
                if not (image.shape[0] * 0.20 <= mean_y <= image.shape[0] * 0.90):
                    continue
                if d1 <= 0 or d2 <= 0:
                    continue
                avg_radius = float(np.mean(radii))
                if d1 < avg_radius * 1.2 or d2 < avg_radius * 1.2:
                    continue
                y_spread = float(np.std(ys))
                radius_spread = float(np.std(radii))
                spacing_spread = abs(d1 - d2)
                center_penalty = abs(mean_x - image.shape[1] / 2) * 0.08
                score = y_spread * 4 + radius_spread * 3 + spacing_spread + center_penalty
                if best_score is None or score < best_score:
                    best_score = score
                    best_group = group

    return best_group or []


def _scale_circles(
    circles: list[TimerCircle],
    *,
    scale_x: float,
    scale_y: float,
) -> list[TimerCircle]:
    radius_scale = (scale_x + scale_y) / 2
    return [
        TimerCircle(
            x=int(round(circle.x * scale_x)),
            y=int(round(circle.y * scale_y)),
            radius=int(round(circle.radius * radius_scale)),
        )
        for circle in circles
    ]


def split_timer_circles(image: np.ndarray, circles: list[TimerCircle] | None = None) -> list[np.ndarray]:
    height, width = image.shape[:2]
    if width < 3:
        raise ValueError("timer image is too narrow")

    if circles:
        segments = []
        for circle in sorted(circles, key=lambda item: item.x)[:3]:
            pad = int(circle.radius * 1.18)
            left = max(0, circle.x - pad)
            right = min(width, circle.x + pad)
            top = max(0, circle.y - pad)
            bottom = min(height, circle.y + pad)
            segment = image[top:bottom, left:right]
            if segment.size > 0:
                segments.append(segment)
        if len(segments) == 3:
            return segments

    segment_width = width // 3
    segments: list[np.ndarray] = []
    for index in range(3):
        left = index * segment_width
        right = width if index == 2 else (index + 1) * segment_width
        segment = image[:, left:right]
        segments.append(segment)
    return segments


def _crop_by_ratios(
    image: np.ndarray,
    left_ratio: float,
    right_ratio: float,
    top_ratio: float,
    bottom_ratio: float,
) -> np.ndarray:
    height, width = image.shape[:2]
    left = int(width * left_ratio)
    right = int(width * right_ratio)
    top = int(height * top_ratio)
    bottom = int(height * bottom_ratio)
    return image[top:bottom, left:right]


def _threshold_for_ocr(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    enlarged = cv2.resize(gray, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    blurred = cv2.GaussianBlur(enlarged, (3, 3), 0)
    _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def segment_digit_crops_from_raw(segment: np.ndarray, index: int) -> list[np.ndarray]:
    # Ratios are intentionally field-specific for this UI: the hour is one
    # digit often, minutes are centered, seconds need a wider crop for two digits.
    ratio_sets = [
        [(0.25, 0.75, 0.25, 0.57), (0.20, 0.80, 0.20, 0.60)],
        [(0.25, 0.75, 0.25, 0.55), (0.20, 0.80, 0.20, 0.60)],
        [(0.15, 0.85, 0.18, 0.58), (0.20, 0.80, 0.20, 0.60)],
    ]
    crops: list[np.ndarray] = []
    for ratios in ratio_sets[index]:
        crop = _crop_by_ratios(segment, *ratios)
        if crop.size == 0:
            continue
        crops.append(_threshold_for_ocr(crop))
        crops.append(crop)
    return crops


def _blue_digit_mask(image: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([85, 35, 35]), np.array([135, 255, 255]))
    kernel = np.ones((2, 2), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.dilate(mask, kernel, iterations=1)
    return mask


def _normalize_digit_mask(mask: np.ndarray, size: tuple[int, int] = (32, 48)) -> np.ndarray | None:
    points = cv2.findNonZero(mask)
    if points is None:
        return None
    x, y, width, height = cv2.boundingRect(points)
    if width <= 0 or height <= 0:
        return None
    roi = mask[y : y + height, x : x + width]
    canvas_width, canvas_height = size
    scale = min((canvas_width - 6) / width, (canvas_height - 6) / height)
    scaled_width = max(1, int(round(width * scale)))
    scaled_height = max(1, int(round(height * scale)))
    resized = cv2.resize(roi, (scaled_width, scaled_height), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((canvas_height, canvas_width), dtype=np.uint8)
    offset_x = (canvas_width - scaled_width) // 2
    offset_y = (canvas_height - scaled_height) // 2
    canvas[offset_y : offset_y + scaled_height, offset_x : offset_x + scaled_width] = resized
    _, binary = cv2.threshold(canvas, 127, 255, cv2.THRESH_BINARY)
    return binary


@lru_cache(maxsize=1)
def _digit_templates() -> tuple[tuple[int, np.ndarray], ...]:
    templates: list[tuple[int, np.ndarray]] = []
    for digit in range(10):
        for font_scale in (1.35, 1.55, 1.75, 1.95, 2.15):
            for thickness in (2, 3, 4, 5):
                image = np.zeros((90, 70), dtype=np.uint8)
                text = str(digit)
                (text_width, text_height), _ = cv2.getTextSize(
                    text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness
                )
                x = max(0, (70 - text_width) // 2)
                y = max(text_height + 2, (90 + text_height) // 2)
                cv2.putText(
                    image,
                    text,
                    (x, y),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    255,
                    thickness,
                    cv2.LINE_AA,
                )
                normalized = _normalize_digit_mask(image)
                if normalized is not None:
                    templates.append((digit, normalized))
    return tuple(templates)


def _match_template_digit(mask: np.ndarray) -> TemplateCandidate | None:
    normalized = _normalize_digit_mask(mask)
    if normalized is None:
        return None
    best: TemplateCandidate | None = None
    for digit, template in _digit_templates():
        score = float(np.mean(cv2.absdiff(normalized, template)) / 255.0)
        if best is None or score < best.score:
            best = TemplateCandidate(digit=digit, score=score)
    return best


def _read_segment_with_opencv(segment: np.ndarray, index: int) -> tuple[int | None, str]:
    crop = segment_digit_crops_from_raw(segment, index)[1]
    mask = _blue_digit_mask(crop)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    components: list[tuple[int, int, int, int, int]] = []
    for label in range(1, num_labels):
        x, y, width, height, area = stats[label]
        if area < 12 or height < 8:
            continue
        if y > mask.shape[0] * 0.75:
            continue
        components.append((x, y, width, height, area))

    components.sort(key=lambda item: item[0])
    digits: list[str] = []
    scores: list[float] = []
    component_masks: list[np.ndarray] = []
    for x, y, width, height, _area in components:
        component_mask = mask[y : y + height, x : x + width]
        if index in {1, 2} and width > height * 0.8:
            midpoint = width // 2
            component_masks.extend([component_mask[:, :midpoint], component_mask[:, midpoint:]])
        else:
            component_masks.append(component_mask)

    for component_mask in component_masks:
        matched = _match_template_digit(component_mask)
        if matched is None or matched.score > 0.48:
            continue
        digits.append(str(matched.digit))
        scores.append(matched.score)

    if not digits:
        return None, "opencv=no-components"
    value = int("".join(digits))
    max_value = [99, 59, 59][index]
    if value > max_value:
        return None, f"opencv={value} invalid scores={scores}"
    score_text = ",".join(f"{score:.2f}" for score in scores)
    return value, f"opencv={value} scores=[{score_text}]"


def crop_digit_candidates(segment: np.ndarray) -> list[np.ndarray]:
    height, width = segment.shape[:2]
    candidates = []
    for left_ratio, right_ratio, top_ratio, bottom_ratio in [
        (0.20, 0.80, 0.18, 0.68),
        (0.26, 0.74, 0.22, 0.62),
        (0.30, 0.70, 0.20, 0.58),
    ]:
        left = int(width * left_ratio)
        right = int(width * right_ratio)
        top = int(height * top_ratio)
        bottom = int(height * bottom_ratio)
        crop = segment[top:bottom, left:right]
        if crop.size > 0:
            candidates.append(crop)
    return candidates


def extract_digit_focus_regions(segment: np.ndarray) -> list[np.ndarray]:
    height, width = segment.shape[:2]
    foreground = cv2.bitwise_not(segment)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, connectivity=8)

    boxes: list[tuple[int, int, int, int]] = []
    for label in range(1, num_labels):
        x, y, w, h, area = stats[label]
        if area < 20:
            continue
        if x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1:
            continue
        if y > int(height * 0.7):
            continue
        if h > int(height * 0.7):
            continue
        if w > int(width * 0.9):
            continue
        boxes.append((x, y, w, h))

    if not boxes:
        return []

    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[0] + box[2] for box in boxes)
    bottom = max(box[1] + box[3] for box in boxes)

    pad_x = max(2, int(width * 0.04))
    pad_y = max(2, int(height * 0.04))
    left = max(0, left - pad_x)
    top = max(0, top - pad_y)
    right = min(width, right + pad_x)
    bottom = min(height, bottom + pad_y)

    region = segment[top:bottom, left:right]
    if region.size == 0:
        return []

    return [region]


def parse_ocr_digit(text: str) -> int | None:
    normalized = text.strip().replace("O", "0").replace("o", "0")
    matches = re.findall(r"\d+", normalized)
    if not matches:
        return None
    value = int(max(matches, key=len))
    return value


def validate_timer_values(values: list[int | None]) -> TimerValue:
    if len(values) != 3:
        raise TimerReadError("OCR must return exactly 3 values")
    if any(value is None for value in values):
        raise TimerReadError(f"OCR returned missing value(s): {values}")

    hours, minutes, seconds = [int(value) for value in values]
    if not (0 <= hours <= 99):
        raise TimerReadError(f"Invalid hour value: {hours}")
    if not (0 <= minutes <= 59):
        raise TimerReadError(f"Invalid minute value: {minutes}")
    if not (0 <= seconds <= 59):
        raise TimerReadError(f"Invalid second value: {seconds}")
    return TimerValue(hours=hours, minutes=minutes, seconds=seconds)


def _ocr_single_digit_region(image: np.ndarray, whitelist: str) -> tuple[int | None, str]:
    configs = [
        f"--psm 10 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
        f"--psm 8 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
        f"--psm 7 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
    ]
    raw_outputs = []
    candidates = [image, *extract_digit_focus_regions(image), *crop_digit_candidates(image)]
    for candidate in candidates:
        for config in configs:
            raw = pytesseract.image_to_string(candidate, config=config)
            raw_outputs.append(raw)
            value = parse_ocr_digit(raw)
            if value is not None:
                return value, raw
    return None, " | ".join(raw_outputs)


def _ocr_segment_candidates_from_raw(segment: np.ndarray, index: int, whitelist: str) -> list[OcrCandidate]:
    configs = [
        f"--psm 7 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
        f"--psm 10 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
        f"--psm 8 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
    ]
    max_values = [99, 59, 59]
    candidates: list[OcrCandidate] = []
    for crop_index, crop in enumerate(segment_digit_crops_from_raw(segment, index)):
        for config_index, config in enumerate(configs):
            raw = pytesseract.image_to_string(crop, config=config)
            value = parse_ocr_digit(raw)
            if value is not None and 0 <= value <= max_values[index]:
                digit_count = len(str(value))
                candidates.append(
                    OcrCandidate(
                        value=value,
                        raw=raw,
                        digit_count=digit_count,
                        crop_index=crop_index,
                        config_index=config_index,
                    )
                )
    return candidates


def _select_ocr_candidate(
    candidates: list[OcrCandidate],
    *,
    expected_value: int | None = None,
) -> OcrCandidate | None:
    if not candidates:
        return None
    if expected_value is not None:
        return min(
            candidates,
            key=lambda item: (
                abs(item.value - expected_value),
                -item.digit_count,
                item.config_index,
                -item.crop_index,
            ),
        )
    scores: dict[int, float] = {}
    representatives: dict[int, OcrCandidate] = {}
    for item in candidates:
        # Prefer values seen repeatedly across crops/configs. This is more stable
        # than taking the first OCR result because Tesseract often returns a
        # plausible but wrong single candidate such as 9 for a 0.
        weight = 10.0
        weight += min(item.digit_count, 2) * 1.5
        weight += max(0, 3 - item.config_index) * 0.75
        if item.crop_index in {0, 1, 2, 3}:
            weight += 1.0
        scores[item.value] = scores.get(item.value, 0.0) + weight
        current = representatives.get(item.value)
        if current is None or (item.digit_count, -item.config_index, item.crop_index) > (
            current.digit_count,
            -current.config_index,
            current.crop_index,
        ):
            representatives[item.value] = item

    selected_value = max(
        scores,
        key=lambda value: (
            scores[value],
            representatives[value].crop_index,
            representatives[value].digit_count,
        ),
    )
    return representatives[selected_value]


def _ocr_segment_from_raw(
    segment: np.ndarray,
    index: int,
    whitelist: str,
    expected_value: int | None = None,
) -> tuple[int | None, str]:
    candidates = _ocr_segment_candidates_from_raw(segment, index, whitelist)
    selected = _select_ocr_candidate(candidates, expected_value=expected_value)
    if selected is None:
        return None, ""
    raw_summary = ",".join(str(candidate.value) for candidate in candidates)
    return selected.value, f"{selected.raw.strip()} candidates=[{raw_summary}]"


def _ocr_segment_quick_from_raw(
    segment: np.ndarray,
    index: int,
    whitelist: str,
    expected_value: int | None,
) -> tuple[int | None, str]:
    crops = segment_digit_crops_from_raw(segment, index)
    crop_order = {
        0: [3, 2, 1, 0],
        1: [3, 2, 1, 0],
        2: [2, 3, 1, 0],
    }[index]
    configs = [
        f"--psm 7 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
        f"--psm 10 --oem 3 -c tessedit_char_whitelist={whitelist} -c classify_bln_numeric_mode=1",
    ]
    max_values = [99, 59, 59]
    candidates: list[OcrCandidate] = []
    for crop_index in crop_order:
        if crop_index >= len(crops):
            continue
        for config_index, config in enumerate(configs):
            raw = pytesseract.image_to_string(crops[crop_index], config=config)
            value = parse_ocr_digit(raw)
            if value is None or value > max_values[index]:
                continue
            candidate = OcrCandidate(
                value=value,
                raw=raw,
                digit_count=len(str(value)),
                crop_index=crop_index,
                config_index=config_index,
            )
            candidates.append(candidate)
            if expected_value is not None and abs(value - expected_value) <= 1:
                return value, f"{raw.strip()} quick"

    selected = _select_ocr_candidate(candidates, expected_value=expected_value)
    if selected is None:
        return None, ""
    return selected.value, f"{selected.raw.strip()} quick-candidates={[candidate.value for candidate in candidates]}"


def read_timer(
    image: np.ndarray,
    *,
    whitelist: str = "0123456789",
    debug_dir: Path | None = None,
    save_debug: bool = False,
    expected: TimerValue | None = None,
    backend: str = "hybrid",
) -> TimerValue:
    preprocessed = preprocess_timer_image(image)
    raw_circles = detect_timer_circles(image)
    scale_x = preprocessed.shape[1] / image.shape[1]
    scale_y = preprocessed.shape[0] / image.shape[0]
    preprocessed_circles = _scale_circles(raw_circles, scale_x=scale_x, scale_y=scale_y)
    segments = split_timer_circles(preprocessed, preprocessed_circles)
    raw_segments = split_timer_circles(image, raw_circles)

    values: list[int | None] = []
    raw_outputs: list[str] = []
    for index, segment in enumerate(segments):
        expected_value = None
        if expected is not None:
            expected_value = [expected.hours, expected.minutes, expected.seconds][index]
        value: int | None = None
        raw = ""
        if expected_value is not None and backend in {"hybrid", "tesseract"}:
            value, raw = _ocr_segment_quick_from_raw(raw_segments[index], index, whitelist, expected_value)
        if value is None and backend in {"hybrid", "tesseract"}:
            value, raw = _ocr_segment_from_raw(raw_segments[index], index, whitelist, expected_value)
        if value is None and backend in {"hybrid", "opencv"}:
            value, raw = _read_segment_with_opencv(raw_segments[index], index)
        if value is None and backend in {"hybrid", "tesseract"}:
            value, raw = _ocr_single_digit_region(segment, whitelist)
        values.append(value)
        raw_outputs.append(raw)

    if save_debug and debug_dir is not None:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        debug_dir.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(debug_dir / f"{timestamp}-timer-preprocessed.png"), preprocessed)
        for index, segment in enumerate(segments):
            cv2.imwrite(str(debug_dir / f"{timestamp}-segment-{index}.png"), segment)
            cv2.imwrite(str(debug_dir / f"{timestamp}-raw-segment-{index}.png"), raw_segments[index])

    try:
        return validate_timer_values(values)
    except TimerReadError as exc:
        raw_display = [raw.strip() for raw in raw_outputs]
        raise TimerReadError(f"{exc}; raw OCR={raw_display}") from exc


def image_difference_score(left: np.ndarray, right: np.ndarray) -> float:
    if left.shape != right.shape:
        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    left_gray = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY) if left.ndim == 3 else left
    right_gray = cv2.cvtColor(right, cv2.COLOR_BGR2GRAY) if right.ndim == 3 else right
    diff = cv2.absdiff(left_gray, right_gray)
    return float(np.mean(diff))
