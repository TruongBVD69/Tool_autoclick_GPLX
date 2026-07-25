import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from config import load_config, Rect  # noqa: E402
from controller import AutoNextController  # noqa: E402
from config import AppConfig, Point  # noqa: E402
from timer_reader import TimerValue  # noqa: E402


def test_rect_validate_accepts_negative_origin_for_multi_monitor_layouts():
    Rect(left=-1280, top=100, width=300, height=120).validate("timer_region")
    Rect(left=100, top=-720, width=300, height=120).validate("timer_region")


@pytest.mark.parametrize(
    "rect",
    [
        Rect(left=0, top=0, width=0, height=120),
        Rect(left=0, top=0, width=300, height=0),
        Rect(left=0, top=0, width=-1, height=120),
    ],
)
def test_rect_validate_rejects_non_positive_size(rect):
    with pytest.raises(ValueError):
        rect.validate("timer_region")


def test_config_rejects_unknown_ocr_backend():
    config = AppConfig(timer_region=Rect(left=0, top=0, width=10, height=10), ocr_backend="unknown")

    with pytest.raises(ValueError):
        config.validate()


def test_load_config_defaults_enable_log(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"timer_region": {"left": 0, "top": 0, "width": 100, "height": 80}}),
        encoding="utf-8",
    )

    config = load_config(path)

    assert config.enable_log is True


def test_load_config_migrates_legacy_next_button(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "timer_region": {"left": -100, "top": 10, "width": 300, "height": 120},
                "next_button": {"x": 500, "y": 600},
            }
        ),
        encoding="utf-8",
    )

    config = load_config(path)

    assert len(config.auto_click_buttons) == 1
    assert config.auto_click_buttons[0].name == "Trang sau"
    assert config.auto_click_buttons[0].point.x == 500
    assert config.auto_click_buttons[0].trigger == "timer_zero"


def test_timer_accepts_only_plausible_countdown_transitions(tmp_path):
    config = AppConfig(timer_region=Rect(left=0, top=0, width=10, height=10), next_button=Point(x=1, y=1))
    controller = AutoNextController(config, logs_dir=tmp_path)

    assert controller._accept_timer_value(TimerValue(2, 2, 49)) is False
    controller._initial_timer_reads[0] = (controller._initial_timer_reads[0][0], controller._initial_timer_reads[0][1] - 1)
    assert controller._accept_timer_value(TimerValue(2, 2, 48)) is False
    controller._initial_timer_reads[0] = (controller._initial_timer_reads[0][0], controller._initial_timer_reads[0][1] - 2)
    controller._initial_timer_reads[1] = (controller._initial_timer_reads[1][0], controller._initial_timer_reads[1][1] - 1)
    assert controller._accept_timer_value(TimerValue(2, 2, 47)) is True
    assert controller._accept_timer_value(TimerValue(2, 2, 48)) is False
    assert controller._accept_timer_value(TimerValue(2, 2, 2)) is False
    assert controller._accept_timer_value(TimerValue(2, 2, 46)) is True
    assert controller._accept_timer_value(TimerValue(2, 3, 10)) is False
