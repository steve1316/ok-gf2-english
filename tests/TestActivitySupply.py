import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

source = Path(__file__).resolve().parents[1] / "src/tasks/daily/daily_activity_mixin.py"
task_class = next(
    node
    for node in ast.parse(source.read_text(encoding="utf-8")).body
    if isinstance(node, ast.ClassDef) and node.name == "DailyActivityMixin"
)
methods = [
    node
    for node in task_class.body
    if isinstance(node, ast.FunctionDef)
    and node.name
    in (
        "activities",
        "_collect_supply_activities",
        "_ensure_supply_menu",
        "_open_supply_activity",
        "_scroll_supply_menu",
        "_claim_supply_activity",
    )
]
namespace = {
    "re": re,
    "pop_ups": ["点击空白处关闭"],
}
exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"), namespace)


class SupplyScreen:
    activities = namespace["activities"]
    _collect_supply_activities = namespace["_collect_supply_activities"]
    _open_supply_activity = namespace["_open_supply_activity"]
    _claim_supply_activity = namespace["_claim_supply_activity"]
    _scroll_supply_menu = namespace["_scroll_supply_menu"]

    def is_adb(self):
        return False

    def __init__(self, entries=None, remaining=None):
        """Model init."""
        self.entries = entries if entries is not None else {2: "情报补给", 4: "战前补给"}
        self.remaining = remaining if remaining is not None else {"情报补给": 2, "战前补给": 1}
        self.box = SimpleNamespace(_activities="entry", right="right", bottom="bottom")
        self.menu_page = 5  # The game remembers where the user last scrolled.
        self.width, self.height = 2560, 1600
        self.hwnd = SimpleNamespace(hwnd=id(self))
        self.foreground = False
        self.activations = 0
        self.restores = 0
        self.physical_mouse = (1500, 800)
        self.hover_mouse = None
        self.ineffective_scrolls = []
        self.selected = None
        self.popup = False
        self.page_ok = True
        self.title_bounds = (0.345, 0.65, 0.495, 0.72)
        self.restore_page = True
        self.popup_ok = True
        self.stuck_button = False
        self.known_empty = True
        self.empty_text = "已领取"
        self.button_label = "领取"
        self.claims = []
        self.menu_checks = 0
        self.scrolls = []
        self.status = {}
        self.info_set = lambda key, value: self.status.update({key: value})
        self.log_info = Mock()
        self._ensure_supply_menu = Mock(return_value=True)
        self.sleep = Mock()
        self.ensure_main = Mock()
        self.executor = SimpleNamespace(interaction=SimpleNamespace(scroll=self.scroll))

    def scroll(self, x, y, count):
        """Model the public backend; native behavior is tested in TestForegroundScroll."""
        previous_foreground, previous_cursor = self.foreground, self.physical_mouse
        if not previous_foreground:
            self.activations += 1
        self.foreground = True
        self.move_to((x, y))
        try:
            self.do_scroll(x, y, count)
        finally:
            self.move_to(previous_cursor)
            self.foreground = previous_foreground
            if not previous_foreground:
                self.restores += 1

    def do_scroll(self, x, y, count):
        self.scroll_relative(x / self.width, y / self.height, count)

    def move_to(self, point):
        self.physical_mouse = point
        self.hover_mouse = point

    def box_of_screen(self, *bounds):
        """用归一化边界标识侧栏识别区域。"""
        return bounds

    def tr(self, message):
        """保持测试状态文案不变。"""
        return message

    def move_relative(self, x, y):
        """记录虚拟悬停点以验证滚轮的目标区域。"""
        self.hover_mouse = (int(self.width * x), int(self.height * y))

    def scroll_relative(self, x, y, count):
        """Model scroll relative."""
        self.scrolls.append((x, y, count))
        target = (int(self.width * x), int(self.height * y))
        if not self.foreground or self.physical_mouse != target or self.hover_mouse != target:
            self.ineffective_scrolls.append(count)
            return
        self.menu_page = 0 if count > 0 else self.menu_page + 1

    def wait_click_ocr(self, *, match, box, **kwargs):
        """仅在当前页面匹配入口或领取按钮时推进状态。"""
        if box == "entry":
            return True
        if isinstance(box, tuple):
            self.menu_checks += 1
            entry = self.entries.get(self.menu_page, "")
            if match.search(entry):
                self.selected = entry
                return True
            return False
        if box == "right" and self.remaining.get(self.selected, 0) and match.search(self.button_label):
            self.claims.append(self.selected)
            if not self.stuck_button:
                self.remaining[self.selected] -= 1
            self.popup = self.popup_ok
            return True
        return False

    def wait_ocr(self, *, match, box, **kwargs):
        """按当前补给页面、弹窗和领取状态提供证据。"""
        if isinstance(match, list):
            return self.popup
        if self.page_ok and match.search(self.selected or ""):
            bounds = (0.5, 0, 1, 1) if box == "right" else box
            left, top, right, bottom = self.title_bounds
            return bounds[0] <= left and bounds[1] <= top and bounds[2] >= right and bounds[3] >= bottom
        return self.known_empty and not self.remaining.get(self.selected, 0) and bool(match.search(self.empty_text))

    def wait_pop_up(self, **kwargs):
        """关闭奖励弹窗并模拟返回补给页。"""
        self.popup = False
        self.page_ok = self.restore_page


