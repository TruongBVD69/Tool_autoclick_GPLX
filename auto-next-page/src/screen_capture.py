from __future__ import annotations

import ctypes
import logging
from pathlib import Path

import cv2
import numpy as np
import pyautogui
from PIL import ImageGrab

from config import Rect
from config import Point


SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def enable_windows_dpi_awareness() -> None:
    """Use physical pixels where Windows allows it, improving scaling behavior."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def capture_region(region: Rect) -> np.ndarray:
    screenshot = pyautogui.screenshot(region=region.as_tuple())
    rgb = np.array(screenshot)
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if _should_retry_with_virtual_screen(region, image):
        return _capture_region_from_virtual_screen(region)
    return image


def capture_full_screen() -> np.ndarray:
    screenshot = pyautogui.screenshot()
    rgb = np.array(screenshot)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def save_image(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)


def _should_retry_with_virtual_screen(region: Rect, image: np.ndarray) -> bool:
    if region.left < 0 or region.top < 0:
        return True
    if image.size == 0:
        return True
    return float(np.mean(image)) < 1.0 and float(np.std(image)) < 1.0


def _virtual_screen_origin() -> tuple[int, int]:
    try:
        user32 = ctypes.windll.user32
        return (
            int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN)),
            int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN)),
        )
    except Exception:
        return 0, 0


def virtual_screen_bounds() -> Rect:
    try:
        user32 = ctypes.windll.user32
        return Rect(
            left=int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN)),
            top=int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN)),
            width=int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)),
            height=int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)),
        )
    except Exception:
        width, height = pyautogui.size()
        return Rect(left=0, top=0, width=int(width), height=int(height))


def capture_virtual_screen_pil():
    return ImageGrab.grab(all_screens=True)


def _capture_region_from_virtual_screen(region: Rect) -> np.ndarray:
    full = ImageGrab.grab(all_screens=True)
    bounds = virtual_screen_bounds()
    crop_box = region_to_virtual_image_crop_box(region, (full.width, full.height), bounds)
    logging.debug(
        "Virtual capture region=%s bounds=%s image_size=%s crop_box=%s",
        region,
        bounds,
        (full.width, full.height),
        crop_box,
    )
    cropped = full.crop(crop_box)
    rgb = np.array(cropped)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def region_to_virtual_image_crop_box(
    region: Rect,
    image_size: tuple[int, int],
    bounds: Rect | None = None,
) -> tuple[int, int, int, int]:
    bounds = bounds or virtual_screen_bounds()
    image_width, image_height = image_size
    scale_x = image_width / bounds.width
    scale_y = image_height / bounds.height
    left = int(round((region.left - bounds.left) * scale_x))
    top = int(round((region.top - bounds.top) * scale_y))
    right = int(round((region.left - bounds.left + region.width) * scale_x))
    bottom = int(round((region.top - bounds.top + region.height) * scale_y))
    return left, top, right, bottom


def logical_point_to_virtual_image_point(point: Point, bounds: Rect | None = None) -> Point:
    bounds = bounds or virtual_screen_bounds()
    image = capture_virtual_screen_pil()
    scale_x = image.width / bounds.width
    scale_y = image.height / bounds.height
    return Point(
        x=int(round(point.x * scale_x)),
        y=int(round(point.y * scale_y)),
    )
