"""在 CLI 创建的独立浏览器窗口中等待本人登录。"""

import time
from pathlib import Path

from .account import current_user
from .transport import SITE, CliError, Transport, session_from_cookies

LOGIN_TIMEOUT = 300
POLL_INTERVAL = 1
RECHECK_INTERVAL = 15


def wait_for_login(context):
    deadline = time.monotonic() + LOGIN_TIMEOUT
    previous = None
    recheck = 0
    while time.monotonic() < deadline:
        if not context.pages:
            raise CliError("登录窗口已关闭，未更新会话。")
        cookies = context.cookies(f"{SITE}/graphql/")
        session = session_from_cookies(
            (c["name"], c["value"])
            for c in cookies
            if c["domain"] in ("leetcode.cn", ".leetcode.cn")
        )
        # 访客也可能拥有两项 Cookie。变更时立即校验，否则低频复查同一会话。
        if session and (session != previous or time.monotonic() >= recheck):
            user = current_user(Transport(session))
            if user:
                return session, user
            previous = session
            recheck = time.monotonic() + RECHECK_INTERVAL
        time.sleep(POLL_INTERVAL)
    raise CliError("等待浏览器登录超时，请重新执行 lc login --browser。")


def browser_login():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise CliError(
            "当前 Python 缺少浏览器支持。请在项目目录执行 python -m pip install '.[browser]'，"
            "或使用 lc refresh 手动刷新。"
        ) from None

    try:
        with sync_playwright() as driver:
            chromium = driver.chromium
            channel = None if Path(chromium.executable_path).is_file() else "chrome"
            browser = chromium.launch(channel=channel, headless=False, chromium_sandbox=True)
            try:
                context = browser.new_context()
                page = context.new_page()
                page.goto(f"{SITE}/accounts/login/", wait_until="domcontentloaded")
                return wait_for_login(context)
            finally:
                browser.close()
    except Error:
        # 浏览器原始异常可能包含跳转 URL、请求头或本地路径。
        raise CliError(
            "浏览器启动或登录页面访问失败，请检查网络和 Chrome 安装，"
            "也可执行 python -m playwright install chromium 后重试。"
        ) from None
