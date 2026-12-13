import unittest
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

from src.tasks.daily.daily_reward_mixin import DailyRewardMixin

claim = DailyRewardMixin._claim_xunlu_rewards
namespace = {
    name: getattr(DailyRewardMixin, name)
    for name in ("xunlu", "_claim_xunlu_rewards", "_xunlu_no_reward_status", "_record_xunlu_result")
}


class XunluOutcomeTest(unittest.TestCase):
    def task(self, action=True, reward=True, page_ok=True):
        """Model task."""
        task = Mock()
        task.box_of_screen.side_effect = lambda *bounds: bounds
        # optional new-season entry, daily tab, daily claim, reward claim
        task.wait_click_ocr.side_effect = [False, True, False, True]
        task._switch_xunlu_rewards_page.return_value = page_ok
        task.wait_ocr.return_value = True
        task._xunlu_no_reward_status.return_value = action
        task._claim_xunlu_rewards.return_value = reward
        task._record_xunlu_result.side_effect = lambda name, result: namespace["_record_xunlu_result"](
            task, name, result
        )
        return task

    def test_real_failure_takes_precedence(self):
        """Verify real failure takes precedence."""
        for action, reward in [(False, True), (True, False), ("待核查", False)]:
            task = self.task(action=action, reward=reward)
            self.assertIs(False, namespace["xunlu"](task))

    def test_daily_button_persists_after_click_is_failure(self):
        """Verify daily button persists after click is failure."""
        task = self.task()
        task.wait_click_ocr.side_effect = [False, True, True, True]
        self.assertIs(False, namespace["xunlu"](task))
        task._record_xunlu_result.assert_any_call("巡录奖励", True)

    def test_wrong_reward_page_is_failure(self):
        """Verify wrong reward page is failure."""
        task = self.task()
        task.wait_click_ocr.side_effect = [False, True, False, False]
        task.wait_ocr.side_effect = [True, True, False]
        self.assertIs(False, namespace["xunlu"](task))

    def test_no_reward_requires_explicit_whole_page_notice(self):
        """Verify no reward requires explicit whole page notice."""
        for label in ("已全部领取", "暂无可领取奖励"):
            task = Mock()
            task.ocr.side_effect = [
                [SimpleNamespace(name=name) for name in ("每日行动", "沿途行动", "5/5", label) if name],
                [SimpleNamespace(name=name) for name in ("每日行动", "沿途行动", "5/5", label) if name],
            ]
            task.box_of_screen.side_effect = lambda *bounds: bounds
            self.assertEqual("当前无可领取项", namespace["_xunlu_no_reward_status"](task, "action"))
        for label in ("已领取", "每日行动", ""):
            task = Mock()
            task.ocr.side_effect = [
                [SimpleNamespace(name=name) for name in ("每日行动", "沿途行动", label) if name],
                [SimpleNamespace(name=name) for name in ("每日行动", "沿途行动", label) if name],
            ]
            task.box_of_screen.side_effect = lambda *bounds: bounds
            self.assertEqual("待核查", namespace["_xunlu_no_reward_status"](task, "action"))

    def test_popup_with_completion_notice_records_uncertain_and_saves_evidence(self):
        """奖励弹窗与已领完提示重叠时保留两类页面的待核查现场。"""
        for expected_page, name in (("action", "每日行动"), ("reward", "巡录奖励")):
            with self.subTest(expected_page=expected_page):
                task = self.task()
                action_page = ["每日行动", "沿途行动", "5/5", "已全部领取"]
                reward_page = ["大奖预览", "通行证", "70/100", "已全部领取", "获得道具"]
                if expected_page == "action":
                    task.ocr.side_effect = [[SimpleNamespace(name=n) for n in [*action_page, "获得道具"]]] * 2
                else:
                    task.wait_click_ocr.side_effect = [False, True, False, False]
                    task.ocr.side_effect = [
                        [SimpleNamespace(name=n) for n in page]
                        for page in (action_page, action_page, reward_page, reward_page)
                    ]
                task._xunlu_no_reward_status.side_effect = MethodType(namespace["_xunlu_no_reward_status"], task)

                self.assertEqual("待核查", namespace["xunlu"](task))
                task.info_set.assert_any_call(name, "待核查：缺少领取结果证据")
                task.screenshot.assert_called_once_with(f"Xunlu_Uncertain_{name}")


class RewardEvidenceTest(unittest.TestCase):
    def task(self, names):
        """Model task."""
        task = Mock()
        task.wait_ocr.side_effect = [[SimpleNamespace(name=n)] if n else [] for n in names]
        task.wait_click_ocr.return_value = True
        return task

    def test_missing_evidence_is_uncertain(self):
        """Verify missing evidence is uncertain."""
        task = self.task(["领取奖励", None])
        self.assertEqual("待核查", claim(task))


class NoClaimableRewardTest(unittest.TestCase):
    def task(self, pages):
        """Model task."""
        task = Mock()
        task.box_of_screen.side_effect = lambda *bounds: bounds
        task.wait_ocr.return_value = []
        task.ocr.side_effect = [[SimpleNamespace(name=n) for n in page] for page in pages]
        return task

    def test_unrelated_full_screen_ratio_does_not_confirm_no_rewards(self):
        """页面标记与无关体力或数量比值不能证明奖励已经领完。"""
        for expected_page, markers in (
            ("action", ["每日行动", "沿途行动"]),
            ("reward", ["大奖预览", "通行证"]),
        ):
            for ratio in ("161/240", "5/5", "70/100"):
                with self.subTest(page=expected_page, ratio=ratio):
                    page = [*markers, ratio]
                    self.assertEqual(
                        "待核查",
                        DailyRewardMixin._xunlu_no_reward_status(self.task([page, page]), expected_page),
                    )

    def test_expected_page_must_match_both_ocr_passes(self):
        """Verify expected page must match both ocr passes."""
        action_page = ["每日行动", "沿途行动", "5/5"]
        reward_page = ["大奖预览", "通行证", "70/100"]
        self.assertEqual(
            "待核查",
            DailyRewardMixin._xunlu_no_reward_status(self.task([action_page, reward_page]), "action"),
        )
        self.assertEqual(
            "待核查",
            DailyRewardMixin._xunlu_no_reward_status(self.task([reward_page, action_page]), "reward"),
        )

    def test_reward_popup_overrides_completion_notice_in_either_ocr_pass(self):
        """任一轮存在奖励覆盖层时，背景的已领完提示不能确认成功。"""
        for expected_page, markers in (
            ("action", ["每日行动", "沿途行动", "5/5"]),
            ("reward", ["大奖预览", "通行证", "70/100"]),
        ):
            for notice in ("已全部领取", "全部已领取", "暂无可领取奖励", "无可领取奖励"):
                for popup in ("获得道具", "领取奖励", "拂晓之光补给包"):
                    for popup_pass in (0, 1):
                        with self.subTest(page=expected_page, notice=notice, popup=popup, popup_pass=popup_pass):
                            page = [*markers, notice]
                            pages = [page, page]
                            pages[popup_pass] = [*page, popup]
                            self.assertEqual(
                                "待核查",
                                DailyRewardMixin._xunlu_no_reward_status(self.task(pages), expected_page),
                            )
