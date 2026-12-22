"""Parse and speak durations, clock times and numbers.

Speech-to-text engines return "5 minutes", "five minutes" or "an hour and a half"
for the same request, so the sentences capture durations and times as free text
and this module turns them into values.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import re

_ONES = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fourty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_UNIT_SECONDS = {
    "s": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hour": 3600,
    "hours": 3600,
}
_UNIT_RE = "|".join(sorted(_UNIT_SECONDS, key=len, reverse=True))


def _clean(text: str) -> str:
    text = text.lower().strip()
    text = text.replace("-", " ").replace(",", " ").replace("?", " ").replace("!", " ")
    text = re.sub(
        r"(?<!\d)\.|\.(?!\d)", " ", text
    )  # drop periods that are not decimals
    return re.sub(r"\s+", " ", text).strip()


def words_to_numbers(text: str) -> str:
    """Replace number words with digits: "twenty five minutes" -> "25 minutes"."""
    out: list[str] = []
    current: int | None = None

    def flush() -> None:
        nonlocal current
        if current is not None:
            out.append(str(current))
            current = None

    for token in text.split():
        if token in _ONES and not (token == "oh" and current is None):
            value = _ONES[token]
            if (
                current is not None
                and 20 <= current < 100
                and current % 10 == 0
                and value < 10
            ):
                current += value
            else:
                flush()
                current = value
        elif token in _TENS:
            flush()
            current = _TENS[token]
        elif token == "hundred" and current is not None:
            current *= 100
        else:
            flush()
            out.append(token)
    flush()
    return " ".join(out)


def parse_duration(text: str | None) -> timedelta | None:
    """Parse a spoken duration such as "5 minutes" or "an hour and a half"."""
    if not text:
        return None
    text = _clean(text)
    text = re.sub(r"^(for|in|about|around) ", "", text)
    text = re.sub(r"(?<!and a )\bhalf (an )?hour\b(?!s)", "30 minutes", text)
    text = re.sub(r"(a )?quarter (of )?(an )?hour", "15 minutes", text)
    text = re.sub(r"\ba couple (of )?", "2 ", text)
    text = re.sub(r"\ba few ", "3 ", text)
    text = words_to_numbers(text)
    text = re.sub(rf"\b(a|an) ({_UNIT_RE})\b", r"1 \2", text)
    text = re.sub(r"(\d+) and a half", r"\1.5", text)

    total = 0.0
    found = False
    pattern = re.compile(rf"(\d+(?:\.\d+)?)\s*({_UNIT_RE})\b(\s+and a half)?")
    for match in pattern.finditer(text):
        value = float(match.group(1))
        if match.group(3):
            value += 0.5
        total += value * _UNIT_SECONDS[match.group(2)]
        found = True

    if not found:
        # A bare number ("for 10") means minutes, which is what people mean.
        bare = re.fullmatch(r"(\d+(?:\.\d+)?)", text)
        if not bare:
            return None
        total = float(bare.group(1)) * 60

    if total <= 0:
        return None
    return timedelta(seconds=round(total))


_PM_WORDS = ("pm", "in the afternoon", "in the evening", "at night", "tonight")
_AM_WORDS = ("am", "in the morning")


def parse_clock_time(
    text: str | None, now: datetime, *, default_meridiem: str | None = None
) -> datetime | None:
    """Return the next moment after `now` that matches a spoken clock time.

    Understands "5 pm", "5:30 pm", "five thirty", "17:45", "noon", "midnight",
    "half past five", "quarter to six" and "6 o'clock". Without am or pm the
    sooner of the two is used, unless `default_meridiem` says which.
    """
    if not text:
        return None
    text = _clean(text)
    text = re.sub(r"^(at|by|around|about) ", "", text)
    text = text.replace("o'clock", "").replace("oclock", "").replace("o clock", "")

    if text in ("noon", "midday", "12 noon"):
        return _next_at(now, 12, 0)
    if text == "midnight":
        return _next_at(now, 0, 0)

    text = re.sub(r"\b([ap]) m$", r"\1m", text)  # "p.m." was cleaned to "p m"
    text = re.sub(r"(\d)([ap]m)$", r"\1 \2", text)  # "5pm" -> "5 pm"
    meridiem: str | None = None
    if text.endswith(" tonight") or text.startswith("tonight "):
        text = text.replace("tonight", "").strip() + " pm"
    for word, value in [(w, "pm") for w in _PM_WORDS] + [(w, "am") for w in _AM_WORDS]:
        if text.endswith(" " + word):
            meridiem = value
            text = text[: -len(word) - 1]
            break
    text = words_to_numbers(text.strip())

    hour: int | None = None
    minute = 0
    if match := re.fullmatch(
        r"(half|quarter|\d+(?: minutes)?) (past|after) (\d+)", text
    ):
        offset = {"half": 30, "quarter": 15}.get(match.group(1))
        minute = offset if offset is not None else int(match.group(1).split()[0])
        hour = int(match.group(3))
    elif match := re.fullmatch(
        r"(quarter|\d+(?: minutes)?) (to|till|until|before) (\d+)", text
    ):
        offset = 15 if match.group(1) == "quarter" else int(match.group(1).split()[0])
        hour = (int(match.group(3)) - 1) % 24
        minute = 60 - offset
    elif match := re.fullmatch(r"(\d{1,2})(?:[: ](?:0 )?(\d{1,2}))?", text):
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
    elif match := re.fullmatch(r"(\d{3,4})", text):  # "530 pm", "1730"
        hour, minute = divmod(int(match.group(1)), 100)

    if hour is None or not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None

    if meridiem is None and hour <= 12:
        meridiem = default_meridiem
    if meridiem == "pm" and hour < 12:
        return _next_at(now, hour + 12, minute)
    if meridiem == "am":
        return _next_at(now, 0 if hour == 12 else hour, minute)
    if hour > 12 or hour == 0:
        return _next_at(now, hour, minute)
    # No am/pm: pick whichever of the two comes next.
    first = _next_at(now, hour % 12, minute)
    second = _next_at(now, hour % 12 + 12, minute)
    return min(first, second)


def _next_at(now: datetime, hour: int, minute: int) -> datetime:
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def speak_duration(delta: timedelta) -> str:
    """Return "1 hour and 30 minutes" for a timedelta."""
    seconds = int(delta.total_seconds())
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    for value, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")):
        if value:
            parts.append(f"{value} {unit}{'' if value == 1 else 's'}")
    if not parts:
        return "0 seconds"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def speak_time(when: datetime, now: datetime) -> str:
    """Return "5:30 PM", or "5 PM tomorrow" when it is not today."""
    hour12 = when.hour % 12 or 12
    suffix = "AM" if when.hour < 12 else "PM"
    spoken = (
        f"{hour12} {suffix}"
        if when.minute == 0
        else f"{hour12}:{when.minute:02d} {suffix}"
    )
    if when.date() != now.date():
        spoken += " tomorrow"
    return spoken


def join_words(items: list[str]) -> str:
    """Return "a, b and c"."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


