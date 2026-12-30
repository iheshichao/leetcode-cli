import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from leetcode_cli.cli import main
from leetcode_cli.description import translate
from leetcode_cli.transport import Transport


class DescriptionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LEETCODE_HOME": folder}))
        self.request = self.enterContext(patch.object(Transport, "request"))

    def cli(self, *args, code=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main([*args, "--json"]), code)
        self.assertEqual((out if code else err).getvalue(), "")
        return json.loads((err if code else out).getvalue())

    def test_no_arguments_show_short_guide(self):
        exe = Path(__file__).resolve().parents[1] / "lc"
        result = subprocess.run([sys.executable, str(exe)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn("lc 今天刷什么", result.stdout)
        self.assertFalse(result.stderr)
        self.assertEqual(self.cli("题单"), self.cli("plan", "list"))
        self.request.assert_not_called()

    def test_common_phrases(self):
        for phrase, expected in [
            ("第 42 题", ["show", "42"]),
            ("我想看第一题", ["show", "1"]),
            ("LCR 001", ["show", "LCR 001"]),
            ("请帮我查一下今天的每日一题", ["daily"]),
            ("今天刷什么？", ["daily"]),
            ("两数之和", ["search", "两数之和"]),
            ("合并两个有序数组", ["search", "合并两个有序数组"]),
            ("搜索 二分查找", ["search", "二分查找"]),
            ("搜索 Two Sum", ["search", "Two Sum"]),
            ("简单链表题", ["list", "--difficulty", "easy", "--tag", "linked-list"]),
            ("给我随机挑一道二叉树题", ["random", "--tag", "binary-tree"]),
            ("来一道随机题", ["random"]),
            ("从 热题100 里随机抽一道", ["plan", "random", "hot100"]),
            ("面试经典 150 题", ["plan", "show", "interview150"]),
            ("看看我的刷题进度", ["stats"]),
            ("浏览器登录", ["login", "--browser"]),
            ("浏览器登陆", ["login", "--browser"]),
            ("刷新 Cookie", ["refresh"]),
            ("刷新登录", ["refresh"]),
            ("最近十条提交记录", ["history", "--limit", "10"]),
            ("生成第 1 题的 Java 模板", ["init", "1", "--lang", "java"]),
            ("用 Python 本地测试第1题", ["test", "1", "--lang", "python"]),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(translate(phrase.split()), expected)

    def test_preview_is_offline_and_never_dispatches(self):
        with patch("leetcode_cli.cli.dispatch") as dispatch:
            self.assertEqual(
                self.cli("预览", "随机来一道简单的数组题"),
                {"command": "lc random --difficulty easy --tag array"},
            )
            self.assertEqual(self.cli("预览 提交第1题"), {"command": "lc submit 1"})
            self.assertEqual(self.cli("预览", "退出登录"), {"command": "lc logout"})
            self.assertEqual(self.cli("预览", "浏览器登录"), {"command": "lc login --browser"})
            self.assertEqual(self.cli("预览", "刷新cookie"), {"command": "lc refresh"})
            self.cli("预览", code=2)
            dispatch.assert_not_called()

    def test_filter_request_matches_native_command(self):
        self.request.return_value = {
            "data": {"problemsetQuestionList": {"total": 0, "questions": [], "hasMore": False}}
        }
        self.cli("帮我找", "5", "道中等难度的动态规划题")
        translated = self.request.call_args
        self.cli("list", "--difficulty", "medium", "--tag", "dynamic-programming", "--limit", "5")
        self.assertEqual(translated, self.request.call_args)
        self.assertEqual(translated.args[1]["variables"]["limit"], 5)

    def test_ambiguous_requests_do_not_upload_or_send_secrets(self):
        for args in (
            ("帮我提交吧",),
            ("提交第1题", "--yes"),
            ("不要提交第1题",),
            ("随机来五道简单题",),
            ("登录", "密码"),
            ("刷新Cookie", "样例"),
            ("LEETCODE_SESSION=dummy",),
            ("预览", "csrftoken=dummy"),
            ("运行我的代码",),
        ):
            with self.subTest(args=args):
                self.cli(*args, code=2)
        self.request.assert_not_called()
