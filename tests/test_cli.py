import getpass
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from leetcode_cli import account, browser
from leetcode_cli.cli import main
from leetcode_cli.transport import CliError, NoRedirect, Transport, home, read_session

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "question.json"


def invoke(*args, code=0, as_json=True):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = main([*args, "--json"] if as_json else args)
    stdout, stderr = out.getvalue(), err.getvalue()
    if status != code:
        raise AssertionError(f"{args} 退出码 {status}, stdout={stdout}, stderr={stderr}")
    if code in (0, 3) and stdout:
        assert not stderr, stderr
        result = stdout
    else:
        assert not stdout, stdout
        assert stderr, stderr
        result = stderr
    return json.loads(result) if as_json else result


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "LEETCODE_HOME": str(self.root),
                    "LEETCODE_SESSION": "dummy-session",
                    "LEETCODE_CSRFTOKEN": "dummy-csrf",
                },
            )
        )
        self.config = self.root / "config.toml"
        self.config.write_text(f'workspace = "{self.root}/work"\n')
        self.row = json.loads(FIXTURE.read_text())
        self.item = {
            "frontendQuestionId": "101",
            "titleSlug": "sum-demo",
            "titleCn": "样例求和",
            "difficulty": "EASY",
            "paidOnly": False,
        }
        self.page = {
            "problemsetQuestionList": {"hasMore": False, "total": 1, "questions": [self.item]}
        }
        self.http = self.enterContext(patch.object(Transport, "request"))
        self.user = {
            "userStatus": {
                "isSignedIn": True,
                "username": "tester",
                "userSlug": "demo",
                "isPremium": False,
            }
        }

    def responses(self, *results):
        self.http.side_effect = [{"data": value} for value in results]

    def initialize(self, lang="python"):
        self.responses({"question": self.row})
        data = invoke("init", "sum-demo", "--lang", lang)
        return Path(data["source"])

    def login(self):
        self.responses(self.user)
        return invoke("login")

    def test_offline_cli_subprocess(self):
        for args, status, expected in (
            (["plan", "list"], 0, "hot100"),
            (["--json", "list", "--page", "0"], 2, "error"),
            (["--help"], 0, "submit"),
        ):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "lc"), *args],
                capture_output=True,
                text=True,
                cwd=self.root,
            )
            self.assertEqual(proc.returncode, status)
            self.assertIn(expected, proc.stderr if status else proc.stdout)
            self.assertFalse(proc.stdout if status else proc.stderr)

    def test_search_filters_and_paging(self):
        self.responses(self.page)
        data = invoke(
            "search",
            "求和",
            "--difficulty",
            "easy",
            "--tag",
            "array",
            "--page",
            "3",
            "--limit",
            "5",
        )
        self.assertEqual(data["items"][0]["id"], "101")
        self.assertEqual(
            self.http.call_args.args[1]["variables"],
            {
                "limit": 5,
                "skip": 10,
                "filters": {"searchKeywords": "求和", "difficulty": "EASY", "tags": ["array"]},
            },
        )
        self.responses(self.page)
        self.assertIn("样例求和", invoke("list", as_json=False))

    def test_show_id_matches_exactly_and_uses_slug(self):
        self.page["problemsetQuestionList"]["questions"].insert(
            0, {**self.item, "frontendQuestionId": "1010", "titleSlug": "other"}
        )
        self.responses(self.page, {"question": self.row})
        data = invoke("show", "101")
        self.assertIn("输出：5", data["description"])
        self.assertEqual(data["tags"], ["数组"])
        self.assertEqual(self.http.call_args.args[1]["variables"]["slug"], "sum-demo")
        self.responses(self.page)
        self.assertIn("精确匹配", invoke("show", "10", code=1)["error"])

    def test_show_preserves_exponents_and_subscripts_in_constraints_and_hints(self):
        self.row["translatedContent"] = (
            "<p>n &lt;= 2 * 10<sup>4</sup></p>"
            "<p>-10<sup>7</sup> &lt;= a<sub>i</sub> &lt;= 10<sup>7</sup></p>"
        )
        self.row["hints"] = ["<p>2<sup><em>n</em> - 1</sup> + 104</p>"]
        self.responses({"question": self.row}, {"question": self.row})
        data = invoke("show", "sum-demo")
        self.assertIn("n <= 2 * 10^4", data["description"])
        self.assertIn("-10^7 <= a_i <= 10^7", data["description"])
        self.assertEqual(data["hints"], ["2^(n - 1) + 104"])
        self.assertIn(data["description"], invoke("show", "sum-demo", as_json=False))

    def test_opaque_slug_and_url(self):
        self.row.update(titleSlug="xoh6Oh", questionFrontendId="LCR 001")
        self.item.update(titleSlug="xoh6Oh", frontendQuestionId="LCR 001")
        self.responses(self.page, {"question": self.row}, {"question": self.row})
        by_number = invoke("show", "LCR 001")
        self.assertEqual(by_number["slug"], "xoh6Oh")
        self.assertEqual(by_number, invoke("show", "https://leetcode.cn/problems/xoh6Oh/?q=1"))
        self.assertEqual(self.http.call_count, 3)
        invoke("show", "https://example.org/problems/x/", code=1)
        with patch("webbrowser.open", return_value=True) as browser:
            invoke("open", "xoh6Oh")
            browser.assert_called_once_with(by_number["url"])

    def test_daily_plan_and_doctor(self):
        today = {"todayRecord": [{"date": "2026-12-28", "question": {"titleSlug": "sum-demo"}}]}
        plan = {
            "studyPlanV2Detail": {
                "planSubGroups": [
                    {
                        "name": "数组",
                        "questions": [
                            {
                                "title": "Sum",
                                "titleSlug": "sum-demo",
                                "questionFrontendId": "101",
                                "difficulty": "EASY",
                            }
                        ],
                    }
                ]
            }
        }
        self.responses(today, {"question": self.row}, plan, plan)
        self.assertEqual(invoke("daily")["date"], "2026-12-28")
        self.assertEqual(invoke("plan", "show", "hot100")["total"], 1)
        self.assertEqual(invoke("plan", "random", "interview150")["group"], "数组")
        self.assertEqual(self.http.call_args.args[1]["variables"]["slug"], "top-interview-150")
        self.item.update(frontendQuestionId="1", titleSlug="two-sum")
        self.responses(
            self.page,
            {"question": {**self.row, "titleSlug": "two-sum"}},
            today,
            {"question": self.row},
            plan,
            plan,
        )
        self.assertEqual(invoke("doctor")["plans"], {"hot100": 1, "interview150": 1})

    def test_random_and_empty(self):
        self.page["problemsetQuestionList"]["total"] = 10
        self.responses(self.page, self.page)
        with patch("random.randrange", return_value=7):
            self.assertEqual(invoke("random")["id"], "101")
        self.assertEqual(self.http.call_args.args[1]["variables"]["skip"], 7)
        self.page["problemsetQuestionList"].update(total=0, questions=[])
        self.responses(self.page, self.page, {"todayRecord": []})
        self.assertEqual(invoke("list")["items"], [])
        invoke("random", code=1)
        invoke("daily", code=1)

    def test_graphql_errors_and_restricted_problem(self):
        self.http.return_value = {"errors": [{"message": "dummy-session"}], "data": {}}
        self.assertNotIn("dummy-session", invoke("daily", code=1)["error"])
        self.row.update(isPaidOnly=True, translatedContent=None)
        self.responses({"question": self.row}, {"question": None}, {})
        self.assertIn("会员", invoke("show", "sum-demo", code=1)["error"])
        invoke("show", "sum-demo", code=1)
        invoke("daily", code=1)

    def test_init_then_run_python_offline_without_overwriting(self):
        source = self.initialize()
        self.http.reset_mock()
        results = invoke("test", "101")["cases"]
        self.assertEqual([c["actual"] for c in results], [5, 0])
        self.assertTrue(all(c["passed"] for c in results))
        self.http.assert_not_called()
        source.write_text(source.read_text().replace("sum(nums)", "9"))
        self.responses({"question": self.row})
        self.assertIn("未覆盖", invoke("init", "sum-demo", code=1)["error"])
        self.assertFalse(invoke("test", "101", code=3)["cases"][0]["passed"])
        source.with_name("cases.json").write_text('[{"args":[[1,2]]}]')
        self.assertIn("未校验", invoke("test", "sum-demo", as_json=False))

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "需要 JDK")
    def test_java_and_multiple_languages(self):
        self.initialize("java")
        self.assertIn("通过", invoke("test", "101", as_json=False))
        self.initialize("python")
        self.assertIn("--lang", invoke("test", "101", code=1)["error"])
        self.assertTrue(invoke("test", "101", "--lang", "java")["cases"][0]["passed"])

    def test_bad_cases_and_config(self):
        source = self.initialize()
        cases = source.with_name("cases.json")
        for value in ("[]", "bad json", '[{"args":[]}]'):
            cases.write_text(value)
            invoke("test", "101", code=1)
        self.config.write_text("bad=")
        invoke("test", "101", code=1)

    def test_login_stats_history_logout(self):
        invoke("whoami", code=1)
        self.assertEqual(self.login()["username"], "tester")
        session = home() / "session.json"
        if os.name == "posix":
            self.assertEqual(session.stat().st_mode & 0o777, 0o600)
        progress = {
            field: [{"difficulty": "EASY", "count": 3}]
            for field in ("numAcceptedQuestions", "numFailedQuestions", "numUntouchedQuestions")
        }
        self.responses(
            self.user,
            self.user,
            {"userProfileUserQuestionProgress": progress},
            {"submissionList": {"submissions": [], "hasNext": False}},
        )
        self.assertNotIn("dummy-session", invoke("whoami", as_json=False))
        self.assertEqual(invoke("stats")["solved"]["total"], 3)
        self.assertEqual(invoke("history", "--page", "2")["submissions"], [])
        self.assertEqual(self.http.call_args.args[1]["variables"]["offset"], 20)
        invoke("logout")
        self.assertFalse(session.exists())
        self.responses({"userStatus": {"isSignedIn": False}})
        invoke("login", code=1)
        self.assertFalse(session.exists())

    def test_refresh_replaces_only_verified_credentials_and_does_not_echo_input(self):
        self.login()
        self.responses(self.user)
        raw = "Cookie: other=ignored; csrftoken=test-csrf; LEETCODE_SESSION=test-value=="
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("getpass.getpass", return_value=raw),
        ):
            result = invoke("refresh")
        self.assertEqual(result, {"username": "tester", "slug": "demo", "premium": False})
        self.assertEqual(read_session(), {"session": "test-value==", "csrf": "test-csrf"})
        if os.name == "posix":
            self.assertEqual((home() / "session.json").stat().st_mode & 0o777, 0o600)

    def test_failed_refresh_preserves_the_previous_session(self):
        self.login()
        previous = read_session()
        with patch("sys.stdin.isatty", return_value=True):
            for raw in (
                "LEETCODE_SESSION=private",
                "LEETCODE_SESSION=private; csrftoken=one; csrftoken=two",
                "LEETCODE_SESSION=private; csrftoken=one\nHeader: abc",
            ):
                self.http.reset_mock()
                with patch("getpass.getpass", return_value=raw):
                    self.assertNotIn("private", invoke("refresh", code=1)["error"])
                self.http.assert_not_called()
            with patch("getpass.getpass", return_value="LEETCODE_SESSION=private; csrftoken=one"):
                self.responses({"userStatus": {"isSignedIn": False}})
                self.assertNotIn("private", invoke("refresh", code=1)["error"])
                self.http.side_effect = CliError("连接失败")
                self.assertIn("连接失败", invoke("refresh", code=1)["error"])
            with patch("getpass.getpass", side_effect=getpass.GetPassWarning):
                self.assertIn("隐藏", invoke("refresh", code=1)["error"])
            with patch("getpass.getpass", side_effect=KeyboardInterrupt):
                invoke("refresh", code=130)
        self.assertEqual(read_session(), previous)

    def test_refresh_rejects_noninteractive_and_inline_input(self):
        with patch("sys.stdin.isatty", return_value=False):
            self.assertIn("交互终端", invoke("refresh", code=1)["error"])
        for cmd in ("login", "refresh"):
            self.assertNotIn("private", invoke(cmd, "private", code=2)["error"])
        self.http.assert_not_called()

    def test_browser_rechecks_unchanged_guest_session_after_interval(self):
        context = Mock()
        context.pages = [Mock()]
        context.cookies.return_value = [
            {"name": "csrftoken", "domain": ".leetcode.cn", "value": "test-csrf"},
            {"name": "LEETCODE_SESSION", "domain": "leetcode.cn", "value": "test-session"},
        ]
        self.responses({"userStatus": {"isSignedIn": False}}, self.user)
        with patch("time.sleep"), patch.object(browser, "RECHECK_INTERVAL", 0):
            _, user = browser.wait_for_login(context)
        self.assertEqual(user["username"], "tester")
        self.assertEqual(self.http.call_count, 2)

    def test_browser_login_waits_out_guest_cookies_and_only_saves_site_credentials(self):
        context = Mock()
        context.pages = [Mock()]
        csrf = {"name": "csrftoken", "value": "test-csrf", "domain": "leetcode.cn"}
        guest = {"name": "LEETCODE_SESSION", "value": "guest", "domain": ".leetcode.cn"}
        actual = {**guest, "value": "test-value"}
        context.cookies.side_effect = [
            [csrf, {**actual, "domain": "notleetcode.cn"}],
            [csrf, guest],
            [csrf, guest],
            [csrf, actual, {**csrf, "name": "other"}],
        ]
        self.responses({"userStatus": {"isSignedIn": False}}, self.user)
        with (
            patch(
                "leetcode_cli.cli.browser_login",
                side_effect=lambda: browser.wait_for_login(context),
            ),
            patch("time.sleep"),
        ):
            self.assertEqual(invoke("login", "--browser")["username"], "tester")
        context.cookies.assert_called_with("https://leetcode.cn/graphql/")
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(read_session(), {"session": "test-value", "csrf": "test-csrf"})

    def test_browser_refresh_cancellation_and_timeout_do_not_overwrite(self):
        self.login()
        previous = read_session()
        context = Mock()
        context.pages = []
        with patch(
            "leetcode_cli.cli.browser_login", side_effect=lambda: browser.wait_for_login(context)
        ):
            self.assertIn("关闭", invoke("refresh", "--browser", code=1)["error"])
            with patch.object(browser, "LOGIN_TIMEOUT", 0):
                self.assertIn("超时", invoke("login", "--browser", code=1)["error"])
        self.assertEqual(read_session(), previous)

    def test_submit_requires_confirmation_then_polls(self):
        self.initialize()
        self.login()
        self.http.reset_mock()
        invoke("submit", "101", code=2)
        self.http.assert_not_called()
        self.http.side_effect = [
            {"submission_id": 567},
            {"state": "STARTED"},
            {"state": "SUCCESS", "status_code": 10},
        ]
        with patch("time.sleep"):
            self.assertTrue(invoke("submit", "101", "--yes")["passed"])
        calls = self.http.call_args_list
        self.assertEqual(calls[0].args[0], "/problems/sum-demo/submit/")
        self.assertEqual(calls[0].args[1]["question_id"], "9876")
        self.assertEqual(calls[1].args[0], "/submissions/detail/567/check/")
        self.assertEqual(calls[1], calls[2])
        self.http.side_effect = [CliError("连接中断")]
        self.http.reset_mock()
        invoke("submit", "101", "--yes", code=1)
        self.http.assert_called_once()

    def test_run_wrong_answer_and_poll_timeout(self):
        self.initialize()
        self.login()
        self.http.reset_mock()
        self.http.side_effect = [
            {"interpret_id": "run_1"},
            {"state": "SUCCESS", "status_code": 10, "correct_answer": False},
        ]
        self.assertFalse(invoke("run", "101", code=3)["passed"])
        initial = self.http.call_args_list[0]
        self.assertEqual(initial.args[0], "/problems/sum-demo/interpret_solution/")
        self.assertEqual(initial.args[1]["data_input"], "[2,3]\n[]")
        self.http.side_effect = [{"state": "PENDING"}, {"state": "SUCCESS", "status_code": 11}]
        with patch.object(account, "POLL_ATTEMPTS", 1):
            self.assertIn("lc check run_1", invoke("check", "run_1", code=1)["error"])
        self.assertFalse(invoke("check", "123", code=3)["passed"])

    def test_recheck_keeps_original_trial_source_and_verdict(self):
        source = self.initialize()
        local = invoke("test", "101")
        self.assertEqual(local["cases"][0]["args"], [[2, 3]])
        context = {
            "id": "101",
            "slug": "sum-demo",
            "lang": "python3",
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "kind": "test",
        }
        self.assertEqual(local["context"], context)
        self.login()
        self.http.reset_mock()
        done = {"state": "SUCCESS", "status_code": 10}
        self.http.side_effect = [
            {"interpret_id": "opaque"},
            {"state": "PENDING"},
            {**done, "compare_result": "01"},
            done,
        ]
        with patch.object(account, "POLL_ATTEMPTS", 1):
            self.assertIn("lc check opaque", invoke("run", "101", code=1)["error"])
        source.write_text("# newer version")
        self.assertIn("不符", invoke("check", "opaque", "--kind", "submit", code=1)["error"])
        checked = invoke("check", "opaque", code=3)
        self.assertFalse(checked["passed"])
        self.assertEqual(checked["context"], {**context, "kind": "run"})
        self.assertIsNone(invoke("check", "opaque")["passed"])
        self.assertEqual(sum(len(call.args) > 1 for call in self.http.call_args_list), 1)

    def test_recheck_submission_and_legacy_task(self):
        self.initialize()
        self.login()
        done = {"state": "SUCCESS", "status_code": 10}
        self.http.side_effect = [
            {"submission_id": 123},
            done,
            done,
            {**done, "compare_result": "01"},
            done,
            done,
        ]
        submitted = invoke("submit", "101", "--yes")
        self.assertEqual(submitted["context"]["kind"], "submit")
        self.assertEqual(invoke("check", "123"), submitted)
        self.assertFalse(invoke("check", "legacy", code=3)["passed"])
        self.assertIsNone(invoke("check", "legacy")["passed"])
        self.assertTrue(invoke("check", "legacy", "--kind", "submit")["passed"])

    def test_task_storage_failure_retains_task_id_without_reupload(self):
        self.initialize()
        self.login()
        self.http.reset_mock()
        self.http.side_effect = [{"interpret_id": "opaque"}]
        with patch.object(account, "save_task", side_effect=sqlite3.OperationalError()):
            self.assertIn("lc check opaque --kind run", invoke("run", "101", code=1)["error"])
        self.http.assert_called_once()

    def test_local_index_retains_metadata_and_user_cases(self):
        source = self.initialize()
        cases = source.with_name("cases.json")
        cases.write_text('[{"args":[[7]],"expected":7}]')
        self.assertTrue((source.parent.parent / ".lc.sqlite3").exists())
        self.row["questionId"] = "42"
        self.responses({"question": self.row})
        invoke("init", "sum-demo", "--lang", "java", code=1)
        self.assertFalse(source.with_name("Solution.java").exists())
        self.assertEqual(invoke("test", "101")["cases"][0]["actual"], 7)
        self.assertEqual(invoke("test", "sum-demo")["cases"][0]["actual"], 7)
        invoke("test", "404", code=1)

    def test_multi_parameter_template_and_run_input(self):
        self.row["metaData"] = json.dumps(
            {
                "name": "plus",
                "params": [{"name": "a", "type": "integer"}, {"name": "b", "type": "integer"}],
            }
        )
        self.row["codeSnippets"][0]["code"] = "class Solution:\n    def plus(self,a,b): return a+b"
        self.row["exampleTestcases"] = "1\n2\n3\n4"
        self.row["translatedContent"] = "<strong>输出：</strong>3<br>输出：7"
        source = self.initialize()
        self.assertEqual([r["actual"] for r in invoke("test", "101")["cases"]], [3, 7])
        self.login()
        self.http.reset_mock()
        self.http.side_effect = [
            {"interpret_id": "run_4"},
            {"state": "SUCCESS", "status_code": 10, "compare_result": "11"},
        ]
        self.assertTrue(invoke("run", "101")["passed"])
        self.assertEqual(self.http.call_args_list[0].args[1]["data_input"], "1\n2\n3\n4")
        source.write_text("invalid python :")
        self.assertIn("执行失败", invoke("test", "101", code=3)["error"])

    def test_credential_permissions_and_logout(self):
        self.login()
        file = home() / "session.json"
        if os.name == "posix":
            file.chmod(0o644)
            self.assertIn("权限", invoke("whoami", code=1)["error"])
            file.chmod(0o600)
        file.write_text('{"session":"invalid;cookie","csrf":"dummy"}')
        self.assertNotIn("cookie", invoke("whoami", code=1)["error"])
        invoke("logout")
        self.assertFalse(file.exists())

    def test_interactive_cancel_never_uploads(self):
        self.initialize()
        self.login()
        self.http.reset_mock()
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="n"),
        ):
            self.assertIn("取消", invoke("submit", "101", code=1, as_json=False))
        self.http.assert_not_called()


