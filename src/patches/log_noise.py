"""Keep ok-script's console log readable.

Dragging the app window posts a config save per step, and a second open emulator is warned about on every window poll.
This drops the repeats, and keeps the MCP server's printer from printing every line twice.
"""

import logging

# Framework lines that only say the app is busy.
NOISE = ("handler:removing duplicate task",)
# Framework lines worth writing once. ok-script repeats this one every 0.2 s for each emulator window it was not asked to use.
ONCE = ("capture:player id check failed",)

# Lines from `ONCE` already written.
_seen: set[str] = set()


def quiet(record: logging.LogRecord) -> bool:
    """Drop a framework line that only says the app is busy, or that was already written once.

    Args:
        record: The log record, from ok-script's one logger.

    Returns:
        False for a line in `NOISE` or a repeat of one in `ONCE`, so no handler writes it.
    """
    message = record.getMessage()
    if message.startswith(ONCE):
        if message in _seen:
            return False
        _seen.add(message)
    return not message.startswith(NOISE)


def apply() -> None:
    """Filter ok-script's logger and keep it to its own handlers. Safe to call twice."""
    logging.getLogger("ok").addFilter(quiet)
    # The MCP server adds its own console printer to the root logger, which would print every ok-script line a second time.
    logging.getLogger("ok").propagate = False
