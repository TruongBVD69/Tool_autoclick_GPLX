import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from config import Point, Rect  # noqa: E402
import screen_capture  # noqa: E402
from screen_capture import logical_point_to_virtual_image_point, region_to_virtual_image_crop_box  # noqa: E402


def test_region_to_virtual_image_crop_box_scales_logical_region_to_image_pixels():
    bounds = Rect(left=-2000, top=0, width=2000, height=1000)
    region = Rect(left=-1800, top=344, width=314, height=117)

    crop_box = region_to_virtual_image_crop_box(region, (2500, 1250), bounds)

    assert crop_box == (250, 430, 642, 576)


def test_logical_point_to_virtual_image_point_scales_negative_monitor_coordinates(monkeypatch):
    class FakeImage:
        width = 4480
        height = 1440

    monkeypatch.setattr(screen_capture, "capture_virtual_screen_pil", lambda: FakeImage())
    bounds = Rect(left=-1280, top=0, width=3490, height=1080)

    point = logical_point_to_virtual_image_point(Point(x=-1585, y=285), bounds)

    assert point.x == -2035
    assert point.y == 380
