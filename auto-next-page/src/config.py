from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from runtime_paths import settings_root


DEFAULT_CONFIG_PATH = settings_root() / "config.json"


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.width, self.height

    def validate(self, name: str) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"{name} must have positive width and height")


@dataclass(frozen=True)
class Point:
    x: int
    y: int


@dataclass
class ClickTarget:
    name: str
    point: Point
    order: int = 1
    trigger: str = "timer_zero"
    enabled: bool = True
    delay_after_seconds: float = 0.2

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("click target name must not be empty")
        if self.order < 1:
            raise ValueError(f"click target '{self.name}' order must be at least 1")
        if self.trigger not in {"timer_zero", "periodic"}:
            raise ValueError(f"click target '{self.name}' has unsupported trigger: {self.trigger}")
        if self.delay_after_seconds < 0:
            raise ValueError(f"click target '{self.name}' delay_after_seconds must not be negative")


@dataclass
class AppConfig:
    timer_region: Rect
    auto_click_buttons: list[ClickTarget] = field(default_factory=list)
    next_button: Point | None = None
    page_change_region: Rect | None = None
    tesseract_cmd: str | None = None
    min_consecutive_zero_reads: int = 2
    poll_interval_seconds: float = 1.0
    click_lock_seconds: float = 5.0
    page_change_timeout_seconds: float = 20.0
    page_change_threshold: float = 7.5
    ocr_digit_whitelist: str = "0123456789"
    ocr_backend: str = "hybrid"
    enable_log: bool = True
    keep_awake: bool = True
    debug_save_preprocessed: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def normalized_page_change_region(self) -> Rect:
        return self.page_change_region or self.timer_region

    def validate(self) -> None:
        self.timer_region.validate("timer_region")
        self.normalized_page_change_region().validate("page_change_region")
        for target in self.auto_click_buttons:
            target.validate()
        if self.min_consecutive_zero_reads < 1:
            raise ValueError("min_consecutive_zero_reads must be at least 1")
        if self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if self.click_lock_seconds < 0:
            raise ValueError("click_lock_seconds must not be negative")
        if self.page_change_timeout_seconds <= 0:
            raise ValueError("page_change_timeout_seconds must be positive")
        if self.page_change_threshold <= 0:
            raise ValueError("page_change_threshold must be positive")
        if self.ocr_backend not in {"hybrid", "tesseract", "opencv"}:
            raise ValueError("ocr_backend must be one of: hybrid, tesseract, opencv")


def _rect_from_dict(data: dict[str, Any]) -> Rect:
    return Rect(
        left=int(data["left"]),
        top=int(data["top"]),
        width=int(data["width"]),
        height=int(data["height"]),
    )


def _point_from_dict(data: dict[str, Any]) -> Point:
    return Point(x=int(data["x"]), y=int(data["y"]))


def _target_from_dict(data: dict[str, Any]) -> ClickTarget:
    point_data = data.get("point", data)
    return ClickTarget(
        name=str(data.get("name", "Trang sau")),
        point=_point_from_dict(point_data),
        order=int(data.get("order", 1)),
        trigger=str(data.get("trigger", "timer_zero")),
        enabled=bool(data.get("enabled", True)),
        delay_after_seconds=float(data.get("delay_after_seconds", 0.2)),
    )


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    with path.open("r", encoding="utf-8") as file:
        raw = json.load(file)

    click_targets = [_target_from_dict(item) for item in raw.get("auto_click_buttons", [])]
    legacy_next_button = _point_from_dict(raw["next_button"]) if raw.get("next_button") else None
    if not click_targets and legacy_next_button is not None:
        click_targets.append(
            ClickTarget(name="Trang sau", point=legacy_next_button, order=1, trigger="timer_zero")
        )

    config = AppConfig(
        timer_region=_rect_from_dict(raw["timer_region"]),
        next_button=legacy_next_button,
        auto_click_buttons=click_targets,
        page_change_region=_rect_from_dict(raw["page_change_region"])
        if raw.get("page_change_region")
        else None,
        tesseract_cmd=raw.get("tesseract_cmd"),
        min_consecutive_zero_reads=int(raw.get("min_consecutive_zero_reads", 2)),
        poll_interval_seconds=float(raw.get("poll_interval_seconds", 1.0)),
        click_lock_seconds=float(raw.get("click_lock_seconds", 5.0)),
        page_change_timeout_seconds=float(raw.get("page_change_timeout_seconds", 20.0)),
        page_change_threshold=float(raw.get("page_change_threshold", 7.5)),
        ocr_digit_whitelist=str(raw.get("ocr_digit_whitelist", "0123456789")),
        ocr_backend=str(raw.get("ocr_backend", "hybrid")),
        enable_log=bool(raw.get("enable_log", True)),
        keep_awake=bool(raw.get("keep_awake", True)),
        debug_save_preprocessed=bool(raw.get("debug_save_preprocessed", False)),
        metadata=dict(raw.get("metadata", {})),
    )
    config.validate()
    return config


def save_config(config: AppConfig, path: Path = DEFAULT_CONFIG_PATH) -> None:
    config.validate()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(config)
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)
        file.write("\n")


def config_exists(path: Path = DEFAULT_CONFIG_PATH) -> bool:
    return path.exists()
