"""登录态查询与判题。仅显式 run / submit 发送源代码。"""

import re
import time

from .transport import CliError

USER = "query globalData { userStatus { isSignedIn username userSlug isPremium } }"
STATS = """query progress($slug: String!) {
  userProfileUserQuestionProgress(userSlug: $slug) {
    numAcceptedQuestions { difficulty count }
    numFailedQuestions { difficulty count }
    numUntouchedQuestions { difficulty count }
  }
}"""
HISTORY = """query submissionList($offset: Int!, $limit: Int!, $lastKey: String) {
  submissionList(offset: $offset, limit: $limit, lastKey: $lastKey) {
    lastKey hasNext submissions { id title statusDisplay lang timestamp }
  }
}"""
POLL_ATTEMPTS = 30
POLL_INTERVAL = 1
ACCEPTED = 10


def current_user(http):
    user = http.query(USER)["userStatus"]
    if not user or user.get("isSignedIn") is not True:
        return None
    return {
        "username": user["username"],
        "slug": user["userSlug"],
        "premium": user.get("isPremium"),
    }


def whoami(http):
    user = current_user(http)
    if user is None:
        raise CliError("登录失效，请执行 lc login 或 lc refresh。")
    return user


def stats(http):
    user = whoami(http)
    data = http.query(STATS, slug=user["slug"])["userProfileUserQuestionProgress"]
    results = {"username": user["username"]}
    for key, field in (
        ("solved", "numAcceptedQuestions"),
        ("attempted", "numFailedQuestions"),
        ("untouched", "numUntouchedQuestions"),
    ):
        by_level = {row["difficulty"]: row["count"] for row in data[field]}
        results[key] = {"total": sum(by_level.values()), **by_level}
    return results


def history(http, limit, offset, last_key):
    page = http.query(HISTORY, offset=offset, limit=limit, lastKey=last_key)["submissionList"]
    if not page:
        raise CliError("无法读取提交记录，请检查登录状态。")
    return {
        "submissions": page["submissions"],
        "more": page["hasNext"],
        "last_key": page.get("lastKey"),
    }


def report(task, data, running):
    is_run = running or "correct_answer" in data or "code_answer" in data
    if not isinstance(data.get("status_code"), int):
        raise CliError(f"判题结果缺少有效状态码，请用 lc check {task} 复查。")
    passed = data["status_code"] == ACCEPTED and data.get("run_success") is not False
    if is_run and passed:
        passed = data.get("correct_answer")
        if passed is None and data.get("compare_result"):
            passed = set(data["compare_result"]) == {"1"}
    result = {"task": task, "state": data["state"], "passed": passed}
    for key in (
        "status_msg",
        "status_runtime",
        "status_memory",
        "total_correct",
        "total_testcases",
        "code_answer",
        "expected_code_answer",
        "expected_output",
        "code_output",
        "compile_error",
        "runtime_error",
        "last_testcase",
    ):
        if key in data and data[key] is not None:
            result[key] = data[key]
    return result


def check(http, task, running=False):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", task):
        raise CliError("判题任务 ID 无效。")
    for attempt in range(POLL_ATTEMPTS):
        if attempt:
            time.sleep(POLL_INTERVAL)
        try:
            data = http.request(f"/submissions/detail/{task}/check/")
        except CliError as exc:
            raise CliError(f"{exc} 可用 lc check {task} 继续查询。") from None
        if data.get("state") == "SUCCESS":
            return report(task, data, running)
        if data.get("state") not in ("PENDING", "STARTED"):
            raise CliError(f"任务 {task} 的判题状态异常，请在站点查看。")
    raise CliError(f"等待判题超时，请用 lc check {task} 继续查询，无需再次提交。")


def judge(http, problem, lang, code, inputs=None):
    running = inputs is not None
    slug = problem["slug"]
    ref = f"/problems/{slug}/"
    body = {"question_id": problem["question_id"], "lang": lang, "typed_code": code}
    if running:
        body["data_input"] = inputs
        path, field = "interpret_solution/", "interpret_id"
    else:
        body["questionSlug"] = slug
        path, field = "submit/", "submission_id"
    try:
        response = http.request(ref + path, body, referer=ref)
    except CliError as exc:
        raise CliError(f"{exc} 请求未重发，请先核对站点记录。") from None
    if not response.get(field):
        raise CliError("站点未返回判题任务 ID，请检查账号及提交记录。")
    return check(http, str(response[field]), running)
