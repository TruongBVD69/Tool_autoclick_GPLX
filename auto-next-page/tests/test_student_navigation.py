from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import student_navigation as navigation
from timer_value import TimerValue


ZERO = TimerValue(0, 0, 0)


def test_countdown_end_rejects_a_jump_from_minutes_to_zero() -> None:
    countdown = navigation.CountdownEnd()
    assert not countdown.observe(TimerValue(0, 8, 0), 0, confirmed_zero=False)
    assert not countdown.observe(ZERO, 1, confirmed_zero=False)
    assert not countdown.observe(ZERO, 60, confirmed_zero=False)


@pytest.mark.parametrize(
    ("progress", "readings", "click_at"),
    [
        (13, [(ZERO, False, False)] * 3 + [(TimerValue(0, 0, 1), False, False)] + [(ZERO, False, False)] * 3, 7),
        (100, [(None, True, False), (ZERO, False, False), (ZERO, False, False)]
         + [(ZERO, False, True)] * 3, 6),
        (13, [(ZERO, False, True)] * 7, None),
    ],
)
def test_monitor_waits_for_a_loaded_countdown(monkeypatch, progress, readings, click_at) -> None:
    site = "https://example.test"
    url = site + "/slides/slide/on-tap-101"
    next_url = site + "/slides/slide/on-tap-102"
    stop, running = Event(), Event()
    running.set()
    observation = 0
    clock = 0.0
    clicks = []

    async def tick(_delay):
        nonlocal clock
        clock += 1

    async def read_countdown(_page, _site):
        nonlocal observation
        if observation == len(readings):
            stop.set()
            return None, False, False
        reading = readings[observation]
        observation += 1
        return reading

    async def click(*, trial=False, timeout):
        if not trial:
            clicks.append(observation)
            page.url = next_url
            stop.set()

    candidate = SimpleNamespace(
        evaluate=AsyncMock(return_value=False), scroll_into_view_if_needed=AsyncMock(), click=click
    )

    async def candidates(_page, _site):
        yield candidate

    page = SimpleNamespace(
        url=url, evaluate=AsyncMock(return_value=progress), is_closed=lambda: False, wait_for_url=AsyncMock()
    )
    network = SimpleNamespace(generation=1, read=lambda: None)
    monkeypatch.setattr(navigation.asyncio, "sleep", tick)
    monkeypatch.setattr(navigation, "monotonic", lambda: clock)
    monkeypatch.setattr(navigation, "read_countdown", read_countdown)
    monkeypatch.setattr(navigation, "center_countdown", AsyncMock(return_value=True))
    monkeypatch.setattr(navigation, "next_page_candidates", candidates)
    transitioned = MagicMock()

    asyncio.run(navigation.monitor_student_page(
        page, None, site, stop, running, MagicMock(), transitioned, network, None, None, None, None, None, None
    ))

    assert clicks == ([] if click_at is None else [click_at])
    assert transitioned.call_args_list == ([] if click_at is None else [(("101",), {})])
