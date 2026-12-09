"""Draw the Tasks page's Info table without column titles, with rows tall enough for their text and colored by how a flow ended.

The flow rows carry a sentence or three each, and the framework fixes every row at one height, which cuts a Crew Deck result off after two lines. It
also hides the tab until a task has run, so what a run is about to do cannot be seen beforehand.
"""

import functools
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from ok import Logger

logger = Logger.get_logger(__name__)

# Set on the detail class once it has been wrapped, so a second `apply` cannot nest wrappers.
MARKER = '_ok_gf2_info_table'

# A switched off flow's row, and how a flow ended, the first words of its row. Ended early is `stop_flow` - a reason was given, which may be
# nothing to do rather than a problem. They live here, beside their colors, for `BaseGlobalTask` to write.
DISABLED = 'Disabled'
DONE = 'Done'
ENDED_EARLY = 'Ended early'
FAILED = 'Failed'
# What a value starts with once a flow has ended or is disabled, and the color its row's name then takes: green, grey, red and red.
ENDED_COLORS = {f'{DONE} in ': '#3ddc84', f'{ENDED_EARLY} in ': '#8f9199', f'{FAILED} in ': '#ff6b6b', DISABLED: '#ff6b6b'}


def preview_of(task):
    """Read the rows a task offers for before it has any of its own.

    Args:
        task: The detail pane's task, or None with none selected.

    Returns:
        Its `info_preview` while its info is empty, otherwise nothing. Nothing for a task without one.
    """
    preview = getattr(task, 'info_preview', None)
    return preview() if preview and not task.info else {}


def _previewing(original):
    """Wrap `TaskDetail._fill_info` to show a task's preview rows while it has none of its own.

    Args:
        original: The `_fill_info` being replaced.

    Returns:
        The replacement.
    """

    @functools.wraps(original)
    def fill_info(self, *args, **kwargs):
        task = getattr(self, 'task', None)
        rows = preview_of(task)
        if not rows:
            original(self, *args, **kwargs)
            return
        # The original reads only `task.info`, so a stand-in shows the rows without writing them into the task.
        self.task = SimpleNamespace(info=rows)
        try:
            original(self, *args, **kwargs)
        finally:
            self.task = task

    return fill_info


def _fitting(original):
    """Wrap `TaskDetail._fill_info` to hide the column titles, grow each row to fit its text, never below the framework's height, and color the ended flows.

    The framework fills the table whenever it is shown, so the titles are gone before it is ever seen.

    Args:
        original: The `_fill_info` being replaced.

    Returns:
        The replacement.
    """

    @functools.wraps(original)
    def fill_info(self, *args, **kwargs):
        original(self, *args, **kwargs)
        table = self.info_table
        table.horizontalHeader().hide()
        # The framework's own row height. A one-line row keeps it, so only rows with more to say grow.
        floor = table.verticalHeader().defaultSectionSize()
        for row in range(table.rowCount()):
            table.setRowHeight(row, max(floor, table.sizeHintForRow(row)))
            name, value = table.item(row, 0), table.item(row, 1)
            if name is None or value is None:
                continue
            color = next((color for start, color in ENDED_COLORS.items() if value.text().startswith(start)), None)
            # None puts back the theme's own color, since the table's items are reused from one task to the next.
            name.setData(Qt.ItemDataRole.ForegroundRole, QColor(color) if color else None)

    return fill_info


def _always_there(original):
    """Wrap `TaskDetail._has_info` so a task with preview rows keeps its Info tab before it has run.

    Args:
        original: The `_has_info` being replaced.

    Returns:
        The replacement.
    """

    @functools.wraps(original)
    def has_info(self):
        return original(self) or bool(preview_of(self.task))

    return has_info


def patch(task_detail):
    """Wrap one detail class. Safe to call more than once.

    Args:
        task_detail: The framework's `TaskDetail` class, or a stand-in shaped like it.
    """
    if MARKER in task_detail.__dict__:
        return
    fill_info, has_info = task_detail._fill_info, task_detail._has_info
    task_detail._fill_info = _fitting(_previewing(fill_info))
    task_detail._has_info = _always_there(has_info)
    setattr(task_detail, MARKER, True)


def apply():
    """Patch the framework's Tasks page detail pane. Logs and leaves the table as it is if the framework moved it."""
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
    except ImportError as error:
        logger.warning(f'could not tidy the Info table, the task page moved: {error}')
        return
    try:
        patch(TaskDetail)
    except AttributeError as error:
        logger.warning(f'could not tidy the Info table, the task page changed: {error}')
