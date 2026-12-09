"""Keep ok-script's console log readable.

Dragging the app window posts a config save per step, and ok-script logs every older save it folds away.
This drops those lines, and keeps the MCP server's printer from repeating every other line.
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
    """Filter ok-script's logger and keep it to its own handlers. Safe to call twice."""
    logging.getLogger("ok").addFilter(quiet)
    # The MCP server adds its own console printer to the root logger, which would print every ok-script line a second time.
    logging.getLogger("ok").propagate = False
