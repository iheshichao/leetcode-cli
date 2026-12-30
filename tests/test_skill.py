"""使用隔离工作目录和模拟响应，验证 Skill 脚本与 CLI 的契约。"""

import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from leetcode_cli.catalog import describe
from leetcode_cli.transport import Transport
from leetcode_cli.workspace import initialize
from tests.test_cli import FIXTURE, ROOT, invoke

SCRIPTS = ROOT / "skills" / "leetcode-skill" / "scripts"
notes = runpy.run_path(str(SCRIPTS / "notes.py"))
practice = runpy.run_path(str(SCRIPTS / "practice.py"))


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root = home / "solutions"
        self.enterContext(patch.dict(os.environ, LEETCODE_HOME=str(home)))
        (home / "config.toml").write_text(f'workspace = "{self.root}"\n')
        self.question = json.loads(FIXTURE.read_text())
        self.header = describe(self.question)
        self.path = self.root / "notes" / "101.md"
        self.http = self.enterContext(patch.object(Transport, "request"))
        self.enterContext(patch("leetcode_cli.cli.read_session", return_value={}))

    def note(self, *args, data="", status=0):
        if not isinstance(data, str):
            data = json.dumps(data)
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            patch.object(sys, "argv", ["notes.py", *args]),
            patch.object(sys, "stdin", io.StringIO(data)),
        ):
            result = notes["main"]()
        self.assertEqual(result, status, err.getvalue())
        self.assertEqual((out if status else err).getvalue(), "")
        return (err if status else out).getvalue()

    def start(self):
        self.note("start", data=self.header)
        return initialize(self.root, self.question, "python3")["source"]

    def result(self, kind, data, status=0):
        return self.note("result", "101", kind, "--lang", "python", data=data, status=status)

    def summary(self):
        return self.note("show", "101", "--summary")

    def test_read_only_lookup_updates_summary_and_keeps_earlier_round(self):
        self.assertIn("没有", self.note("show", "101", status=1))
        self.assertEqual(self.note("list"), "")
        self.assertFalse(self.root.exists())
        self.note("start", data=self.header)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIn("101", self.note("list", "--status", "已读题"))
        self.note("add", "101", "思路", "--brief", "求和", data="我的想法是遍历累加")
        self.assertIn("思考中", self.summary())
        self.note("add", "101", "方案", "--time", "O(n)", "--space", "O(1)", data="逐个相加")
        self.note("add", "101", "进度", data="空数组待确认")
        self.assertIn("已确定方案", self.summary())
        self.assertIn("空数组待确认", self.summary())
        self.assertNotIn("我的想法", self.summary())
        progress = self.note("show", "101", "--progress")
        self.assertIn("已确定方案", progress)
        for spoiler in ("逐个相加", "数组", "O(n)", "我的想法"):
            self.assertNotIn(spoiler, progress)
        self.assertIn("101", self.note("list", "--unfinished", "--unsubmitted"))
        self.note("add", "101", "复盘", "--review", data="需要重做")
        self.assertIn("101", self.note("list", "--status", "待复习"))
        self.note("redo", "101")
        self.assertIn("解题轮次：2", self.summary())
        self.assertNotIn("空数组待确认", self.summary())
        full = self.note("show", "101")
        for value in ("O(n)", "O(1)", "我的想法", "空数组待确认", "第 2 次解题"):
            self.assertIn(value, full)
        self.note("start", data=self.header)
        self.assertEqual(self.path.read_text(), full)
        self.http.assert_not_called()

    def test_discussion_preserves_completed_and_review_states_until_redo(self):
        self.start()
        self.http.side_effect = [{"submission_id": 501}, {"state": "SUCCESS", "status_code": 10}]
        self.result("submit", invoke("submit", "101", "--yes"))
        for state in ("已通过", "待复习"):
            if state == "待复习":
                self.note("add", "101", "复盘", "--review", data="稍后重做")
            for stage in ("方案", "纠错"):
                with self.subTest(state=state, stage=stage):
                    self.note("add", "101", stage, data=f"补充{stage}")
                    self.assertIn(f"学习状态：{state}", self.summary())
                    self.assertEqual(self.note("list", "--unfinished"), "")
        self.assertIn("最终方案：补充方案", self.summary())
        self.assertIn("易错点：补充纠错", self.summary())
        self.assertIn("本轮提交：通过", self.summary())
        self.note("redo", "101")
        self.assertIn("学习状态：已读题", self.summary())
        self.assertIn("101", self.note("list", "--unfinished"))

    def test_discussing_a_mistake_does_not_start_testing(self):
        self.note("start", data=self.header)
        self.note("add", "101", "思路", data="取第一个数")
        self.note("add", "101", "纠错", data="还要加上后面的数")
        self.assertIn("学习状态：思考中", self.summary())
        self.assertIn("易错点：还要加上后面的数", self.summary())

    def test_legacy_and_special_ids_preserve_edits(self):
        self.path.parent.mkdir(parents=True)
        text = "# 101. 样例求和\n\n[力扣原题](https://leetcode.cn/problems/sum-demo/)\n\n## 思路\n手写备注"
        self.path.write_text(text)
        self.assertEqual(self.note("show", "101"), text)
        self.assertEqual(self.path.read_text(), text)
        self.note("add", "101", "思路", data="新的想法")
        old = self.path.read_text()
        self.assertIn("手写备注", old)
        self.assertIn("新的想法", old)
        self.note("start", data={**self.header, "slug": "different", "url": "bad"}, status=1)
        self.note("add", "101", "进度", data="Authorization: placeholder", status=1)
        self.assertEqual(self.path.read_text(), old)
        for number, query in [("LCR 001", "lcr001"), ("面试题 01.01", "面试题01.01")]:
            self.note("start", data={**self.header, "id": number})
            self.assertIn(number, self.note("show", query))

    def test_local_test_failure_unknown_and_pass(self):
        source = Path(self.start())
        self.note("code", "101", "--lang", "python")
        self.assertIn("已实现", self.summary())
        source.with_name("cases.json").write_text('[{"args":[[4,5]]}]')
        self.result("test", invoke("test", "101"))
        self.assertIn("测试中", self.summary())
        self.assertEqual(self.note("list", "--failed"), "")
        source.with_name("cases.json").write_text('[{"args":[[4,5]],"expected":0}]')
        self.result("test", invoke("test", "101", code=3))
        self.assertIn("101", self.note("list", "--failed"))
        self.assertIn('"args": [[4, 5]]', self.path.read_text())
        source.with_name("cases.json").write_text('[{"args":[[4,5]],"expected":9}]')
        self.result("test", invoke("test", "101"))
        self.assertIn("待提交", self.summary())
        self.assertEqual(self.path.read_text().count("class Solution:"), 1)
        self.http.assert_not_called()

    def test_wrong_context_rejected_before_writing(self):
        source = Path(self.start())
        data = invoke("test", "101")
        original = self.path.read_bytes()
        for key, wrong in (("kind", "submit"), ("id", "42"), ("slug", "other"), ("lang", "java")):
            self.result("test", {**data, "context": {**data["context"], key: wrong}}, status=1)
        self.result("test", {"cases": data["cases"]}, status=1)
        source.write_text("# changed")
        self.result("test", data, status=1)
        self.assertEqual(self.path.read_bytes(), original)

    def test_online_results_are_linked_and_repeated_checks_are_not_counted_twice(self):
        self.start()
        done = {"state": "SUCCESS", "status_code": 10}
        self.http.side_effect = [
            {"interpret_id": "r1"},
            {**done, "compare_result": "11"},
            {"submission_id": 501},
            {
                **done,
                "status_code": 11,
                "last_testcase": "[9, 8]",
                "expected_output": "17",
                "code_output": "81",
                "runtime_error": "demo error",
            },
            {"submission_id": 502},
            done,
            done,
        ]
        self.result("run", invoke("run", "101"))
        self.assertIn("待提交", self.summary())
        self.assertIn("101", self.note("list", "--unsubmitted"))
        wrong = invoke("submit", "101", "--yes", code=3)
        self.result("submit", {**wrong, "task": "r1"}, status=1)
        self.result("submit", wrong)
        self.assertEqual(self.note("list", "--unsubmitted"), "")
        for value in ("[9, 8]", "17", "81", "demo error"):
            self.assertIn(value, self.path.read_text())
        self.note("add", "101", "进度", data="等待任务 `502`")
        invoke("submit", "101", "--yes")
        checked = invoke("check", "502")
        self.result("submit", checked)
        self.result("test", invoke("test", "101"))
        self.assertIn("学习状态：已通过", self.summary())
        self.assertEqual(self.note("list", "--unfinished"), "")
        self.note("redo", "101")
        self.result("submit", checked, status=1)
        self.assertIn("历史通过：已通过", self.summary())
        self.assertIn("学习状态：已读题", self.summary())
        self.assertIn("101", self.note("list", "--unsubmitted"))

    def test_unseen_excludes_notes_before_limit_and_can_match_site_only(self):
        self.note("start", data=self.header)
        catalog = Mock()
        rows = [{**self.header, "id": str(i), "slug": f"demo-{i}"} for i in (101, 102, 103)]
        catalog.listing.return_value = {"items": rows, "total": len(rows), "more": False}
        args = SimpleNamespace(
            status="unseen",
            difficulty=None,
            tag=None,
            plan=None,
            free=True,
            limit=1,
            include_notes=False,
        )
        result = practice["query"](catalog, args)
        self.assertEqual(result["items"][0]["id"], "102")
        self.assertTrue(result["more"])
        args.include_notes = True
        self.assertEqual(practice["query"](catalog, args)["items"][0]["id"], "101")
        args.status = "solved"
        args.include_notes = False
        self.assertEqual(practice["query"](catalog, args)["items"][0]["id"], "101")
