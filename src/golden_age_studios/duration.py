from __future__ import annotations


def parse_duration(value: str) -> int:
    """Parse minutes or HH:MM:SS into positive whole seconds without a runtime cap."""
    text = value.strip()
    if not text:
        raise ValueError("Enter a runtime in minutes or HH:MM:SS.")
    if ":" not in text:
        try:
            minutes = int(text)
        except ValueError as error:
            raise ValueError("Runtime must be whole minutes or HH:MM:SS.") from error
        if minutes <= 0:
            raise ValueError("Runtime must be greater than zero.")
        return minutes * 60

    parts = text.split(":")
    if len(parts) != 3:
        raise ValueError("Use HH:MM:SS for a runtime with hours.")
    try:
        hours, minutes, seconds = (int(part) for part in parts)
    except ValueError as error:
        raise ValueError("Runtime must use numeric HH:MM:SS values.") from error
    if hours < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
        raise ValueError("Minutes and seconds in HH:MM:SS must be between 00 and 59.")
    total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        raise ValueError("Runtime must be greater than zero.")
    return total
