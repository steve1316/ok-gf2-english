import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok.device.interaction_methods.genshin import GenshinInteraction

try:
    from src.patches.input_safety_patch import install_input_safety_patch
except ModuleNotFoundError:
    pass
else:
    install_input_safety_patch()


class InteractionSafetyTest(unittest.TestCase):
    def make_interaction(self):
        """Create isolated interaction state without sending desktop input."""
        obj = SimpleNamespace(
            hwnd_window=SimpleNamespace(is_foreground=lambda: False),
            post_interaction=Mock(),
            activate=Mock(),
            deactivate=Mock(),
            block_input=Mock(),
            unblock_input=Mock(),
            user32=Mock(),
            get_key_by_str=Mock(return_value=18),
        )
        return obj

    def test_background_key_up_posts_release_before_deactivation(self):
        """Release the modifier through the background interaction."""
        obj = self.make_interaction()
        events = []
        obj.post_interaction.send_key_up.side_effect = lambda key: events.append(("key_up", key))
        obj.deactivate.side_effect = lambda: events.append("deactivate")
        GenshinInteraction.send_key_up(obj, "alt")
        self.assertEqual([("key_up", "alt"), "deactivate"], events)

    def test_foreground_key_up_keeps_game_active(self):
        """Releasing Alt must not disable subsequent drink-page input."""
        obj = self.make_interaction()
        obj.hwnd_window.is_foreground = lambda: True
        GenshinInteraction.send_key_up(obj, "alt")
        obj.post_interaction.send_key_up.assert_called_once_with("alt")
        obj.deactivate.assert_not_called()

    def test_interrupted_click_releases_button(self):
        """Post mouse release when the hold is interrupted."""
        from ok.device.interaction_methods import genshin

        obj = self.make_interaction()
        obj.make_mouse_position = Mock(return_value=123)
        obj.post = Mock()
        with (
            patch.object(genshin.time, "sleep", side_effect=RuntimeError("interrupted")),
            self.assertRaisesRegex(RuntimeError, "interrupted"),
        ):
            GenshinInteraction.do_click(obj, 100, 200, down_time=0.04)
        self.assertEqual(genshin.win32con.WM_LBUTTONUP, obj.post.call_args.args[0])

    def test_cleanup_failure_never_hides_operation_error(self):
        """Preserve the operation error and restore the cursor if deactivation fails."""
        from ok.device.interaction_methods import genshin

        obj = self.make_interaction()
        obj.deactivate.side_effect = OSError("closed window")
        with (
            patch.object(genshin.win32api, "GetCursorPos", return_value=(30, 40)),
            patch.object(genshin.win32api, "SetCursorPos") as cursor,
            self.assertRaisesRegex(RuntimeError, "failed"),
        ):
            GenshinInteraction.operate(obj, Mock(side_effect=RuntimeError("failed")), block=True)
        cursor.assert_called_once_with((30, 40))

    def test_require_foreground_skips_callback_when_activation_is_not_confirmed(self):
        """Do not run global input when activation did not reach the foreground."""
        from ok.device.interaction_methods import genshin

        obj = self.make_interaction()
        callback = Mock()
        with (
            patch.object(genshin.win32api, "GetCursorPos", return_value=(30, 40)),
            patch.object(genshin.win32api, "SetCursorPos"),
        ):
            result = GenshinInteraction.operate(obj, callback, require_foreground=True)
        self.assertFalse(result)
        callback.assert_not_called()
        obj.activate.assert_called_once()
