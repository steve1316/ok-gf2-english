# Test case
"""DailyTaskRunner 编排器的等价性测试。

不依赖设备与 ok-script 运行时，用桩对象验证执行顺序、开关跳过、失败标记与异常传播。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.tasks.DailyTaskRunner import DailyTaskRunner


class StubTask:
    """最小可用的 task 桩，只实现编排器会调用的方法。"""

    def __init__(self, config):
        self.config = config
        self.calls = []
        self.logs = []
        self.infos = {}
        self.screenshots = []

    def tr(self, message):
        return message

    def log_info(self, message, notify=False, **kwargs):
        self.logs.append((message, notify))

    log_warning = log_info

    def info_set(self, key, value):
        self.infos[key] = value

    def screenshot(self, name=None, **kwargs):
        self.screenshots.append(name)

    def ensure_main(self, **kwargs):
        self.calls.append(("ensure_main", kwargs))


def build_plan(stub, results):
    """构造任务清单，results 为 {任务名: 返回值} 或 {任务名: 抛出的异常实例}。"""

    def make_func(key):
        def func():
            stub.calls.append(("run", key))
            value = results.get(key)
            if isinstance(value, BaseException):
                raise value
            return value

        return func

    return [
        ("社区每日", make_func("社区每日")),
        ("ensure_main", make_func("ensure_main")),
        ("邮件", make_func("邮件")),
        ("自动刷体力", make_func("自动刷体力")),
        ("竞技场", make_func("竞技场")),
    ]


ALL_ON = {"社区每日": True, "邮件": True, "自动刷体力": True, "竞技场": True}


class TestDailyTaskRunner(unittest.TestCase):
    def executed(self, stub):
        return [name for kind, name in stub.calls if kind == "run"]

    def test_all_success_keeps_order(self):
        stub = StubTask(dict(ALL_ON))
        runner = DailyTaskRunner(stub, build_plan(stub, {}))
        runner.run()
        self.assertEqual(
            self.executed(stub),
            ["社区每日", "ensure_main", "邮件", "自动刷体力", "竞技场"],
        )
        self.assertEqual(runner.task_status["success"], ["社区每日", "ensure_main", "邮件", "自动刷体力", "竞技场"])
        self.assertEqual(runner.task_status["failed"], [])
        self.assertEqual(runner.task_status["skipped"], [])
        self.assertEqual(runner.final_summary["status"], "完成")
        self.assertIn(("日常完成!", True), stub.logs)

    def test_exception_marks_failure_and_continues(self):
        stub = StubTask(dict(ALL_ON))
        runner = DailyTaskRunner(stub, build_plan(stub, {"邮件": RuntimeError("boom")}))
        runner.run()
        self.assertEqual(self.executed(stub), ["社区每日", "ensure_main", "邮件", "自动刷体力", "竞技场"])
        self.assertEqual(runner.final_summary["status"], "部分失败")
        self.assertEqual(runner.task_status["failed"], ["邮件"])
        self.assertIn("boom", runner.failure_details[""]["邮件"])
        self.assertIn("DailyTask_FailTask_邮件", stub.screenshots)


if __name__ == "__main__":
    unittest.main()
