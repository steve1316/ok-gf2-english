# Test case
"""汇总 txt 生成模块的测试。

不依赖设备与 ok-script 运行时，用桩任务 + DailyTaskRunner 驱动，落到临时目录验证文件内容。
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from src.tasks.daily_summary import create_task_summary_report
from src.tasks.DailyTaskRunner import DailyTaskRunner


class StubTask:
    def __init__(self, config, name="一键日常"):
        self.config = config
        self.name = name
        self.calls = []
        self.logs = []
        self.screenshots = []

    def tr(self, message):
        return message

    def log_info(self, message, notify=False, **kwargs):
        self.logs.append((message, notify))

    log_warning = log_info

    def info_set(self, key, value):
        pass

    def screenshot(self, name=None, **kwargs):
        self.screenshots.append(name)

    def ensure_main(self, **kwargs):
        pass


def build_plan(stub, results):
    def make_func(key):
        def func():
            stub.calls.append(key)
            value = results.get(key)
            if isinstance(value, BaseException):
                raise value
            return value

        return func

    return [
        ("邮件", make_func("邮件")),
        ("自动刷体力", make_func("自动刷体力")),
        ("竞技场", make_func("竞技场")),
    ]


ALL_ON = {"邮件": True, "自动刷体力": True, "竞技场": True}


class TestSummaryReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="okgf2_summary_test_")
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def read_report(self, path):
        return path.read_text(encoding="utf-8")

    def test_failure_report_contains_details(self):
        stub = StubTask(dict(ALL_ON))
        runner = DailyTaskRunner(stub, build_plan(stub, {"邮件": False}))
        runner.run()
        path = create_task_summary_report(stub, self.tmp, runner.final_summary)

        content = self.read_report(path)
        self.assertIn("执行状态: 部分失败", content)
        self.assertIn("失败任务:", content)
        self.assertIn("失败消息:", content)
        self.assertIn("任务返回 False", content)

    def test_item_exception_report_preserves_failure_and_later_success(self):
        stub = StubTask(dict(ALL_ON))
        runner = DailyTaskRunner(stub, build_plan(stub, {"自动刷体力": RuntimeError("滚动失败")}))
        runner.run()
        path = create_task_summary_report(stub, self.tmp, runner.final_summary)
        content = self.read_report(path)
        self.assertIn("执行状态: 部分失败", content)
        self.assertIn("滚动失败", content)
        self.assertEqual(stub.calls, ["邮件", "自动刷体力", "竞技场"])
        self.assertIn("竞技场", runner.task_status["success"])

    def test_old_files_are_cleaned_up(self):
        stub = StubTask(dict(ALL_ON))
        runner = DailyTaskRunner(stub, build_plan(stub, {}))
        runner.run()

        target_dir = self.tmp / "ok-gf2" / stub.name
        target_dir.mkdir(parents=True, exist_ok=True)
        stale = target_dir / "stale.txt"
        stale.write_text("old", encoding="utf-8")
        old_mtime = time.time() - (10 * 24 * 3600)
        os_utime_applied = False
        try:
            import os

            os.utime(stale, (old_mtime, old_mtime))
            os_utime_applied = True
        except Exception:
            pass

        create_task_summary_report(stub, self.tmp, runner.final_summary)
        if os_utime_applied:
            self.assertFalse(stale.exists(), "超过保留天数的旧汇总应被清理")


if __name__ == "__main__":
    unittest.main()