class TransportTests(unittest.TestCase):
    def test_request_and_no_redirect(self):
        http = Transport({"session": "demo", "csrf": "token"})
        with patch.object(http.opener, "open", return_value=io.BytesIO(b'{"data":{}}')) as send:
            http.query("query sample { name }")
            req = send.call_args.args[0]
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.full_url, "https://leetcode.cn/graphql/")
            self.assertEqual(req.get_header("X-csrftoken"), "token")
            self.assertIsNone(
                NoRedirect().redirect_request(req, None, 302, "", {}, "https://example.org")
            )

    def test_invalid_reply_and_http_errors_are_sanitized(self):
        http = Transport()
        for exc in (HTTPError("x", 429, "secret", {}, None), URLError("secret")):
            with patch.object(http.opener, "open", side_effect=exc):
                with self.assertRaises(CliError) as cm:
                    http.request("/graphql/")
                self.assertNotIn("secret", str(cm.exception))
        with patch.object(http.opener, "open", return_value=io.BytesIO(b"<html>")):
            with self.assertRaises(CliError):
                http.request("/graphql/")


class JudgeTests(unittest.TestCase):
    def test_run_result_distinguishes_completion_and_correctness(self):
        data = {"state": "SUCCESS", "status_code": 10}
        self.assertIsNone(account.report("run_a", data, True)["passed"])
        for extra, expected in (
            ({"compare_result": "11"}, True),
            ({"compare_result": "01"}, False),
            ({"run_success": False}, False),
            ({"status_code": 20}, False),
        ):
            self.assertIs(account.report("run_a", {**data, **extra}, True)["passed"], expected)
        with self.assertRaises(CliError):
            account.report("123", {"state": "SUCCESS"}, False)

    def test_numeric_and_boolean_results_are_distinct(self):
        from leetcode_cli.runner import matches

        self.assertFalse(matches([1, True], [1, 1]))
        self.assertTrue(matches([True, 2], [True, 2.0]))
