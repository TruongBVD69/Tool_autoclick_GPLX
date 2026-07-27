from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path
from threading import Event, Lock
from typing import Callable

import pyautogui
from pynput import keyboard

from config import AppConfig
from screen_capture import capture_region, logical_point_to_virtual_image_point, save_image
from power import prevent_sleep, restore_sleep
from timer_reader import TimerReadError, TimerValue, image_difference_score, read_timer


StatusCallback = Callable[[str], None]


class AutoNextController:
    def __init__(
        self,
        config: AppConfig,
        *,
        logs_dir: Path,
        debug: bool = False,
        dry_run: bool = False,
        status_callback: StatusCallback | None = None,
    ) -> None:
        self.config = config
        self.logs_dir = logs_dir
        self.debug = debug
        self.dry_run = dry_run
        self.running = False
        self.stop_event = Event()
        self._state_lock = Lock()
        self._zero_reads = 0
        self._last_click_monotonic = 0.0
        self._last_valid_timer: TimerValue | None = None
        self._last_valid_timer_monotonic = 0.0
        self._initial_timer_reads: list[tuple[TimerValue, float]] = []
        self.status_callback = status_callback
        self._last_keep_awake_monotonic = 0.0

    def _emit(self, message: str, *, force: bool = False) -> None:
        if not force and not self.config.enable_log:
            return
        print(message)
        if self.status_callback is not None:
            self.status_callback(message)

    def set_running(self, running: bool) -> None:
        with self._state_lock:
            self.running = running
        self._emit(f"[{datetime.now().strftime('%H:%M:%S')}] {'RUNNING' if running else 'PAUSED'}", force=True)

    def toggle_running(self) -> None:
        with self._state_lock:
            next_state = not self.running
        self.set_running(next_state)

    def stop(self) -> None:
        self.stop_event.set()

    def start_hotkeys(self) -> keyboard.Listener:
        listener = keyboard.Listener(on_press=self._on_key_press)
        listener.daemon = True
        listener.start()
        return listener

    def _on_key_press(self, key: keyboard.Key | keyboard.KeyCode | None) -> None:
        if key == keyboard.Key.f8:
            self.toggle_running()
        elif key == keyboard.Key.esc:
            self._emit("Dang thoat an toan...", force=True)
            self.stop()
            return False

    def run_forever(self) -> None:
        pyautogui.FAILSAFE = True
        self._emit("PAUSED - nhan F8 de bat dau/tam dung, Esc de thoat.", force=True)
        self.start_hotkeys()
        prevent_sleep(self.config.keep_awake)

        try:
            while not self.stop_event.is_set():
                if self.config.keep_awake and time.monotonic() - self._last_keep_awake_monotonic >= 30.0:
                    prevent_sleep(True)
                    self._last_keep_awake_monotonic = time.monotonic()
                if not self.running:
                    time.sleep(0.1)
                    continue

                loop_started = time.monotonic()
                try:
                    self._tick()
                except pyautogui.FailSafeException:
                    self._emit("PyAutoGUI fail-safe: chuot da vao goc tren ben trai. Thoat.", force=True)
                    self.stop_event.set()
                except Exception:
                    logging.exception("Unexpected controller error")

                elapsed = time.monotonic() - loop_started
                time.sleep(max(0.0, self.config.poll_interval_seconds - elapsed))
        finally:
            restore_sleep(self.config.keep_awake)

    def _tick(self) -> None:
        image = capture_region(self.config.timer_region)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try:
            expected = self._expected_timer_value()
            value = read_timer(
                image,
                whitelist=self.config.ocr_digit_whitelist,
                debug_dir=self.logs_dir / "debug",
                save_debug=self.debug or self.config.debug_save_preprocessed,
                expected=expected,
                backend=self.config.ocr_backend,
            )
        except TimerReadError as exc:
            self._zero_reads = 0
            error_path = self.logs_dir / f"{timestamp}-ocr-failed.png"
            save_image(error_path, image)
            logging.warning("OCR failed: %s; image=%s", exc, error_path)
            self._emit(f"[OCR ERROR] {exc}; da luu {error_path}", force=True)
            return

        accepted = self._accept_timer_value(value)
        if not accepted:
            self._emit(f"[OCR REJECTED] {value}; khong hop logic so voi gia tri truoc do")
            return

        state = "RUNNING" if self.running else "PAUSED"
        self._emit(f"[{state}] OCR: {value}")
        if value.is_zero:
            self._zero_reads += 1
        else:
            self._zero_reads = 0

        if self._zero_reads < self.config.min_consecutive_zero_reads:
            return

        if time.monotonic() - self._last_click_monotonic < self.config.click_lock_seconds:
            return

        self._handle_timer_zero_trigger()

    def _timer_zero_targets(self):
        return sorted(
            (
                target
                for target in self.config.auto_click_buttons
                if target.enabled and target.trigger == "timer_zero"
            ),
            key=lambda target: target.order,
        )

    def _handle_timer_zero_trigger(self) -> None:
        targets = self._timer_zero_targets()
        if not targets:
            self._emit("[CLICK WARNING] Khong co nut auto-click nao bat trigger timer_zero.", force=True)
            self._zero_reads = 0
            return

        before = capture_region(self.config.normalized_page_change_region())
        clicked_at = datetime.now()

        if self.dry_run:
            names = ", ".join(f"{target.order}:{target.name}" for target in targets)
            self._emit(
                f"[DRY-RUN] Se click [{names}] luc {clicked_at.strftime('%H:%M:%S')}, nhung da bo qua."
            , force=True)
            self._zero_reads = 0
            self._last_click_monotonic = time.monotonic()
            return

        for target in targets:
            click_point = logical_point_to_virtual_image_point(target.point)
            pyautogui.click(click_point.x, click_point.y)
            self._emit(
                f"[CLICK] {target.order}:{target.name} logical=({target.point.x}, {target.point.y}) physical=({click_point.x}, {click_point.y})"
            , force=True)
            if target.delay_after_seconds > 0:
                time.sleep(target.delay_after_seconds)

        self._last_click_monotonic = time.monotonic()
        self._emit(f"[CLICK] Hoan tat trigger timer_zero luc {clicked_at.strftime('%Y-%m-%d %H:%M:%S')}", force=True)
        logging.info("Clicked next page at %s", clicked_at.isoformat())
        self._zero_reads = 0

        time.sleep(self.config.click_lock_seconds)
        changed = self._wait_for_page_change(before)
        if changed:
            self._emit("[PAGE] Da xac nhan giao dien thay doi, tiep tuc theo doi.", force=True)
        else:
            self._emit("[PAGE WARNING] Chua xac nhan duoc trang da thay doi trong thoi gian cho.", force=True)

    def _accept_timer_value(self, value: TimerValue) -> bool:
        previous = self._last_valid_timer
        if previous is None:
            return self._accept_initial_timer_value(value)

        previous_total = previous.hours * 3600 + previous.minutes * 60 + previous.seconds
        current_total = value.hours * 3600 + value.minutes * 60 + value.seconds
        expected = self._expected_timer_value()
        expected_total = (
            expected.hours * 3600 + expected.minutes * 60 + expected.seconds
            if expected is not None
            else previous_total - 1
        )

        if current_total > previous_total:
            return False

        if abs(current_total - expected_total) > 2:
            return False

        self._last_valid_timer = value
        self._last_valid_timer_monotonic = time.monotonic()
        return True

    def _expected_timer_value(self) -> TimerValue | None:
        if self._last_valid_timer is None:
            return None
        elapsed = max(1, int(round(time.monotonic() - self._last_valid_timer_monotonic)))
        total = (
            self._last_valid_timer.hours * 3600
            + self._last_valid_timer.minutes * 60
            + self._last_valid_timer.seconds
        )
        total = max(0, total - elapsed)
        hours = total // 3600
        minutes = (total % 3600) // 60
        seconds = total % 60
        return TimerValue(hours=hours, minutes=minutes, seconds=seconds)

    def _accept_initial_timer_value(self, value: TimerValue) -> bool:
        now = time.monotonic()
        self._initial_timer_reads.append((value, now))
        self._initial_timer_reads = self._initial_timer_reads[-3:]
        if len(self._initial_timer_reads) < 3:
            return False

        first_value, first_time = self._initial_timer_reads[0]
        last_value, last_time = self._initial_timer_reads[-1]
        first_total = first_value.hours * 3600 + first_value.minutes * 60 + first_value.seconds
        last_total = last_value.hours * 3600 + last_value.minutes * 60 + last_value.seconds
        elapsed = max(1, int(round(last_time - first_time)))
        drift = first_total - last_total

        if drift < 0:
            return False
        if abs(drift - elapsed) > 3:
            return False

        self._last_valid_timer = last_value
        self._last_valid_timer_monotonic = last_time
        return True

    def _wait_for_page_change(self, before) -> bool:
        deadline = time.monotonic() + self.config.page_change_timeout_seconds
        while time.monotonic() < deadline and not self.stop_event.is_set():
            current = capture_region(self.config.normalized_page_change_region())
            score = image_difference_score(before, current)
            if self.debug:
                logging.debug("Page change score: %.2f", score)
            if score >= self.config.page_change_threshold:
                return True
            time.sleep(0.5)
        return False
