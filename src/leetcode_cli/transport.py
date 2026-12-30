"""只向固定站点发请求。登录凭据不参与输出和重定向。"""

import getpass
import json
import os
import re
import sys
import tempfile
import tomllib
import warnings
from http.client import HTTPException
from pathlib import Path
from urllib import error, request

SITE = "https://leetcode.cn"
TIMEOUT = 12


class CliError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def home():
    return Path(os.getenv("LEETCODE_HOME") or "~/.config/leetcode-cli").expanduser()


def settings():
    path = home() / "config.toml"
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeError):
        raise CliError("无法解析 config.toml，请检查 TOML 格式。") from None


def validate_session(session):
    if not isinstance(session, dict) or not all(
        isinstance(session.get(k), str)
        and re.fullmatch(r"[!-~]+", session[k])
        and ";" not in session[k]
        for k in ("session", "csrf")
    ):
        raise CliError("登录凭据不完整，请使用 lc login 重新登录。")
    return session


def read_session():
    path = home() / "session.json"
    if not path.is_file():
        raise CliError("尚未登录，请先执行 lc login。")
    if path.is_symlink() or (os.name == "posix" and path.stat().st_mode & 0o077):
        raise CliError("凭据文件权限不安全，请重新执行 lc login。")
    try:
        return validate_session(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, UnicodeError):
        raise CliError("凭据文件损坏，请重新执行 lc login。") from None


def hidden_input(prompt):
    if not sys.stdin.isatty():
        raise CliError("请在交互终端输入凭据，或通过环境变量执行 lc login。")
    with warnings.catch_warnings():
        # getpass 在无法关闭回显时会退回明文输入，此时直接终止。
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            raise CliError("当前终端无法隐藏输入，请更换终端。") from None


def prompt_session():
    def secret(name):
        if value := os.environ.get(name):
            return value
        return hidden_input(f"请输入 {name} 的值（输入隐藏）: ")

    return validate_session(
        {"session": secret("LEETCODE_SESSION"), "csrf": secret("LEETCODE_CSRFTOKEN")}
    )


def session_from_cookies(pairs):
    """只保留力扣认证需要的两个字段。浏览器登录过程中可能尚未集齐。"""
    fields = {"LEETCODE_SESSION": "session", "csrftoken": "csrf"}
    session = {}
    for name, value in pairs:
        key = fields.get(name)
        if not key:
            continue
        if key in session and session[key] != value:
            raise CliError("存在冲突的同名 Cookie，请重新登录力扣中国站。")
        session[key] = value
    if not all(session.get(key) for key in fields.values()):
        return None
    return validate_session(session)


def prompt_cookie():
    raw = hidden_input("请粘贴本人力扣中国站的单行 Cookie（输入隐藏）: ")
    raw = re.sub(r"^cookie\s*:\s*", "", raw, flags=re.IGNORECASE)
    if "\n" in raw or "\r" in raw:
        raise CliError("只接受单行 Cookie。")
    pairs = (item.strip().partition("=") for item in raw.split(";"))
    session = session_from_cookies((name, value) for name, sep, value in pairs if sep)
    if not session:
        raise CliError("Cookie 缺少 LEETCODE_SESSION 或 csrftoken，请检查后重新执行 lc refresh。")
    return session


def save_session(session):
    directory = home()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as tmp:
        path = Path(tmp.name)
        try:
            json.dump(validate_session(session), tmp)
            tmp.close()
            path.replace(directory / "session.json")
        finally:
            path.unlink(missing_ok=True)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Transport:
    def __init__(self, session=None):
        self.session = session
        self.opener = request.build_opener(NoRedirect)

    def request(self, path, body=None, referer="/"):
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "leetcode-cn-cli/0.2",
            "Origin": SITE,
            "Referer": SITE + referer,
        }
        if self.session:
            session = validate_session(self.session)
            headers["Cookie"] = (
                f"LEETCODE_SESSION={session['session']}; csrftoken={session['csrf']}"
            )
            headers["X-CSRFToken"] = session["csrf"]
        data = None if body is None else json.dumps(body).encode()
        req = request.Request(SITE + path, data, headers)
        try:
            with self.opener.open(req, timeout=TIMEOUT) as response:
                payload = json.load(response)
        except error.HTTPError as exc:
            exc.close()
            advice = {
                401: "请重新执行 lc login",
                403: "请检查登录状态或访问权限",
                429: "请求过于频繁，请稍后再试",
            }.get(exc.code, "请稍后重试或检查站点接口")
            raise CliError(f"力扣返回 HTTP {exc.code}，{advice}。") from None
        except (OSError, HTTPException):
            raise CliError("无法连接 leetcode.cn，请检查网络、DNS 和 HTTPS 代理。") from None
        except (UnicodeError, ValueError):
            raise CliError("力扣未返回有效 JSON，请检查登录状态或站点访问限制。") from None
        if not isinstance(payload, dict):
            raise CliError("力扣返回的数据结构异常。")
        return payload

    def query(self, query, **variables):
        payload = self.request("/graphql/", {"query": query, "variables": variables})
        if payload.get("errors"):
            name = query.split()[1].split("(")[0]
            raise CliError(f"力扣 GraphQL 查询 {name} 失败，请检查字段或权限。")
        if not isinstance(payload.get("data"), dict):
            raise CliError("力扣未返回 GraphQL data。")
        return payload["data"]
