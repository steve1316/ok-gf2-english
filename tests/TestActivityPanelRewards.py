import ast
import re
import unittest
from pathlib import Path
from unittest.mock import Mock

source = Path(__file__).resolve().parents[1] / "src/tasks/daily/daily_activity_mixin.py"
node = next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef))
methods = [
    n
    for n in node.body
    if isinstance(n, ast.FunctionDef)
    and n.name in ("_ensure_activity_panel", "_claim_activity_panel_rewards", "free_time_layer")
]
ns = {"re": re}
exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"), ns)
claim_rewards = ns["_claim_activity_panel_rewards"]
free_time_layer = ns["free_time_layer"]


class ActivityPanelRewardRegressionTest(unittest.TestCase):

    def test_claims_all_visible_rewards_and_closes_each_popup(self):
        task = Mock()
        task.box_of_screen.side_effect = lambda *bounds: bounds
        task.wait_click_ocr.side_effect = [object(), object(), False]

        self.assertTrue(claim_rewards(task))
        self.assertEqual(3, task.wait_click_ocr.call_count)
        self.assertEqual(2, task.wait_pop_up.call_count)
        for call in task.wait_pop_up.call_args_list:
            self.assertEqual({"time_out": 6, "count": 1}, call.kwargs)
        claim_pattern = task.wait_click_ocr.call_args_list[0].kwargs["match"]
        self.assertIsNotNone(claim_pattern.fullmatch("一键领取"))

    def test_missing_first_character_in_claim_button_is_accepted(self):
        """Verify missing first character in claim button is accepted."""
        task = Mock()
        task.box_of_screen.side_effect = lambda *bounds: bounds
        state = {"claimed": False}

        def click(*, match, **kwargs):
            """Apply the selected fixture button or candidate transition."""
            if not state["claimed"] and match.fullmatch("键领取"):
                state["claimed"] = True
                return True
            return False

        task.wait_click_ocr.side_effect = click
        self.assertTrue(claim_rewards(task))
        self.assertTrue(state["claimed"])


if __name__ == "__main__":
    unittest.main()
