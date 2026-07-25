from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pyautogui

from config import AppConfig, ClickTarget, Point, Rect, save_config
from screen_capture import capture_region, enable_windows_dpi_awareness, save_image


def _wait_for_mouse_position(prompt: str) -> Point:
    input(prompt)
    position = pyautogui.position()
    return Point(x=int(position.x), y=int(position.y))


def run_calibration(config_path: Path, *, logs_dir: Path) -> AppConfig:
    enable_windows_dpi_awareness()
    print("=== Hieu chinh auto-next-page ===")
    print("Dat trinh duyet o trang hoc co bo dem 3 vong tron hien thi ro.")
    print("Moi buoc: di chuyen chuot den vi tri yeu cau roi nhan Enter trong terminal.")

    top_left = _wait_for_mouse_position("1) Dat chuot tai goc tren-trai cua vung 3 vong tron, nhan Enter...")
    bottom_right = _wait_for_mouse_position("2) Dat chuot tai goc duoi-phai cua vung 3 vong tron, nhan Enter...")
    timer_region = Rect(
        left=min(top_left.x, bottom_right.x),
        top=min(top_left.y, bottom_right.y),
        width=abs(bottom_right.x - top_left.x),
        height=abs(bottom_right.y - top_left.y),
    )
    timer_region.validate("timer_region")

    next_button = _wait_for_mouse_position("3) Dat chuot vao tam nut 'Trang sau', nhan Enter...")

    page_region_answer = input(
        "Dung cung vung bo dem de xac nhan doi trang? [Y/n] "
    ).strip().lower()
    page_change_region = timer_region
    if page_region_answer == "n":
        page_top_left = _wait_for_mouse_position(
            "4) Dat chuot tai goc tren-trai vung doi thay sau khi chuyen trang, nhan Enter..."
        )
        page_bottom_right = _wait_for_mouse_position(
            "5) Dat chuot tai goc duoi-phai vung doi thay sau khi chuyen trang, nhan Enter..."
        )
        page_change_region = Rect(
            left=min(page_top_left.x, page_bottom_right.x),
            top=min(page_top_left.y, page_bottom_right.y),
            width=abs(page_bottom_right.x - page_top_left.x),
            height=abs(page_bottom_right.y - page_top_left.y),
        )

    config = AppConfig(
        timer_region=timer_region,
        next_button=next_button,
        auto_click_buttons=[
            ClickTarget(name="Trang sau", point=next_button, order=1, trigger="timer_zero")
        ],
        page_change_region=page_change_region,
        metadata={"calibrated_at": datetime.now().isoformat(timespec="seconds")},
    )
    save_config(config, config_path)

    preview = capture_region(timer_region)
    preview_path = logs_dir / "calibration-timer-region.png"
    save_image(preview_path, preview)

    print(f"Da luu cau hinh: {config_path}")
    print(f"Da luu anh xem lai vung bo dem: {preview_path}")
    return config
