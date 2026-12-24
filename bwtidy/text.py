"""Small helpers for the words bwtidy prints."""

from collections import Counter


def count(n, noun, plural=None):
    """count(1, "entry", "entries") -> "1 entry"; count(3, "item") -> "3 items"."""
    return f"{n} {noun if n == 1 else (plural or noun + 's')}"


def left_alone(reasons):
    """The end of a line about an undo: how many entries it leaves, and why.
    `reasons` holds one phrase for each of them."""
    if not reasons:
        return "."
    why = ", ".join(f"{n} {reason}" for reason, n in Counter(reasons).items())
    return f", {len(reasons)} left alone ({why})."


def cut(text, room):
    """The start of `text` that fits in `room` characters and ends with a whole
    word and no open bracket. Empty if the first word alone is too long."""
    if len(text) <= room:
        return text
    end = room
    while end and text[end - 1].isalnum() and text[end].isalnum():
        end -= 1
    text = text[:end]
    if text.count("(") > text.count(")"):
        text = text[:text.rindex("(")]
    return text.rstrip(" -_/.,&+:'([")


def parse_date(stamp):
    """An ISO 8601 timestamp from the vault as an aware datetime, or None.
    Accepts a trailing Z and any number of fractional digits, on every
    supported Python."""
    import datetime as dt
    import re
    stamp = re.sub(r"(\.\d{6})\d+", r"\1", (stamp or "").strip().replace("Z", "+00:00"))
    stamp = re.sub(r"\.(\d{1,5})(?=[+-]|$)", lambda m: "." + m.group(1).ljust(6, "0"), stamp)
    try:
        when = dt.datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.UTC)
