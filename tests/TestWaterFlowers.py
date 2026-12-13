import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

source = Path(__file__).resolve().parents[1] / "src/tasks/daily/daily_activity_mixin.py"
node = next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef))
methods = [
    n
    for n in node.body
    if isinstance(n, ast.FunctionDef)
    and n.name in ("water_flowers", "_ensure_activity_panel", "free_time_layer", "do_food_flow")
]
ns = {"re": re}
exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"), ns)
water_flowers = ns["water_flowers"]
ensure_panel = ns["_ensure_activity_panel"]
do_food_flow = ns["do_food_flow"]


class ActivityPanelTest(unittest.TestCase):
    def make_task(self, open_after=None, initially_open=False, click_opens=False):
        task = Mock()
        task.box_of_screen.side_effect = lambda *bounds: bounds
        state = {"open": initially_open, "keys": 0}

        def ocr(**kwargs):
            return state["open"]

        def key(*args, **kwargs):
            state["keys"] += 1
            if state["keys"] == open_after:
                state["open"] = True

        def click(**kwargs):
            state["open"] = click_opens
            return True

        task.wait_ocr.side_effect = ocr
        task.send_key.side_effect = key
        task.wait_click_ocr.side_effect = click
        return task

    def test_already_open_never_toggles_f2(self):
        task = self.make_task(initially_open=True)
        self.assertTrue(ensure_panel(task))
        task.send_key.assert_not_called()
        task.wait_click_ocr.assert_not_called()

    def test_dropped_first_key_retries(self):
        task = self.make_task(open_after=2)
        self.assertTrue(ensure_panel(task))
        self.assertEqual(2, task.send_key.call_count)
        task.wait_click_ocr.assert_not_called()


class WaterFlowersTest(unittest.TestCase):

    def test_blocked_progress_dialog_stops_before_cultivation_search(self):
        """Verify blocked progress dialog stops before cultivation search."""
        task = Mock()
        task._ensure_activity_panel.return_value = True
        task._dismiss_activity_progress_dialog.return_value = False
        self.assertEqual("待核查", water_flowers(task))
        task.wait_ocr.assert_not_called()
        task.wait_click_ocr.assert_not_called()

    def make_task(
        self,
        overview=False,
        already_done=False,
        succeeds=True,
        missing_tab=False,
        initial_page="tabs",
        overview_text="栽培天数",
    ):
        task = Mock()
        task.box.right = "right"
        task.box.bottom_right = "bottom_right"
        task.width = 1920
        task.height = 1080
        task.box_of_screen.side_effect = lambda *bounds: bounds
        state = {"page": initial_page, "done": already_done}
        clicks = []

        def matches(pattern, text):
            return bool(pattern.search(text)) if isinstance(pattern, re.Pattern) else pattern == text

        def click_ocr(*, match, **kwargs):
            labels = {"tabs": "" if missing_tab else "上栽培", "overview": "前往", "plant": "浇灌"}
            label = labels[state["page"]]
            if not matches(match, label):
                return False
            clicks.append(label)
            if state["page"] == "tabs":
                state["page"] = "overview" if overview else "plant"
            elif state["page"] == "overview":
                state["page"] = "plant"
            else:
                state["done"] = succeeds
            return True

        def ocr(*, match, box, **kwargs):
            if box == (0.13, 0.16, 0.87, 0.82):
                label = {"tabs": "逸趣事件", "overview": overview_text, "plant": "浇灌"}[state["page"]]
                return matches(match, label)
            if state["page"] == "overview":
                return matches(match, overview_text)
            if state["page"] != "plant":
                return False
            # 按钮中心取自 issue #80 日志；次数坐标为旧框下方的模拟样本。
            if box == "right":
                return [SimpleNamespace(x=1520, y=568, width=60, height=30)] if matches(match, "浇灌") else []
            left, top, right, bottom = box
            labels = [(1550, 660, "1/1" if state["done"] else "0/1"), (1760, 660, "1/1")]  # 施肥始终已完成
            return [
                SimpleNamespace(name=text)
                for x, y, text in labels
                if left <= x / task.width <= right and top <= y / task.height <= bottom and matches(match, text)
            ]

        task._ensure_activity_panel.side_effect = lambda: ensure_panel(task)
        task.wait_click_ocr.side_effect = click_ocr
        task.wait_ocr.side_effect = ocr
        return task, clicks

    def test_unrelated_go_button_skips_watering(self):
        """Verify unrelated go button skips watering."""
        task, clicks = self.make_task(initial_page="overview", missing_tab=True, overview_text="前往")
        self.assertEqual("待核查", water_flowers(task))
        self.assertEqual([], clicks)

    def test_already_watered_does_not_click_again(self):
        task, clicks = self.make_task(already_done=True)
        self.assertTrue(water_flowers(task))
        self.assertEqual(["上栽培"], clicks)
        task.back.assert_called_once()

    def test_click_without_updated_count_is_failure(self):
        task, _ = self.make_task(succeeds=False)
        self.assertFalse(water_flowers(task))
        task.back.assert_called_once()


class WaterIntegrationTest(unittest.TestCase):

    def test_water_runs_after_food_and_propagates_failure(self):
        task = Mock()
        task.config = {"活动层浇花": True}
        events = []
        task.is_free_layer.return_value = True
        task.do_food_flow.side_effect = lambda **kw: events.append("food") or True
        task.water_flowers.side_effect = lambda: events.append("water") or False
        self.assertIs(False, ns["free_time_layer"](task))
        self.assertEqual(["food", "food", "water"], events)

    def test_drink_confirm_failure_warns_and_continues(self):
        task = Mock()
        task.config = {"活动层浇花": True}
        task.is_free_layer.return_value = True
        task.do_food_flow.side_effect = ["confirm", True]
        task.water_flowers.return_value = True

        self.assertIs(False, ns["free_time_layer"](task))
        task.log_warning.assert_called_once()
        self.assertIn("确认", task.log_warning.call_args.args[0])
        self.assertEqual(2, task.do_food_flow.call_count)
        task.water_flowers.assert_called_once()
