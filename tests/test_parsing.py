"""Duration and clock-time parsing."""

from datetime import datetime, timedelta

import pytest

from custom_components.z_voice.parsing import (
    parse_clock_time,
    parse_duration,
    second_person,
    speak_duration,
    speak_time,
)


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("5 minutes", 5),
        ("five minutes", 5),
        ("twenty five minutes", 25),
        ("an hour", 60),
        ("an hour and a half", 90),
        ("one and a half hours", 90),
        ("1.5 hours", 90),
        ("half an hour", 30),
        ("1 hour 30 minutes", 90),
        ("quarter of an hour", 15),
        ("a couple of minutes", 2),
        ("10", 10),
        ("90 seconds", 1.5),
    ],
)
def test_parse_duration(text: str, minutes: float) -> None:
    assert parse_duration(text) == timedelta(minutes=minutes)


@pytest.mark.parametrize("text", ["", "banana", "the oven in"])
def test_parse_duration_rejects(text: str) -> None:
    assert parse_duration(text) is None


NOW = datetime(2026, 12, 22, 14, 10)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5 pm", datetime(2026, 12, 22, 17, 0)),
        ("5:30 p.m.", datetime(2026, 12, 22, 17, 30)),
        ("five thirty", datetime(2026, 12, 22, 17, 30)),
        ("17:45", datetime(2026, 12, 22, 17, 45)),
        ("noon", datetime(2026, 12, 23, 12, 0)),
        ("midnight", datetime(2026, 12, 23, 0, 0)),
        ("half past five", datetime(2026, 12, 22, 17, 30)),
        ("quarter to six", datetime(2026, 12, 22, 17, 45)),
        ("6 o'clock", datetime(2026, 12, 22, 18, 0)),
        ("7 in the morning", datetime(2026, 12, 23, 7, 0)),
        ("9am", datetime(2026, 12, 23, 9, 0)),
        ("twelve thirty am", datetime(2026, 12, 23, 0, 30)),
    ],
)
def test_parse_clock_time(text: str, expected: datetime) -> None:
    assert parse_clock_time(text, NOW) == expected


def test_speaking() -> None:
    assert speak_duration(timedelta(minutes=90)) == "1 hour and 30 minutes"
    assert speak_time(datetime(2026, 12, 23, 9, 5), NOW) == "9:05 AM tomorrow"
    assert speak_time(datetime(2026, 12, 22, 17, 0), NOW) == "5 PM"
    assert second_person("call my mom") == "call your mom"