_PERSON_SWAPS = {
    "my": "your",
    "me": "you",
    "myself": "yourself",
    "mine": "yours",
    "i": "you",
    "i'm": "you're",
    "im": "you're",
}


def second_person(text: str) -> str:
    """Turn "call my mom" into "call your mom" for speaking back."""
    return " ".join(_PERSON_SWAPS.get(word.lower(), word) for word in text.split())


_DAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_DAY_GROUPS = {
    "weekday": (0, 1, 2, 3, 4),
    "weekdays": (0, 1, 2, 3, 4),
    "weekend": (5, 6),
    "weekends": (5, 6),
    "every day": tuple(range(7)),
    "everyday": tuple(range(7)),
    "daily": tuple(range(7)),
    "every morning": tuple(range(7)),
    "every night": tuple(range(7)),
    "every evening": tuple(range(7)),
}


def parse_alarm(
    text: str | None, now: datetime, *, default_meridiem: str | None = None
) -> tuple[datetime, tuple[int, ...] | None] | None:
    """Parse "7 am on weekdays", "6:30 every monday and friday" or "tomorrow at 8".

    Returns the first time the alarm goes off, and the weekdays it repeats on
    (0 is Monday), or None for a one-off alarm.
    """
    if not text:
        return None
    text = _clean(text)
    days: set[int] = set()
    for phrase in sorted(_DAY_GROUPS, key=len, reverse=True):
        if re.search(rf"\b{phrase}\b", text):
            days.update(_DAY_GROUPS[phrase])
            text = re.sub(rf"\b{phrase}\b", " ", text)
    for index, day in enumerate(_DAY_NAMES):
        pattern = rf"\b({day}|{day[:3]})s?\b"
        if re.search(pattern, text):
            days.add(index)
            text = re.sub(pattern, " ", text)
    tomorrow = bool(re.search(r"\btomorrow\b", text))
    text = re.sub(r"\b(tomorrow|today|on|every|each|and|for|at)\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    first = parse_clock_time(text, now, default_meridiem=default_meridiem)
    if first is None:
        return None
    if days:
        repeat = tuple(sorted(days))
        return next_alarm_time(now, first.hour, first.minute, repeat), repeat
    if tomorrow and first.date() == now.date():
        first += timedelta(days=1)
    return first, None


def next_alarm_time(
    after: datetime, hour: int, minute: int, days: tuple[int, ...]
) -> datetime:
    """Return the first time after `after` at hour:minute on one of `days`."""
    candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for _ in range(8):
        if candidate > after and candidate.weekday() in days:
            return candidate
        candidate += timedelta(days=1)
    return candidate


def speak_days(days: tuple[int, ...] | list[int] | None) -> str:
    """Return "on weekdays", "every day" or "on Mondays and Fridays"."""
    if not days:
        return ""
    days = tuple(sorted(days))
    if days == tuple(range(7)):
        return "every day"
    if days == (0, 1, 2, 3, 4):
        return "on weekdays"
    if days == (5, 6):
        return "on weekends"
    return "on " + join_words([_DAY_NAMES[d].title() + "s" for d in days])


def speak_when(when: datetime, now: datetime) -> str:
    """Return "5 PM", "5 PM tomorrow" or "5 PM on Friday"."""
    hour12 = when.hour % 12 or 12
    suffix = "AM" if when.hour < 12 else "PM"
    spoken = (
        f"{hour12} {suffix}"
        if when.minute == 0
        else f"{hour12}:{when.minute:02d} {suffix}"
    )
    days_away = (when.date() - now.date()).days
    if days_away == 1:
        spoken += " tomorrow"
    elif days_away > 1:
        spoken += f" on {_DAY_NAMES[when.weekday()].title()}"
    return spoken
