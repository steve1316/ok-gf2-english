"""复现助战误点装饰文字、详情遮挡和未入队仍开战；设备操作用状态桩替代。"""

import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import win32api


def load_methods(path, class_name):
    """Load production methods without initializing the game runtime."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    namespace = {
        "re": re,
        "cv2": cv2,
        "win32api": win32api,
        "win32gui": SimpleNamespace(ClientToScreen=lambda hwnd, point: point),
    }
    methods = [
        n
        for n in cls.body
        if isinstance(n, ast.FunctionDef)
        and n.name != "__init__"
        and (class_name != "BaseGfTask" or n.name == "auto_battle")
    ]
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


root = Path(__file__).resolve().parents[1]
battle = load_methods(root / "src/tasks/daily/daily_battle_mixin.py", "DailyBattleMixin")
base = load_methods(root / "src/core/BaseGfTask.py", "BaseGfTask")


def matched(pattern, text):
    """Match fixture labels using OCR pattern forms."""
    if isinstance(pattern, (list, tuple)):
        return any(matched(p, text) for p in pattern)
    return bool(pattern.search(text)) if isinstance(pattern, re.Pattern) else pattern == text


class AssistDevice:
    def __init__(self, available=True, filter_readable=True, detail=False, confirm=True, candidates=None):
        """Initialize isolated candidate and page state."""
        self.roles_dict = {"物理": ["威玛西娜"], "酸蚀": ["可露凯"], "浊刻": ["春田", "托洛洛"]}
        self.box = SimpleNamespace(top_right="top", bottom_right="bottom", bottom="bottom")
        self.page = "detail" if detail else "team"
        self.available = available
        self.filter_readable = filter_readable
        self.confirm = confirm
        self.attr = "物理"
        self.clicked = []
        self.battles = 0
        self.errors = []
        self.candidates = candidates
        self.chosen = None
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def __getattr__(self, name):
        """Bind production methods to the isolated device."""
        if name in battle:
            return battle[name].__get__(self, type(self))
        raise AttributeError(name)

    def box_of_screen(self, *bounds):
        """Retain screen bounds for fixture OCR calls."""
        return bounds

    def info_set(self, *args):
        """Ignore UI status updates in the isolated device."""
        pass

    def log_info(self, *args, **kwargs):
        """Ignore informational runtime logs in the isolated device."""
        pass

    def log_warning(self, *args, **kwargs):
        """Ignore runtime warnings in the isolated device."""
        pass

    def log_error(self, message, **kwargs):
        """Record errors for assertions on aborted selection."""
        self.errors.append(message)

    def screenshot(self, *args, **kwargs):
        """Avoid producing real screenshots during isolated tests."""
        pass

    def sleep(self, *args):
        """Avoid real delays or trigger cancellation in the hover fixture."""
        pass

    def _scroll_chenyan_list(self, count):
        """Keep the fixture stationary unless the test overrides scrolling."""
        pass

    def get_role_by_name(self, name):
        """Resolve fixture role attributes without loading game assets."""
        return next((attr for attr, names in self.roles_dict.items() if name in names), None)

    def click_relative(self, x, y, **kwargs):
        """Simulate attribute selection at observed fallback positions."""
        if self.page == "list" and 0.24 < y < 0.29 and 0.37 < x < 0.45:
            self.attr = "燃烧"
        elif self.page == "list" and 0.24 < y < 0.29 and 0.65 < x < 0.72:
            self.attr = "酸蚀"

    def visible(self):
        """Return OCR labels for the current simulated page."""
        if self.page == "detail":
            return ["火控预演方案", "作战效能", "OTs-14"]
        if self.page == "duplicate":
            return ["确认"]
        if self.page == "joined":
            return ["确定"] if self.confirm else []
        if self.page == "card":
            return ["入队"]
        if self.page == "list":
            labels = ["班组助战", "NMU", "庆", "😂"]
            if self.filter_readable:
                labels.extend(self.roles_dict)
            if self.available and self.attr == "酸蚀":
                labels.extend(self.candidates or ["可露凯"])
            return labels
        return ["助战"]

    def ocr(self, *args, match=None, **kwargs):
        """Return fixture boxes matching the visible page and requested text."""
        if match is None:
            match = re.compile(".*")
        labels = self.visible()
        if args and args[1] >= 0.31:
            labels = [text for text in labels if text not in ("班组助战", "NMU", "庆", "😂", *self.roles_dict)]
        return [
            SimpleNamespace(name=text, x=index * 300, y=720, width=80, height=30)
            for index, text in enumerate(labels)
            if matched(match, text)
        ]

    def wait_ocr(self, *args, **kwargs):
        """Read the fixture page without real polling."""
        return self.ocr(*args, **kwargs)

    def wait_click_ocr(self, *args, match=None, **kwargs):
        """Find a fixture button and apply its page transition."""
        boxes = self.ocr(match=match)
        if not boxes:
            if kwargs.get("raise_if_not_found"):
                raise RuntimeError("button missing")
            return []
        self.click(boxes[0])
        return boxes

    def click(self, target, **kwargs):
        """Apply the selected fixture button or candidate transition."""
        if isinstance(target, list):
            target = target[0]
        name = target.name
        self.clicked.append(name)
        if name == "助战":
            self.page = "list"
        elif name in self.roles_dict:
            self.attr = name
        elif name in (self.candidates or ["可露凯"]):
            self.chosen = name
            self.page = "card"
        elif name == "入队":
            self.page = "duplicate" if self.chosen == "春田" else "joined"
        elif name == "确定":
            self.page = "battle"
        elif name in ("NMU", "庆", "😂"):
            self.page = "detail"

    click_box = click

    def back(self, **kwargs):
        """Close fixture details or a modal and return to the list."""
        self.page = "list"

    def auto_battle(self, *args):
        """Record battle starts without interacting with the game."""
        self.battles += 1


class ChenyanAssistTest(unittest.TestCase):
    def test_ots14_precedes_available_weimaxi_na_across_attributes(self):
        """Verify ots14 precedes available weimaxi na across attributes."""
        task = AssistDevice(candidates=["威玛西娜", "OTs-14"])
        original_visible = task.visible
        task.visible = lambda: (
            original_visible() + ["威玛西娜"] if task.page == "list" and task.attr == "物理" else original_visible()
        )
        self.assertTrue(task.choose_chenyan(2))
        self.assertEqual("OTs-14", task.chosen)
        self.assertNotIn("威玛西娜", task.clicked)

    def test_conflict_with_unreadable_empty_attribute_continues_to_next_attribute(self):
        """Cancel a duplicate on an empty OCR page, then join another attribute."""
        task = AssistDevice(filter_readable=False, candidates=["可露凯", "新助战"])
        cancelled = []
        original_visible = task.visible
        original_click = task.click
        original_wait_click = task.wait_click_ocr

        def visible():
            """Model visible."""
            if task.page != "list":
                return original_visible()
            names = ["班组助战", "NMU", "庆", "😂"]
            if task.attr == "酸蚀" and not cancelled:
                names.append("可露凯")
            elif task.attr == "燃烧":
                names.append("新助战")
            return names

        def click(target, **kwargs):
            """Model click."""
            original_click(target, **kwargs)
            if task.clicked[-1] == "入队" and task.chosen == "可露凯":
                task.page = "duplicate"

        def wait_click(*args, match=None, **kwargs):
            """Model wait click."""
            if match == "取消" and task.page == "duplicate":
                cancelled.append(True)
                task.page = "list"
                return [SimpleNamespace(name="取消")]
            return original_wait_click(*args, match=match, **kwargs)

        task.visible = visible
        task.click = click
        task.click_box = click
        task.wait_click_ocr = wait_click
        self.assertIs(True, task.choose_chenyan(1))
        self.assertTrue(cancelled)
        self.assertEqual("新助战", task.chosen)
        self.assertEqual(1, task.battles)
        self.assertEqual([], task.errors)

    def test_same_role_and_slot_on_different_cards_keeps_searching(self):
        """Repeated role labels must not hide a target on a later page."""
        for empty_ocr in (False, True):
            with self.subTest(empty_ocr=empty_ocr):
                task = AssistDevice()
                page = [0]
                target = SimpleNamespace(name="妮基塔")

                def scroll(count):
                    """Change card pixels while preserving OCR names and slots."""
                    page[0] += 1
                    task.frame[300:450, 300:450] = 100 * page[0]

                task._scroll_chenyan_list = scroll
                task.ocr = lambda *args, **kwargs: (
                    [target] if page[0] == 2 else ([] if empty_ocr else [SimpleNamespace(name="春田", x=700, y=400)])
                )
                self.assertIs(target, task._find_chenyan_assist("妮基塔"))
                self.assertEqual(2, page[0])

    def test_small_capture_noise_still_stops_at_bottom(self):
        """Small pixel noise must not turn a stationary list into 100 scrolls."""
        task = AssistDevice()
        scrolls = []
        task.ocr = lambda *args, **kwargs: [SimpleNamespace(name="春田", x=700, y=400)]

        def scroll(count):
            """Model minor capture noise on the same cards."""
            scrolls.append(count)
            task.frame[:] = 2

        task._scroll_chenyan_list = scroll
        self.assertIsNone(task._find_chenyan_assist("妮基塔"))
        self.assertEqual([1], scrolls)

    def test_named_assist_searches_lower_pages_and_stops_when_found(self):
        """Verify named assist searches lower pages and stops when found."""
        task = AssistDevice()
        task.page = "list"
        page = [0]
        scrolls = []

        def scroll(count):
            """Advance the fixture page so search can observe new candidates."""
            scrolls.append(count)
            page[0] += 1

        task._scroll_chenyan_list = scroll
        target = SimpleNamespace(name="妮基塔")
        task.ocr = lambda *args, **kwargs: (
            [target] if page[0] == 2 else [SimpleNamespace(name="春田", x=700, y=900 - page[0] * 100)]
        )
        self.assertIs(target, battle["_find_chenyan_assist"](task, "妮基塔"))
        self.assertEqual([1, 1], scrolls)

    def test_duplicate_modal_over_list_is_not_a_usable_list(self):
        """Verify duplicate modal over list is not a usable list."""
        task = AssistDevice()
        task.visible = lambda: ["班组助战", "物理", "浊刻", "队伍中有相同角色，是否进行替换", "确认", "取消"]
        self.assertFalse(battle["_is_chenyan_list"](task))

    def test_paused_search_sends_no_mouse_input(self):
        """Verify paused search sends no mouse input."""
        task = AssistDevice()
        task.executor = SimpleNamespace(paused=True)
        scrolls = []
        task._scroll_chenyan_list = scrolls.append
        self.assertIsNone(battle["_find_chenyan_assist"](task, "妮基塔"))
        self.assertEqual([], scrolls)

    def test_no_available_assist_never_clicks_decoration_or_starts_battle(self):
        """Verify no available assist never clicks decoration or starts battle."""
        task = AssistDevice(available=False)
        self.assertIs(False, battle["choose_chenyan"](task, 1))
        self.assertEqual(0, task.battles)
        self.assertFalse(set(task.clicked) & {"NMU", "庆", "😂"})

    def test_details_are_closed_before_trying_next_visible_role(self):
        """Verify details are closed before trying next visible role."""
        task = AssistDevice()
        task.page = "list"
        task.click = lambda target, **kwargs: setattr(task, "page", "detail")
        self.assertFalse(battle["_try_chenyan_assist"](task, SimpleNamespace(name="OTs-14"), set()))
        self.assertEqual("list", task.page)

    def test_start_timeout_reports_state_instead_of_none_subscript(self):
        """Verify start timeout reports state instead of none subscript."""
        task = SimpleNamespace(
            box=SimpleNamespace(bottom="bottom"),
            info_set=lambda *args: None,
            skip_dialogs=lambda **kwargs: None,
        )
        with self.assertRaisesRegex(RuntimeError, "作战|战斗"):
            base["auto_battle"](task)


if __name__ == "__main__":
    unittest.main()
