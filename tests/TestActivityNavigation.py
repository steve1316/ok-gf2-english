import ast
import re
import unittest
from pathlib import Path
from unittest.mock import Mock


def method(path, name):
    """Model method."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"re": re}
    exec(compile(ast.Module(body=[node], type_ignores=[]), path, "exec"), ns)
    return ns[name]


class ActivityNavigationTest(unittest.TestCase):

    def test_failed_entry_recovers_home_and_continues_later_layer_steps(self):
        """单步进入失败后恢复主页，后续喝水、吃饭或浇花仍独立尝试。"""
        run = method("src/tasks/daily/daily_activity_mixin.py", "free_time_layer")
        cases = [
            ([False, True, True], ["enter", "home", "enter", "美味烹调", "home", "enter", "water", "home"]),
            ([True, False, True], ["enter", "茶歇一刻", "home", "enter", "home", "enter", "water", "home"]),
            ([False, False, True], ["enter", "home", "enter", "home", "enter", "water", "home"]),
            ([True, True, False], ["enter", "茶歇一刻", "home", "enter", "美味烹调", "home", "enter", "home"]),
        ]
        for entries, expected in cases:
            with self.subTest(entries=entries):
                task = Mock()
                task.config = {"活动层浇花": True}
                task.is_free_layer.return_value = True
                outcomes = iter(entries)
                events = []
                task._enter_free_time_layer.side_effect = lambda events=events, outcomes=outcomes: (
                    events.append("enter") or next(outcomes)
                )
                task.ensure_main.side_effect = lambda events=events, **kw: events.append("home")
                task.do_food_flow.side_effect = lambda events=events, **kw: (
                    events.append(kw["entry_match"].pattern) or True
                )
                task.water_flowers.side_effect = lambda events=events: events.append("water") or True

                self.assertIs(False, run(task))
                self.assertEqual(expected, events)

    def test_failed_home_recovery_stops_before_attempting_another_step(self):
        """恢复主页失败必须向上传播，不能在未知页面继续点击。"""
        run = method("src/tasks/daily/daily_activity_mixin.py", "free_time_layer")
        task = Mock()
        task._enter_free_time_layer.return_value = False
        task.ensure_main.side_effect = RuntimeError("home recovery failed")
        with self.assertRaisesRegex(RuntimeError, "home recovery failed"):
            run(task)
        task._enter_free_time_layer.assert_called_once()
        task.do_food_flow.assert_not_called()
        task.water_flowers.assert_not_called()

    def test_entry_failure_is_bounded_and_screenshotted(self):
        """Verify entry failure is bounded and screenshotted."""
        enter = method("src/tasks/daily/daily_activity_mixin.py", "_enter_free_time_layer")
        task = Mock()
        task.is_free_layer.return_value = False
        task.ocr.return_value = [object(), object()]
        self.assertFalse(enter(task))
        self.assertEqual(3, task.wait_click_ocr.call_count)
        task.screenshot.assert_called_once()

    def test_entry_stops_when_home_remains_uncertain_after_extra_wait(self):
        """再次识别仍无法确认主页时，禁止在未知页面继续点击。"""
        enter = method("src/tasks/daily/daily_activity_mixin.py", "_enter_free_time_layer")
        for labels in ([], ["活动层"], ["公共区"]):
            with self.subTest(labels=labels):
                task = Mock()
                task.is_free_layer.return_value = False
                task.ocr.side_effect = lambda labels=labels, **kw: [label for label in labels if label in kw["match"]]

                self.assertIs(False, enter(task))
                task.wait_click_ocr.assert_called_once()
                task.screenshot.assert_called_once_with("activity_layer_entry_failed")

    def test_entry_accepts_delayed_hud_without_clicking_again(self):
        """额外等待期间 HUD 出现后立即成功，不再点击入口。"""
        enter = method("src/tasks/daily/daily_activity_mixin.py", "_enter_free_time_layer")
        task = Mock()
        task.is_free_layer.side_effect = [False, True]
        task.ocr.return_value = ["活动层"]

        self.assertIs(True, enter(task))
        task.wait_click_ocr.assert_called_once()
        task.screenshot.assert_not_called()
