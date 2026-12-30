"""命令行解析、命令分发和退出状态。"""

import argparse
import json
import random
import re
import shlex
import sqlite3
import sys
import webbrowser
from pathlib import Path

from . import account
from .browser import browser_login
from .catalog import PLANS, Catalog, describe
from .description import EXAMPLES, translate
from .output import render
from .runner import test_solution
from .transport import (
    SITE,
    CliError,
    Transport,
    home,
    prompt_cookie,
    prompt_session,
    read_session,
    save_session,
    settings,
)
from .workspace import initialize, language, locate, run_input, task_context


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise CliError(f"参数错误，{message}。使用 {self.prog} --help 查看帮助。", 2)


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入正整数")
    return number


def pagination(parser):
    parser.add_argument("--page", type=positive, default=1, help="页码，从 1 开始")
    parser.add_argument("--limit", type=positive, default=20, help="每页条数，默认 20")


def parser():
    root = Parser(
        prog="lc", description=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    root.add_argument("--json", action="store_true", help="输出 JSON，可放在子命令后")
    commands = root.add_subparsers(dest="command", required=True, metavar="命令")
    for name, description in (
        ("list", "分页查看题库"),
        ("search", "按关键词搜索"),
        ("random", "随机抽取一道题"),
    ):
        cmd = commands.add_parser(name, help=description)
        if name == "search":
            cmd.add_argument("keyword", help="中文名、英文名或题号")
        if name != "random":
            pagination(cmd)
        cmd.add_argument("--difficulty", choices=["easy", "medium", "hard"])
        cmd.add_argument("--tag", action="append", help="标签 slug，可重复传入")
    for name, description in (
        ("show", "查看题目详情"),
        ("open", "用浏览器打开题目"),
        ("init", "生成本地解答模板和样例"),
        ("test", "运行本地解答"),
        ("run", "上传代码和样例试运行"),
        ("submit", "提交解答并查询判题结果"),
    ):
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("problem", help="页面题号、slug 或力扣中国站题目链接")
        if name in ("init", "test", "run", "submit"):
            cmd.add_argument("--lang", choices=["python", "python3", "java"])
        if name == "submit":
            cmd.add_argument("--yes", action="store_true", help="确认向力扣正式提交源文件")
        if name == "run":
            cmd.add_argument("--input", type=Path, help="力扣格式输入文件，默认使用本地样例")
    for name, description in (
        ("login", "输入两项凭据或打开浏览器登录"),
        ("refresh", "粘贴 Cookie 刷新会话，或用浏览器重新登录"),
    ):
        cmd = commands.add_parser(name, help=description, description=description)
        cmd.add_argument("--browser", action="store_true", help="打开独立浏览器，登录后自动同步")
    for name, description in (
        ("daily", "查看每日一题"),
        ("doctor", "匿名检查在线查询接口"),
        ("logout", "清除本地会话"),
        ("whoami", "查看当前用户"),
        ("stats", "查看做题统计"),
    ):
        commands.add_parser(name, help=description)
    plan = commands.add_parser("plan", help="学习计划和随机选题")
    actions = plan.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="内置学习计划")
    for name in ("show", "random"):
        actions.add_parser(name).add_argument("name", help="hot100、interview150 或题单 slug")
    history = commands.add_parser("history", help="查看个人提交记录")
    pagination(history)
    history.add_argument("--last-key", help="上一页返回的游标")
    check = commands.add_parser("check", help="继续查询在线判题结果")
    check.add_argument("task")
    check.add_argument("--kind", choices=("run", "submit"), help="指定无本地记录的任务类型")
    root.command_names = commands.choices.keys()
    return root


def query_command(args, catalog):
    command = args.command
    if command in ("list", "search", "random"):
        filters = {
            "difficulty": (args.difficulty or "").upper(),
            "tags": args.tag,
            "searchKeywords": getattr(args, "keyword", None),
        }
        if command == "random":
            return catalog.random(filters)
        return catalog.listing((args.page - 1) * args.limit, args.limit, **filters)
    if command == "show":
        return describe(catalog.detail(args.problem))
    if command == "daily":
        return catalog.daily()
    if command == "doctor":
        return catalog.doctor()
    if command == "open":
        url = f"{SITE}/problems/{catalog.resolve(args.problem)}/"
        if not webbrowser.open(url):
            raise CliError(f"无法打开浏览器，请访问 {url}")
        return {"url": url}
    if args.action == "list":
        return {
            "plans": [
                {"alias": name, "slug": slug, "title": title}
                for name, (slug, title) in PLANS.items()
            ]
        }
    result = catalog.plan(args.name)
    return random.choice(result["items"]) if args.action == "random" else result