class ActivitySupplyTest(unittest.TestCase):
    def test_screenshot_title_left_of_midpoint_is_claimed(self):
        """正文标题在截图左半屏时仍能确认页面并领取。"""
        # 现场 3840×2160 截图的正文标题边界，侧栏在 x < 0.23。
        task = SupplyScreen()
        task.selected = "战前补给"
        self.assertIs(True, task._claim_supply_activity("战前补给"))
        self.assertEqual(["战前补给"], task.claims)

    def test_sidebar_title_alone_never_authorizes_claim(self):
        """只匹配到侧栏入口时禁止点击正文领取按钮。"""
        task = SupplyScreen()
        task.selected = "战前补给"
        task.title_bounds = (0.075, 0.36, 0.13, 0.40)
        self.assertEqual("待核查", task._claim_supply_activity("战前补给"))
        self.assertEqual([], task.claims)

    def test_finds_hidden_entries_and_claims_both_time_slots(self):
        """Verify finds hidden entries and claims both time slots."""
        task = SupplyScreen()
        self.assertIs(True, task.activities())
        self.assertEqual(["情报补给", "情报补给", "战前补给"], task.claims)
        self.assertEqual("已确认领取 2 次", task.status["情报补给"])
        self.assertEqual(2, sum(count > 0 for _, _, count in task.scrolls))
        self.assertGreater(task.menu_checks, 2)
        self.assertEqual([], task.ineffective_scrolls)
        self.assertFalse(task.foreground)
        self.assertEqual((1500, 800), task.physical_mouse)
        self.assertGreater(task.activations, 0)
        self.assertEqual(task.activations, task.restores)
        task.ensure_main.assert_called_once()

    def test_focus_interruption_reactivates_for_wheel(self):
        """A lost foreground must be reacquired before the next wheel event."""
        task = SupplyScreen()
        original = task.wait_click_ocr
        interrupted = False
        task.foreground = True

        def click(**kwargs):
            """Model click."""
            nonlocal interrupted
            result = original(**kwargs)
            if isinstance(kwargs["box"], tuple) and not interrupted:
                task.foreground = False
                interrupted = True
            return result

        task.wait_click_ocr = click
        self.assertIs(True, task.activities())
        self.assertGreater(task.activations, 0)
        self.assertEqual(task.activations, task.restores)
        self.assertEqual([], task.ineffective_scrolls)

    def test_missing_popup_stops_without_repeating_uncertain_click(self):
        """领取后弹窗缺失时停止重复操作并保留待核查。"""
        task = SupplyScreen(entries={2: "情报补给"})
        task.popup_ok = False
        self.assertEqual("待核查", task.activities())
        self.assertEqual(["情报补给"], task.claims)
        self.assertIn("未确认奖励弹窗", task.status["情报补给"])

    def test_already_claimed_is_never_clicked_as_claim(self):
        """完整匹配领取按钮，排除已领取文字。"""
        task = SupplyScreen(entries={2: "情报补给"}, remaining={"情报补给": 2})
        task.button_label = "已领取"
        task.wait_ocr = lambda *, match, **kwargs: (
            not isinstance(match, list) and bool(match.search("情报补给") or match.search("已领取"))
        )
        self.assertIs(True, task.activities())
        self.assertEqual([], task.claims)

    def test_countdown_state_is_known_empty(self):
        """领取冷却倒计时应视为已确认的不可领取状态。"""
        task = SupplyScreen(entries={2: "情报补给"}, remaining={"情报补给": 0})
        task.empty_text = "02:54:28后可领取"
        self.assertIs(True, task.activities())
        self.assertEqual([], task.claims)
        self.assertEqual("已领取或未到领取时间", task.status["情报补给"])

    def test_persistent_button_does_not_loop_forever(self):
        """领取按钮不消失时限制重复次数。"""
        task = SupplyScreen(entries={2: "情报补给"})
        task.stuck_button = True
        self.assertEqual("待核查", task.activities())
        self.assertEqual(10, len(task.claims))


class SupplyMenuVerificationTest(unittest.TestCase):
    def check_menu(self, menu, home=()):
        """用实际匹配词过滤 OCR，避免桩忽略正则掩盖识别错误。"""
        task = Mock()
        task.box.right = "right"
        task.box_of_screen.side_effect = lambda *args: args
        task.wait_until.side_effect = lambda predicate, **kw: predicate()

        def ocr(*, box, match):
            """返回经过生产正则或主页匹配词筛选的识别框。"""
            texts = home if box == "right" else menu
            return [
                SimpleNamespace(name=text)
                for text in texts
                if (any(word in text for word in match) if isinstance(match, list) else match.search(text))
            ]

        task.ocr.side_effect = ocr
        return namespace["_ensure_supply_menu"](task), task

    def test_arbitrary_chinese_text_does_not_confirm_menu(self):
        """主页文字漏读时任意中文也不能充当列表证据。"""
        self.assertFalse(self.check_menu(["任意文字"])[0])

    def test_one_home_label_rejects_even_specific_menu_evidence(self):
        """一个主页标签仍是反证，不能把点击失败报告成活动缺席。"""
        for menu in (["任意文字"], ["情报补给"], ["新手", "活动"]):
            with self.subTest(menu=menu):
                result, task = self.check_menu(menu, ["整备室"])
                self.assertFalse(result)
                task.screenshot.assert_called_once_with("supply_menu_not_open")


if __name__ == "__main__":
    unittest.main()
