from __future__ import annotations

import re
import time
import unicodedata
from typing import Iterable

from timer_value import TimerValue


class BrowserAutomationError(RuntimeError):
    pass


_LABEL_PATTERN = re.compile(r"\b(gio|phut|giay)\b", re.IGNORECASE)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def _normalize_vietnamese_timer_text(text: str) -> str:
    return (
        _strip_accents(text)
        .lower()
        .replace(":", " ")
        .replace("/", " ")
        .replace("\xa0", " ")
        .replace("\r", "\n")
    )


def _label_key(label: str) -> str:
    normalized = label.lower()
    if normalized == "gio":
        return "hours"
    if normalized == "phut":
        return "minutes"
    if normalized == "giay":
        return "seconds"
    raise ValueError(f"Unsupported timer label: {label}")


def parse_timer_from_visible_text(text: str) -> TimerValue:
    """Read the course timer from visible DOM text.

    This intentionally requires the Gio/Phut/Giay labels so audio progress text
    like 00:00/00:00 is ignored.
    """

    normalized = _normalize_vietnamese_timer_text(text)
    number_before_label = re.search(
        r"(\d{1,3})\s*gio\D+(\d{1,2})\s*phut\D+(\d{1,2})\s*giay",
        normalized,
        re.IGNORECASE,
    )
    label_before_number = re.search(
        r"gio\D+(\d{1,3})\D+phut\D+(\d{1,2})\D+giay\D+(\d{1,2})",
        normalized,
        re.IGNORECASE,
    )
    direct_match = number_before_label or label_before_number
    if direct_match is not None:
        hours, minutes, seconds = (int(part) for part in direct_match.groups())
        return _validate_timer_parts(hours, minutes, seconds)

    token_pattern = re.compile(r"(\d{1,3}|gio|phut|giay)", re.IGNORECASE)
    tokens = [match.group(1) for match in token_pattern.finditer(normalized)]
    values: dict[str, int] = {}

    for index, token in enumerate(tokens):
        if not _LABEL_PATTERN.fullmatch(token):
            continue
        key = _label_key(token)

        before = tokens[index - 1] if index > 0 else ""
        after = tokens[index + 1] if index + 1 < len(tokens) else ""
        number: int | None = None
        if before.isdigit():
            number = int(before)
        elif after.isdigit():
            number = int(after)

        if number is not None:
            values[key] = number

    missing = [key for key in ("hours", "minutes", "seconds") if key not in values]
    if missing:
        raise BrowserAutomationError(f"Khong tim thay du 3 gia tri timer trong DOM: missing={missing}")

    return _validate_timer_parts(values["hours"], values["minutes"], values["seconds"])


def _validate_timer_parts(hours: int, minutes: int, seconds: int) -> TimerValue:
    if hours < 0:
        raise BrowserAutomationError(f"Gia tri gio khong hop le: {hours}")
    if minutes < 0 or minutes > 59:
        raise BrowserAutomationError(f"Gia tri phut khong hop le: {minutes}")
    if seconds < 0 or seconds > 59:
        raise BrowserAutomationError(f"Gia tri giay khong hop le: {seconds}")
    return TimerValue(hours=hours, minutes=minutes, seconds=seconds)


def parse_timer_from_text_candidates(candidates: Iterable[str]) -> TimerValue:
    errors: list[str] = []
    for text in candidates:
        if not _LABEL_PATTERN.search(text):
            continue
        try:
            return parse_timer_from_visible_text(text)
        except BrowserAutomationError as exc:
            errors.append(str(exc))
    details = "; ".join(errors[-3:]) if errors else "khong co text nao chua nhan Gio/Phut/Giay"
    raise BrowserAutomationError(f"Khong doc duoc timer tu DOM: {details}")


def parse_timer_from_countdown_text(text: str) -> TimerValue:
    try:
        return parse_timer_from_visible_text(text)
    except BrowserAutomationError:
        pass

    normalized = _normalize_vietnamese_timer_text(text)
    numbers = [int(value) for value in re.findall(r"\d{1,3}", normalized)]
    if len(numbers) < 3:
        raise BrowserAutomationError("Countdown DOM text khong co du 3 so")

    # Inside the countdown component itself, three visible numbers map to
    # hours/minutes/seconds. Audio 00:00/00:00 is outside this scoped node.
    hours, minutes, seconds = numbers[-3], numbers[-2], numbers[-1]
    return _validate_timer_parts(hours, minutes, seconds)


def parse_timer_from_network_payload(payload: object) -> TimerValue:
    numbers = _flatten_json_numbers(payload)

    hours = _first_number_by_keys(numbers, ("hour", "hours", "gio"))
    minutes = _first_number_by_keys(numbers, ("minute", "minutes", "min", "phut"))
    seconds = _first_number_by_keys(numbers, ("second", "seconds", "sec", "giay"))
    if hours is not None and minutes is not None and seconds is not None:
        return _validate_timer_parts(int(hours), int(minutes), int(seconds))

    total = _first_number_by_keys(
        numbers,
        (
            "end_time",
            "endtime",
            "remaining_seconds",
            "remain_seconds",
            "remaining_time",
            "remain_time",
            "time_left",
            "timer",
            "countdown",
            "duration",
        ),
    )
    if total is None:
        raise BrowserAutomationError("JSON countdown khong co field thoi gian nhan dien duoc")

    if total > 1_000_000_000:
        return timer_from_epoch_end_time(total)

    total_seconds = int(total)
    if total_seconds < 0 or total_seconds > 24 * 3600:
        raise BrowserAutomationError(f"Gia tri countdown khong hop le: {total_seconds}")
    return timer_from_remaining_seconds(total_seconds)


