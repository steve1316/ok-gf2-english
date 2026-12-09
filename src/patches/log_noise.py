"""Keep window moves from flooding the log.

Dragging the app window posts a config save per step, and ok-script logs every older save it folds away.
This drops those lines before any handler sees them.
"""

import logging

# Framework lines that only say the app is busy.
NOISE = ("handler:removing duplicate task",)


def quiet(record: logging.LogRecord) -> bool:
    """Drop a framework line that only says the app is busy.

    Args:
        record: The log record, from ok-script's one logger.

    Returns:
        False for a line in `NOISE`, so no handler writes it.
    """
    return not record.getMessage().startswith(NOISE)


def apply() -> None:
    """Filter ok-script's logger. Safe to call twice, since a filter is only added once."""
    logging.getLogger("ok").addFilter(quiet)
