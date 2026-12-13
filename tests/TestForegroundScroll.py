"""Foreground wheel delivery and restoration; no real desktop input in unit tests."""

import importlib
import unittest
from unittest.mock import Mock, patch


class ForegroundScrollTest(unittest.TestCase):
    def setUp(self):
        self.module = importlib.import_module("src.interaction.foreground_scroll")
        self.gui = Mock()
        self.api = Mock()
        self.process = Mock()
        self.focus = 20
        self.cursor = (900, 700)
        self.original_clip = (0, 0, 1920, 1080)
        self.clip = self.original_clip
        self.events = []
        self.gui.IsWindow.return_value = True
        self.gui.IsIconic.return_value = False
        self.gui.GetClientRect.return_value = (0, 0, 1920, 1080)
        self.gui.ClientToScreen.return_value = (230, 650)
        self.gui.GetForegroundWindow.side_effect = lambda: self.focus
        self.api.GetCursorPos.side_effect = lambda: self.cursor
        self.api.GetCurrentThreadId.return_value = 1
        self.process.GetWindowThreadProcessId.side_effect = lambda hwnd: (hwnd, 100)

        def focus(hwnd):
            self.focus = hwnd
            self.events.append(("focus", hwnd))

        def cursor(position):
            self.cursor = position
            self.events.append(("cursor", position))

        def wheel(*args):
            self.events.append(("wheel", self.focus, self.cursor, args[3]))

        def clip(rect):
            self.clip = rect
            self.events.append(("clip", rect))

        self.gui.SetForegroundWindow.side_effect = focus
        self.api.SetCursorPos.side_effect = cursor
        self.api.mouse_event.side_effect = wheel
        self.api.ClipCursor.side_effect = clip
        for name, value in [
            ("win32gui", self.gui),
            ("win32api", self.api),
            ("win32process", self.process),
            ("time", Mock()),
        ]:
            patcher = patch.object(self.module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(self.module, "_get_cursor_clip", return_value=self.original_clip, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def scroll(self, count=-3):
        return self.module.scroll_in_foreground(10, 230, 650, count)

    def test_moves_cursor_and_uses_real_wheel_then_restores(self):
        self.scroll()
        self.assertEqual([e for e in self.events if e[0] == "wheel"], [("wheel", 10, (230, 650), -120)] * 3)
        self.assertEqual(self.focus, 20)
        self.assertEqual(self.cursor, (900, 700))

    def test_input_error_restores_both_and_propagates(self):
        self.api.mouse_event.side_effect = RuntimeError("wheel failed")
        with self.assertRaisesRegex(RuntimeError, "wheel failed"):
            self.scroll()
        self.assertEqual((self.focus, self.cursor), (20, (900, 700)))

    def test_refused_foreground_never_sends_wheel(self):
        self.gui.SetForegroundWindow.side_effect = OSError("denied")
        with self.assertRaisesRegex(RuntimeError, "前台"):
            self.scroll()
        self.api.mouse_event.assert_not_called()
        self.assertEqual(self.cursor, (900, 700))
        # Temporary input queue attachments must be balanced, even on failure.
        calls = self.process.AttachThreadInput.call_args_list
        self.assertTrue(calls)
        self.assertEqual(sum(c.args[2] for c in calls), len(calls) // 2)

    def test_focus_loss_stops_further_wheels_and_preserves_user_focus(self):
        def wheel(*args):
            self.focus = 30

        self.api.mouse_event.side_effect = wheel
        with self.assertRaisesRegex(RuntimeError, "前台"):
            self.scroll()
        self.assertEqual(self.api.mouse_event.call_count, 1)
        self.assertEqual(self.focus, 30)
        self.assertEqual(self.cursor, (900, 700))

    def test_clip_restore_failure_releases_to_screen_without_hiding_input_error(self):
        def clip(rect):
            if rect == self.original_clip:
                raise OSError("restore clip denied")
            self.clip = rect

        self.api.ClipCursor.side_effect = clip
        self.api.mouse_event.side_effect = RuntimeError("wheel failed")
        with (
            self.assertLogs(self.module.logger, "WARNING"),
            self.assertRaisesRegex(RuntimeError, "wheel failed"),
        ):
            self.scroll()
        self.api.ClipCursor.assert_called_with(None)
        self.assertEqual((self.focus, self.cursor), (20, (900, 700)))

    def test_minimized_game_returns_to_minimized_state(self):
        self.gui.IsIconic.return_value = True
        self.scroll()
        import win32con

        self.gui.ShowWindow.assert_any_call(10, win32con.SW_RESTORE)
        self.gui.ShowWindow.assert_any_call(10, win32con.SW_MINIMIZE)

    def test_input_queue_fallback_activates_and_detaches(self):
        attempts = []

        def focus(hwnd):
            attempts.append(hwnd)
            if len(attempts) == 1:
                raise OSError("normal activation denied")
            self.focus = hwnd

        self.gui.SetForegroundWindow.side_effect = focus
        self.scroll()
        self.assertEqual(self.api.mouse_event.call_count, 3)
        self.assertEqual(self.focus, 20)
        self.assertEqual(
            [c.args for c in self.process.AttachThreadInput.call_args_list],
            [(1, 20, True), (1, 10, True), (1, 10, False), (1, 20, False)],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
