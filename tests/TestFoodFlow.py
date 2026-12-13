"""用可见页面和弹窗状态验证吃饭，不发送游戏输入。"""

import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

source = Path(__file__).resolve().parents[1] / "src/tasks/daily/daily_activity_mixin.py"
task_class = next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef))
method = next(n for n in task_class.body if isinstance(n, ast.FunctionDef) and n.name == "do_food_flow")
namespace = {"re": re}
exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
base_source = source.parents[2] / "core/BaseGfTask.py"
base_tree = ast.parse(base_source.read_text(encoding="utf-8"))
base_methods = [n for n in ast.walk(base_tree) if isinstance(n, ast.FunctionDef) and n.name == "_confirm_meal_result"]
exec(compile(ast.Module(body=base_methods, type_ignores=[]), str(base_source), "exec"), namespace)


class FoodScreen:
    do_food_flow = namespace["do_food_flow"]
    if "_confirm_meal_result" in namespace:
        _confirm_meal_result = namespace["_confirm_meal_result"]

    def __init__(self, *, overwrite=True, drink=False):
        """初始化菜品覆盖、邀请和饮品流程的可见状态。"""
        self.state = "entry"
        self.overwrite = overwrite
        self.drink = drink
        self.prompt = "同名菜品已生效，番茄鱼汤可能覆盖已生效菜品，是否确认继续"
        self.confirm_label = "确认"
        self.prompt_position = (0.50, 0.45)
        self.confirm_position = (0.62, 0.65)
        self.confirm_works = True
        self.dismiss_frames = 0
        self.invite_present = True
        self.extra_present = True
        self.entry_present = True
        self.main_present = True
        self.clicks = []
        self.unsafe_clicks = []
        self.screenshots = []
        self.dialogs_skipped = False
        self.result_clicks_dropped = 0
        self.result_confirm_label = "确认"
        self.reward_popup = False
        self.hud_present = True
        self.warnings = []
        self.box = SimpleNamespace(bottom_right="bottom_right", bottom="bottom")

    def box_of_screen(self, *bounds):
        """以归一化边界表示识别区域。"""
        return bounds

    def _skip_active_food_buff(self, next_match=None):
        """模拟无重复饮食提示时继续当前流程。"""
        return None

    def _confirm_drink_result(self):
        """模拟点击饮品结果页确认并返回活动层。"""
        return self.wait_click_ocr(match=re.compile(r"^\s*确\s*认\s*$"), box=self.box.bottom)

    def visible(self):
        """返回当前页面可见文字，关闭动画期间保留弹窗。"""
        return {
            "entry": ["茶歇一刻" if self.drink else "美味烹调"] if self.entry_present else [],
            "menu": ["制作" if self.drink else "下一步"] if self.main_present else [],
            "overwrite": [self.prompt, "取消", self.confirm_label],
            "invite": ["确认邀请"] if self.invite_present else [],
            "extra": ["确认"] if self.extra_present else [],
            "drink_confirm": ["确认"],
            "result": ["用餐效果", "前往战役", self.result_confirm_label],
            "reward": ["点击空白处关闭"],
            "finished": ["Esc", "P", "M", "F1", "F2", "F3", "F4"] if self.hud_present else [],
        }["overwrite" if self.state == "closing" else self.state]

    @staticmethod
    def matches(match, text):
        """兼容生产流程使用的正则和字符串匹配。"""
        if isinstance(match, list):
            return any(FoodScreen.matches(item, text) for item in match)
        return bool(match.search(text)) if hasattr(match, "search") else match in text

    def wait_ocr(self, *, match=None, box=None, **kwargs):
        """推进关闭动画并按识别区域筛选当前可见文字。"""
        if self.state == "closing":
            if self.dismiss_frames:
                self.dismiss_frames -= 1
            else:
                self.state = "invite"
        labels = self.visible()
        if self.state in ("overwrite", "closing") and isinstance(box, tuple):
            labels = [
                label
                for label in labels
                if box[0] <= (self.prompt_position if label == self.prompt else self.confirm_position)[0] <= box[2]
                and box[1] <= (self.prompt_position if label == self.prompt else self.confirm_position)[1] <= box[3]
            ]
        if match is None:
            return labels
        return [label for label in labels if self.matches(match, label)]

    def ocr(self, **kwargs):
        """以同一状态模型提供即时文字识别结果。"""
        return self.wait_ocr(**kwargs)

    def wait_until(self, predicate, **kwargs):
        """在有限模拟帧内轮询条件，不执行真实等待。"""
        # 模拟有界轮询，每次调用推进一帧，不在测试中真实等待。
        return any(predicate() for _ in range(4))

    def click_with_key(self, key, result):
        """验证入口快捷键后进入菜单。"""
        assert self.state == "entry" and key == "alt"
        self.state = "menu"

    def wait_click_ocr(self, *, match, box=None, **kwargs):
        """只点击可见匹配项，并记录不受区域或精确匹配保护的覆盖确认。"""
        found = self.wait_ocr(match=match, box=box)
        if not found:
            return False
        label = found[0]
        self.clicks.append(label)
        if self.state == "menu":
            self.state = "drink_confirm" if self.drink else "overwrite" if self.overwrite else "invite"
        elif self.state == "overwrite":
            # 覆盖确认必须精确匹配，并限制在中央弹窗，不能点击取消/确认邀请。
            if not isinstance(box, tuple) or box[0] < 0.20 or box[2] > 0.80 or self.matches(match, "确认邀请"):
                self.unsafe_clicks.append(label)
            if re.sub(r"\s+", "", label) == "确认" and self.confirm_works:
                self.state = "closing" if self.dismiss_frames else "invite"
        elif self.state == "invite":
            self.state = "extra"
        elif self.state in ("extra", "drink_confirm"):
            self.state = "result"
        elif self.state == "result":
            if self.result_clicks_dropped:
                self.result_clicks_dropped -= 1
            else:
                self.state = "reward" if self.reward_popup else "finished"
        return True

    def skip_dialogs(self, **kwargs):
        """只允许已完成确认的结果页跳过对话。"""
        assert self.state == "result", "不能跳过尚未完成确认的流程"
        self.dialogs_skipped = True

    def wait_pop_up(self, **kwargs):
        """只关闭奖励弹窗，不把点击失败的用餐结果页当作奖励。"""
        if self.state == "reward":
            self.state = "finished"

    def is_free_layer(self, **kwargs):
        """活动层必须显示完整 HUD。"""
        return self.state == "finished" and self.hud_present

    def log_warning(self, message):
        self.warnings.append(message)

    log_error = log_warning

    def back(self, **kwargs):
        """将模拟页面返回入口以支持再次检查。"""
        self.state = "entry"

    def screenshot(self, name):
        """记录失败路径截图请求。"""
        self.screenshots.append(name)

    def run(self):
        """用吃饭或饮品参数执行真实 do_food_flow 方法。"""
        return self.do_food_flow(
            enter_func=lambda **kw: None,
            entry_match=re.compile("茶歇一刻" if self.drink else "美味烹调"),
            main_btn="制作" if self.drink else "下一步",
            second_btn="确认" if self.drink else "确认邀请",
            skip_end_match=["饮品加成" if self.drink else "前往战役"],
            need_extra_confirm=not self.drink,
            need_again_test=not self.drink,
        )


