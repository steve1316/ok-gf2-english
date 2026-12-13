"""Chenyan task -> installed interaction -> foreground helper, with a fake desktop."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from src.core.gf_interaction import GfInteraction
from src.patches.input_safety_patch import install_input_safety_patch
from src.tasks.daily.daily_activity_mixin import DailyActivityMixin
from src.tasks.daily.daily_battle_mixin import DailyBattleMixin
from tests import TestForegroundScroll as desktop_tests


class ChenyanScrollTest(unittest.TestCase):
    def setUp(self):
        self.desktop = desktop_tests.ForegroundScrollTest()
        self.desktop.setUp()
        self.addCleanup(self.desktop.doCleanups)
        self.desktop.gui.GetClientRect.return_value = (0, 0, 3840, 2160)
        self.desktop.gui.ClientToScreen.side_effect = lambda hwnd, point: point
        self.assertTrue(install_input_safety_patch())
        backend = object.__new__(GfInteraction)
        backend.hwnd_window = SimpleNamespace(hwnd=10)
        backend.session_mouse_enabled = Mock(return_value=True)
        self.task = SimpleNamespace(
            width=3840,
            height=2160,
            executor=SimpleNamespace(paused=False, interaction=backend),
            is_adb=Mock(return_value=False),
            sleep=Mock(),
            swipe_relative=Mock(),
            log_info=Mock(),
        )
        self.task._scroll_chenyan_list = lambda count: DailyBattleMixin._scroll_chenyan_list(self.task, count)

    def assert_restored(self):
        self.assertEqual(self.desktop.focus, 20)
        self.assertEqual(self.desktop.cursor, (900, 700))

    def test_down_uses_assist_coordinates_and_restores(self):
        self.assertTrue(self.task._scroll_chenyan_list(1))
        self.assertEqual(
            [event for event in self.desktop.events if event[0] == "wheel"], [("wheel", 10, (2496, 1296), -120)] * 3
        )
        self.assert_restored()

    def test_wheel_error_restores_and_reaches_daily_error_handler(self):
        self.desktop.api.mouse_event.side_effect = RuntimeError("wheel failed")
        with self.assertRaisesRegex(RuntimeError, "wheel failed"):
            self.task._scroll_chenyan_list(1)
        self.assert_restored()

    def test_unchanged_list_stops_instead_of_scrolling_forever(self):
        self.task.ocr = Mock(return_value=[])
        self.task._chenyan_list_snapshot = Mock(return_value=np.zeros((144, 256, 3), dtype=np.uint8))
        self.assertIsNone(DailyBattleMixin._find_chenyan_assist(self.task, "春田"))
        self.assertEqual(self.desktop.api.mouse_event.call_count, 3)
        self.assertEqual(self.task.ocr.call_count, 2)
        self.assert_restored()


class SupplyScrollTest(unittest.TestCase):
    setUp = ChenyanScrollTest.setUp
    assert_restored = ChenyanScrollTest.assert_restored

    def test_adb_supply_swipes_in_wheel_direction_without_desktop_input(self):
        self.task.is_adb.return_value = True
        for count, start, end in ((-3, 0.72, 0.40), (3, 0.40, 0.72)):
            with self.subTest(count=count):
                self.task.swipe_relative.reset_mock()
                DailyActivityMixin._scroll_supply_menu(self.task, count)
                self.task.swipe_relative.assert_called_once_with(0.12, start, 0.12, end, duration=0.3)
                self.assertEqual(self.desktop.events, [])
                self.assert_restored()


if __name__ == "__main__":
    unittest.main(verbosity=2)
