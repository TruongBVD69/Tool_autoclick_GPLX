import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from timer_reader import (  # noqa: E402
    TimerReadError,
    OcrCandidate,
    detect_timer_circles,
    image_difference_score,
    extract_digit_focus_regions,
    parse_ocr_digit,
    crop_digit_candidates,
    preprocess_timer_image,
    read_timer,
    segment_digit_crops_from_raw,
    _ocr_segment_quick_from_raw,
    _read_segment_with_opencv,
    _select_ocr_candidate,
    split_timer_circles,
    validate_timer_values,
)


def test_preprocess_timer_image_returns_binary_larger_image():
    image = np.full((60, 180, 3), 255, dtype=np.uint8)
    cv2.putText(image, "0", (20, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    cv2.putText(image, "12", (78, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    cv2.putText(image, "5", (145, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)

    result = preprocess_timer_image(image)

    assert result.shape == (180, 540)
    assert set(np.unique(result)).issubset({0, 255})


def test_split_timer_circles_returns_three_segments():
    image = np.zeros((90, 300), dtype=np.uint8)

    segments = split_timer_circles(image)

    assert len(segments) == 3
    assert all(segment.size > 0 for segment in segments)
    assert all(segment.shape[1] > 0 for segment in segments)


def test_detect_timer_circles_from_full_page_fixture_if_available():
    fixture = Path(r"C:\Users\truon\AppData\Local\Temp\codex-clipboard-2c4d7e73-583d-4650-a81c-5777e575e46a.png")
    if not fixture.exists():
        pytest.skip("full page fixture is not available")

    image = cv2.imread(str(fixture))
    circles = detect_timer_circles(image)

    assert len(circles) == 3
    assert [circle.x for circle in circles] == sorted(circle.x for circle in circles)


def test_crop_digit_candidates_returns_multiple_centered_crops():
    image = np.zeros((120, 200), dtype=np.uint8)

    candidates = crop_digit_candidates(image)

    assert len(candidates) == 3
    assert all(candidate.size > 0 for candidate in candidates)
    assert all(candidate.shape[0] < image.shape[0] for candidate in candidates)


def test_extract_digit_focus_regions_returns_inner_region():
    image = np.full((120, 160), 255, dtype=np.uint8)
    cv2.rectangle(image, (10, 10), (150, 110), 0, 2)
    cv2.putText(image, "11", (45, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.7, 0, 3)
    cv2.putText(image, "Phut", (45, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 0, 1)

    regions = extract_digit_focus_regions(image)

    assert len(regions) == 1
    assert regions[0].shape[0] < image.shape[0]
    assert regions[0].shape[1] < image.shape[1]


def test_segment_digit_crops_from_raw_returns_threshold_and_color_candidates():
    image = np.zeros((120, 300, 3), dtype=np.uint8)

    crops = segment_digit_crops_from_raw(image, 1)

    assert len(crops) == 4
    assert all(crop.size > 0 for crop in crops)


def test_read_segment_with_opencv_reads_blue_digits():
    image = np.full((120, 160, 3), 245, dtype=np.uint8)
    cv2.putText(image, "44", (45, 58), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (210, 80, 0), 2, cv2.LINE_AA)

    value, raw = _read_segment_with_opencv(image, 2)

    assert value == 44
    assert "opencv" in raw


def test_select_ocr_candidate_prefers_value_near_expected_timer_component():
    candidates = [
        OcrCandidate(value=14, raw="14", digit_count=2, crop_index=0, config_index=0),
        OcrCandidate(value=4, raw="4", digit_count=1, crop_index=1, config_index=0),
        OcrCandidate(value=44, raw="44", digit_count=2, crop_index=3, config_index=0),
    ]

    selected = _select_ocr_candidate(candidates, expected_value=44)

    assert selected is not None
    assert selected.value == 44


def test_select_ocr_candidate_uses_vote_without_expected_value():
    candidates = [
        OcrCandidate(value=9, raw="9", digit_count=1, crop_index=3, config_index=0),
        OcrCandidate(value=0, raw="0", digit_count=1, crop_index=0, config_index=0),
        OcrCandidate(value=0, raw="0", digit_count=1, crop_index=1, config_index=1),
        OcrCandidate(value=0, raw="0", digit_count=1, crop_index=2, config_index=2),
    ]

    selected = _select_ocr_candidate(candidates)

    assert selected is not None
    assert selected.value == 0


def test_select_ocr_candidate_breaks_vote_tie_with_tighter_crop():
    candidates = [
        OcrCandidate(value=57, raw="57", digit_count=2, crop_index=0, config_index=0),
        OcrCandidate(value=57, raw="57", digit_count=2, crop_index=0, config_index=1),
        OcrCandidate(value=57, raw="57", digit_count=2, crop_index=0, config_index=2),
        OcrCandidate(value=27, raw="27", digit_count=2, crop_index=2, config_index=0),
        OcrCandidate(value=27, raw="27", digit_count=2, crop_index=2, config_index=1),
        OcrCandidate(value=27, raw="27", digit_count=2, crop_index=2, config_index=2),
    ]

    selected = _select_ocr_candidate(candidates)

    assert selected is not None
    assert selected.value == 27


def test_quick_ocr_returns_none_for_empty_segment(monkeypatch):
    import timer_reader

    monkeypatch.setattr(timer_reader.pytesseract, "image_to_string", lambda *_args, **_kwargs: "")
    image = np.zeros((120, 160, 3), dtype=np.uint8)

    value, _raw = _ocr_segment_quick_from_raw(image, 0, "0123456789", expected_value=0)

    assert value is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        (" 05\n", 5),
        ("O", 0),
        ("abc 12", 12),
        ("", None),
    ],
)
def test_parse_ocr_digit(text, expected):
    assert parse_ocr_digit(text) == expected


def test_validate_timer_values_accepts_valid_timer():
    value = validate_timer_values([0, 0, 0])

    assert value.is_zero
    assert str(value) == "0 giờ, 0 phút, 0 giây"


@pytest.mark.parametrize(
    "values",
    [
        [None, 0, 0],
        [0, 60, 0],
        [0, 0, 60],
        [-1, 0, 0],
        [1, 2],
    ],
)
def test_validate_timer_values_rejects_invalid_values(values):
    with pytest.raises(TimerReadError):
        validate_timer_values(values)


def test_image_difference_score_detects_changed_image():
    left = np.zeros((20, 20, 3), dtype=np.uint8)
    right = left.copy()
    right[:, :] = 255

    assert image_difference_score(left, right) > 100
    assert image_difference_score(left, left.copy()) == 0
