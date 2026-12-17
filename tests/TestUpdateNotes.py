"""Check that the About page shows each release note once, through the real update card."""

import json
import os
import unittest

from unittest import mock

from src.patches import update_notes


class TestUpdateNotes(unittest.TestCase):

    def test_the_card_lists_each_note_once(self):
        """The card listed the installed version's notes as part of every update, and again above "Update success"."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import pyappify
        from PySide6.QtWidgets import QApplication

        from ok.ui.qt.about.UpdateCard import UpdateCard

        # Held on the class, since Qt needs the application to outlive the card.
        type(self).qt_app = QApplication.instance() or QApplication([])
        update_notes.apply()
        versions = [{"version": f"v{number}.0.0", "update_note": [f"note {number}"]} for number in (3, 2, 1)]
        # Why, the version updated from, the installed one, the picked one, what "Update success" lists, and what the card should show.
        cases = (("an update lists only what it adds", "v2.0.0", "v2.0.0", "v3.0.0", [], "\u2022 note 3"),
                 ("a downgrade lists only what it takes away", "v3.0.0", "v3.0.0", "v2.0.0", [], "\u2022 note 3"),
                 ("the page already lists the installed notes", "v2.0.0", "v3.0.0", "v3.0.0", ["note 3"], ""),
                 ("a fresh install has them nowhere else", "v3.0.0", "v3.0.0", "v3.0.0", [], "\u2022 note 3"))
        for why, started, installed, picked, listed, expected in cases:
            with self.subTest(why), mock.patch.multiple(pyappify, app_starting_version=started, app_version=installed, update_note=json.dumps(listed)):
                card = UpdateCard(installed, pyappify)
                card._apply_versions((True, versions))
                card.version_combo.setCurrentIndex([entry["version"] for entry in versions].index(picked))
                self.assertEqual(expected, card.notes_edit.toPlainText())


if __name__ == '__main__':
    unittest.main()