def timer_from_remaining_seconds(total_seconds: int | float) -> TimerValue:
    total = int(max(0, round(float(total_seconds))))
    if total > 24 * 3600:
        raise BrowserAutomationError(f"Gia tri countdown khong hop le: {total}")
    return TimerValue(
        hours=total // 3600,
        minutes=(total % 3600) // 60,
        seconds=total % 60,
    )


COUNTDOWN_DOM_DATA_SCRIPT = """
(countdownOnly) => {
  const selector = '.ect_countdown[data-end-time], [data-snippet="ect_countdown"][data-end-time]';
  const nodes = document.querySelectorAll(countdownOnly ? selector : selector + ', [data-end-time]');
  const isVisible = (node) => {
    const style = window.getComputedStyle(node);
    const rect = node.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const collectText = (node) => {
    if (!node) return '';
    if (node.nodeType === Node.TEXT_NODE) {
      return node.textContent || '';
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
      return '';
    }
    const tag = node.tagName ? node.tagName.toLowerCase() : '';
    if (tag === 'script' || tag === 'style') {
      return '';
    }
    let parts = [];
    for (const child of node.childNodes) {
      const value = collectText(child);
      if (value) parts.push(value);
    }
    return parts.join(' ');
  };
  for (const node of nodes) {
    const raw = node.getAttribute('data-end-time');
    const end = Number.parseFloat(raw || '');
    const text = collectText(node).replace(/\\s+/g, ' ').trim();
    const innerText = (node.innerText || '').replace(/\\s+/g, ' ').trim();
    const subtree = `${text} ${innerText}`.replace(/\\s+/g, ' ').trim();
    const visible = isVisible(node);
    const remaining = Number.isFinite(end) ? Math.max(0, end - Date.now() / 1000) : null;
    if (visible) {
      return {
        remaining,
        raw,
        selector: node.id ? `#${node.id}` : node.className,
        text,
        innerText,
        subtree,
        outerHTML: (node.outerHTML || '').slice(0, 400),
        visible
      };
    }
  }
  return null;
}
"""


def timer_from_dom_countdown(candidate: dict[str, object]) -> TimerValue | None:
    text = str(candidate.get("subtree") or candidate.get("innerText") or candidate.get("text") or "")
    if text.strip():
        try:
            return parse_timer_from_countdown_text(text)
        except BrowserAutomationError:
            pass
    remaining = candidate.get("remaining")
    if isinstance(remaining, (int, float)) and remaining >= 0:
        return timer_from_remaining_seconds(remaining)
    return None


def countdown_after_elapsed(value: TimerValue, elapsed: float) -> TimerValue:
    total = max(0, _timer_to_seconds(value) - max(0, int(elapsed)))
    return TimerValue(total // 3600, (total % 3600) // 60, total % 60)


def next_button_locators(frame, selector: str, label: str):
    pattern = re.compile(re.escape(label), re.IGNORECASE)
    return (
        frame.locator(selector),
        frame.get_by_role("button", name=pattern),
        frame.get_by_role("link", name=pattern),
        frame.get_by_text(pattern),
    )


def timer_from_epoch_end_time(end_time: int | float, *, now: float | None = None) -> TimerValue:
    current = time.time() if now is None else now
    remaining = max(0.0, float(end_time) - float(current))
    return timer_from_remaining_seconds(remaining)


def _timer_to_seconds(value: TimerValue) -> int:
    return value.hours * 3600 + value.minutes * 60 + value.seconds


def _flatten_json_numbers(payload: object, prefix: str = "") -> list[tuple[str, float]]:
    if isinstance(payload, dict):
        result: list[tuple[str, float]] = []
        for key, value in payload.items():
            next_prefix = f"{prefix}.{key}" if prefix else str(key)
            result.extend(_flatten_json_numbers(value, next_prefix))
        return result
    if isinstance(payload, list):
        result = []
        for index, value in enumerate(payload):
            result.extend(_flatten_json_numbers(value, f"{prefix}.{index}"))
        return result
    if isinstance(payload, bool):
        return []
    if isinstance(payload, (int, float)):
        return [(prefix.lower(), float(payload))]
    if isinstance(payload, str) and payload.strip().isdigit():
        return [(prefix.lower(), float(payload.strip()))]
    return []


def _first_number_by_keys(numbers: list[tuple[str, float]], keys: tuple[str, ...]) -> float | None:
    normalized_keys = tuple(_normalize_json_key(key) for key in keys)
    for path, value in numbers:
        leaf = _normalize_json_key(path.rsplit(".", 1)[-1])
        if leaf in normalized_keys:
            return value
    for path, value in numbers:
        normalized_path = _normalize_json_key(path)
        if any(key in normalized_path for key in normalized_keys):
            return value
    return None


def _normalize_json_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())