class FoodFlowTest(unittest.TestCase):
    def test_meal_result_retries_dropped_confirmation(self):
        """确认被识别和点击，但游戏未响应时，需要重新确认。"""
        task = FoodScreen(overwrite=False)
        task.result_clicks_dropped = 1
        self.assertIs(True, task.run())
        self.assertEqual("finished", task.state)
        self.assertEqual(3, task.clicks.count("确认"))

    def test_meal_result_stuck_is_failure(self):
        task = FoodScreen(overwrite=False)
        task.result_clicks_dropped = 100
        self.assertEqual("confirm", task.run())
        self.assertEqual("result", task.state)
        self.assertLessEqual(task.clicks.count("确认"), 4)
        self.assertIn("meal_result_blocked", task.screenshots)

    def test_existing_dish_overwrite_then_invitation_completes(self):
        """已有同名菜品时先确认覆盖，再完成邀请和结果确认。"""
        task = FoodScreen()
        self.assertIs(True, task.run())
        self.assertEqual(["下一步", "确认", "确认邀请", "确认", "确认"], task.clicks)
        self.assertEqual([], task.unsafe_clicks)
        self.assertTrue(task.dialogs_skipped)

    def test_unknown_confirmation_is_not_accepted(self):
        """未知购买提示不能授权点击确认。"""
        task = FoodScreen()
        task.prompt = "是否消耗晶条购买次数"
        self.assertEqual("confirm", task.run())
        self.assertEqual(["下一步"], task.clicks)
        self.assertFalse(task.dialogs_skipped)

    def test_background_confirmation_button_is_not_clicked(self):
        """中央弹窗之外的确认按钮不能被点击。"""
        task = FoodScreen()
        task.confirm_position = (0.90, 0.90)
        self.assertEqual("confirm", task.run())
        self.assertEqual(["下一步"], task.clicks)

    def test_overwrite_dialog_stuck_stops_after_one_confirmation(self):
        """覆盖弹窗卡住时仅点击一次并返回确认失败。"""
        task = FoodScreen()
        task.confirm_works = False
        self.assertEqual("confirm", task.run())
        self.assertEqual(["下一步", "确认"], task.clicks)
        self.assertFalse(task.dialogs_skipped)


if __name__ == "__main__":
    unittest.main()