def local_command(args):
    config = settings()
    root = Path(config.get("workspace", "solutions")).expanduser()
    choice = args.lang or config.get("language")
    if args.command == "init":
        lang = language(choice or "python3")
        question = Catalog(client()).detail(args.problem, templates=True)
        return initialize(root, question, lang)
    problem, lang, source = locate(root, args.problem, language(choice) if choice else None)
    if args.command == "test":
        return test_solution(problem, lang, source)
    http = Transport(read_session())
    code = source.read_text(encoding="utf-8")
    if not code.strip():
        raise CliError("源文件为空。")
    if args.command == "run":
        inputs = args.input.read_text(encoding="utf-8") if args.input else run_input(source)
        return account.judge(http, root, problem, lang, code, inputs)
    if not args.yes:
        prompt = f"确认提交 {source} 到力扣第 {problem['id']} 题？[y/N] "
        if args.json or not sys.stdin.isatty():
            raise CliError("正式提交需要明确确认，请加 --yes。", 2)
        if input(prompt).strip().lower() not in ("y", "yes"):
            raise CliError("已取消提交。")
    return account.judge(http, root, problem, lang, code)


def client():
    return Transport(read_session() if (home() / "session.json").exists() else None)


def dispatch(args):
    command = args.command
    if command in ("init", "test", "run", "submit"):
        return local_command(args)
    if command == "logout":
        (home() / "session.json").unlink(missing_ok=True)
        return {"message": "已清除本地会话。"}
    if command in ("login", "refresh"):
        if args.browser:
            if not args.json and sys.stderr.isatty():
                print("请在新窗口登录力扣中国站，登录完成后将自动同步。", file=sys.stderr)
            session, user = browser_login()
        else:
            session = prompt_cookie() if command == "refresh" else prompt_session()
            user = account.whoami(Transport(session))
        save_session(session)
        return user
    if command in ("whoami", "stats", "history", "check"):
        http = Transport(read_session())
        if command == "history":
            return account.history(http, args.limit, (args.page - 1) * args.limit, args.last_key)
        if command == "check":
            root = Path(settings().get("workspace", "solutions")).expanduser()
            running = None if args.kind is None else args.kind == "run"
            return account.check(http, args.task, running, context=task_context(root, args.task))
        return account.stats(http) if command == "stats" else account.whoami(http)
    anonymous = command == "doctor" or (command == "plan" and args.action == "list")
    return query_command(args, Catalog(Transport() if anonymous else client()))


def execute(argv, as_json):
    if not argv or argv == ["帮助"]:
        return {"message": EXAMPLES}
    if re.search(r"(?:LEETCODE_SESSION|csrftoken)\s*=", " ".join(argv), re.IGNORECASE):
        raise CliError("请执行 lc refresh 后再粘贴 Cookie，请勿把凭据放在命令行。", 2)
    root = parser()
    preview = argv[0].startswith("预览")
    if preview:
        argv[0] = argv[0].removeprefix("预览").strip()
        if not argv[0]:
            argv.pop(0)
        if not argv:
            raise CliError("请输入要预览的描述，例如 lc 预览 今天刷什么。", 2)
    if not argv[0].startswith("-") and argv[0] not in root.command_names:
        argv = translate(argv)
    try:
        args = root.parse_args((["--json"] if as_json else []) + argv)
    except CliError:
        if argv[0] in ("login", "refresh"):
            raise CliError(
                "登录和刷新仅支持 --browser、--json，请勿把凭据放在命令行。", 2
            ) from None
        raise
    if preview:
        return {"command": shlex.join(["lc", *argv])}
    return dispatch(args)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    if as_json:
        argv.remove("--json")
    try:
        result = execute(argv, as_json)
        print(json.dumps(result, ensure_ascii=False) if as_json else render(result))
        if result.get("passed") is False or any(
            c["passed"] is False for c in result.get("cases", [])
        ):
            return 3
        return 0
    except CliError as exc:
        message, code = str(exc), exc.code
    except (KeyboardInterrupt, EOFError):
        message, code = "操作已取消。", 130
    except sqlite3.Error:
        message, code = "本地题目索引访问失败，请检查工作目录中的 .lc.sqlite3。", 1
    except OSError as exc:
        message, code = f"本地文件操作失败，请检查路径和权限（{exc.strerror}）。", 1
    except (KeyError, ValueError, TypeError, AttributeError):
        message, code = "数据格式异常，请检查接口响应、配置或本地题目文件。", 1
    print(
        json.dumps({"error": message}, ensure_ascii=False) if as_json else message, file=sys.stderr
    )
    return code
