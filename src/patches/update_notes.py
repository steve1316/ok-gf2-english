"""Show each release note once on the About page, and only for the versions an update adds.

pyappify lists the notes between two versions with both ends included, so an update also shows the installed version's notes as if
they were new. The "App update" card then repeats the installed version's notes right above "Update success", which lists them too.
"""

import functools
from typing import Any
from typing import Callable

import pyappify
from ok import Logger
from ok.ui.qt.util.pyappify_startup import get_startup_version_change

logger = Logger.get_logger(__name__)

# Set once the patches are in, so a second `apply` changes nothing.
_patched = False


def without_older_end(original: Callable) -> Callable:
    """Wrap `calculate_update_notes` so the older of the two versions adds no notes.

    That is the installed version for an update, and the version being returned to for a downgrade.

    Args:
        original: The `pyappify` function being replaced.

    Returns:
        The replacement, which keeps the signature because the card checks it for a `language` argument.
    """
    @functools.wraps(original)
    def calculate(update_notes: list[dict], current_version: str, target_version: str, *args: Any, **kwargs: Any) -> list[str]:
        """Blank the older version's notes, then collect as before.

        Args:
            update_notes: The version entries from `pyappify.get_version_list`, newest first.
            current_version: The installed version.
            target_version: The version picked on the card.
            *args: Passed through.
            **kwargs: Passed through.

        Returns:
            The notes, newest version first.
        """
        if pyappify.is_greater_version(target_version, current_version):
            older = current_version
        elif pyappify.is_greater_version(current_version, target_version):
            older = target_version
        else:
            # The installed version is picked, or a source run has no version number to compare, so nothing is blanked.
            older = ""
        # Blanked rather than dropped, since the original looks both versions up in the list.
        blank = {"update_note": [], "localized_notes": None}
        entries = [{**entry, **blank} if str(entry["version"]).lstrip("v") == older.lstrip("v") else entry for entry in update_notes]
        return original(entries, current_version, target_version, *args, **kwargs)

    return calculate


def hiding_repeats(original: Callable) -> Callable:
    """Wrap `UpdateCard._selection_changed` so the installed version's notes are hidden while "Update success" lists them.

    Args:
        original: The unbound `_selection_changed` being replaced.

    Returns:
        The replacement.
    """
    def selection_changed(self, index: int | None = None):
        """Show the picked version as before, then drop notes the page already shows.

        Args:
            self: The update card.
            index: The picked row, from the combo box's signal.
        """
        original(self, index)
        row = self.version_combo.currentIndex()
        if not 0 <= row < len(self.versions) or self._direction(self.versions[row]) != 0:
            return
        notes = self._entry_notes(self.versions[row])
        change = get_startup_version_change(self.pyappify_module)
        # A fresh install has no "Update success" section, so the card is the only place left for its notes.
        if notes and change and set(notes) <= set(change.content.splitlines()):
            self._set_notes("")

    return selection_changed


def apply() -> None:
    """Patch the note list and the update card. Safe to call twice."""
    global _patched
    if _patched:
        return
    try:
        from ok.ui.qt.about.UpdateCard import UpdateCard
    except ImportError:
        logger.warning("could not import UpdateCard, skipping the update notes patch")
        return
    pyappify.calculate_update_notes = without_older_end(pyappify.calculate_update_notes)
    UpdateCard._selection_changed = hiding_repeats(UpdateCard._selection_changed)
    _patched = True
