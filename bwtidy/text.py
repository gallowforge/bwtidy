"""Small helpers for the words bwtidy prints."""


def count(n, noun, plural=None):
    """count(1, "entry", "entries") -> "1 entry"; count(3, "item") -> "3 items"."""
    return f"{n} {noun if n == 1 else (plural or noun + 's')}"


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
