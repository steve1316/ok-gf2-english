"""Fade and lock a settings row while the switch it depends on is off, and give every row the height its description needs.

The framework cannot lock a row, so a Crew Deck walk stays editable with Crew Deck off, and it caps rows at their size hint, which cuts a long
description off. A task opts in to locking with `config_needs`, a dict of key -> the keys that all have to be on.
"""

from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGraphicsOpacityEffect

from ok import Logger

logger = Logger.get_logger(__name__)

# How faded a locked row is.
LOCKED_OPACITY = 0.4
# The mixin's private re-layout, name-mangled. Reset Config runs it, which changes values without any row saying so.
APPLY_VISIBILITY = '_ConfigContentMixin__apply_sub_config_visibility'
# Set on the form class once it has been wrapped, so a second `apply` cannot nest wrappers.
MARKER = '_ok_gf2_row_locks'


def is_locked(config, needed):
    """Say whether a row cannot apply right now.

    Args:
        config: The task's saved settings.
        needed: The keys the row depends on. One the config does not have, such as a flow toggle on a single-flow task, locks nothing.

    Returns:
        True when any of them is off.
    """
    return any(key in config and not config.get(key) for key in needed)


def refresh(card, *_):
    """Lock or unlock each row of a card that its task lists in `config_needs`.

    Args:
        card: A settings card, re-checked after any of its values changes.
        *_: Whatever the signal passed.
    """
    for key, needed in getattr(card.task, 'config_needs', {}).items():
        row = card.config_widget_by_key.get(key)
        if row is None:
            continue
        locked = is_locked(card.config, needed)
        row.setEnabled(not locked)
        # Disabling alone leaves the text looking live.
        if row.graphicsEffect() is None:
            effect = QGraphicsOpacityEffect(row)
            effect.setOpacity(LOCKED_OPACITY)
            row.setGraphicsEffect(effect)
        row.graphicsEffect().setEnabled(locked)


def apply():
    """Patch the framework's settings form. Logs and leaves it as it is if the framework moved it."""
    try:
        from ok.ui.qt.tasks.config_form import ConfigContentMixin, ConfigForm
        original_add_buttons = ConfigForm.add_buttons
        original_apply_visibility = getattr(ConfigContentMixin, APPLY_VISIBILITY)
    except (ImportError, AttributeError) as error:
        logger.warning(f'could not lock dependent settings, the settings form changed: {error}')
        return
    if MARKER in ConfigForm.__dict__:
        return

    def add_buttons(self):
        # The framework's last step before the card measures itself. A box layout with an alignment caps each row at its size hint.
        self.viewLayout.setAlignment(Qt.AlignmentFlag(0))
        for row in self.config_widgets:
            if hasattr(row, 'value_changed'):
                row.value_changed.connect(partial(refresh, self))
        refresh(self)
        original_add_buttons(self)

    def apply_visibility(self, *args):
        original_apply_visibility(self, *args)
        if hasattr(self, 'config_widget_by_key'):
            refresh(self)

    ConfigForm.add_buttons = add_buttons
    setattr(ConfigContentMixin, APPLY_VISIBILITY, apply_visibility)
    setattr(ConfigForm, MARKER, True)
