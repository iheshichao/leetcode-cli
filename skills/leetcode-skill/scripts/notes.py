"""按力扣页面题号读写本地解题笔记。不会联网、运行或上传解答。"""

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from leetcode_cli.catalog import slug_value
from leetcode_cli.transport import SITE, CliError, settings
from leetcode_cli.workspace import execution_context, language, locate, task_context

STAGES = ("读题", "思路", "提示", "方案", "纠错", "进度", "复盘")
STATES = ("已读题", "思考中", "已确定方案", "已实现", "测试中", "待提交", "已通过", "待复习")
RESULTS = {"test": "本地测试", "run": "在线试运行", "submit": "正式提交"}
LANGUAGES = {"python3": "Python", "java": "Java"}
VERDICTS = {True: "通过", False: "未通过", None: "未校验"}
BEGIN = "<!-- lc:summary -->"
END = "<!-- /lc:summary -->"
EMPTY = "暂无记录"
ROUND_FIELDS = {
    "学习状态": "已读题",
    "本轮提交": EMPTY,
    "核心思路": EMPTY,
    "最终方案": EMPTY,
    "时间复杂度": EMPTY,
    "空间复杂度": EMPTY,
    "易错点": EMPTY,
    "当前卡点": EMPTY,
}
BRIEF = {"思路": "核心思路", "方案": "最终方案", "纠错": "易错点", "进度": "当前卡点"}


def problem_id(value):
    value = " ".join(value.split())
    if m := re.fullmatch(r"(LCR|LCP|LCS) ?([0-9]+)", value, re.IGNORECASE):
        value = f"{m[1].upper()} {m[2]}"
    if m := re.fullmatch(r"面试题 ?([0-9]+[.][0-9]+)", value):
        value = f"面试题 {m[1]}"
    if not re.fullmatch(r"[\w-]+(?:[ .][\w-]+)*", value):
        raise CliError("请输入页面题号，例如 1、LCR 001 或面试题 01.01。", 2)
    return value


def read_input():
    if sys.stdin.isatty():
        raise CliError("请通过标准输入提供笔记正文或 CLI 的 JSON 结果。", 2)
    text = sys.stdin.read().strip()
    if not text:
        raise CliError("输入为空，未写入笔记。")
    return text


def question_header(data):
    number = problem_id(data["id"])
    slug = slug_value(data["slug"])
    title = " ".join(data["title"].split())
    level = {"Easy": "简单", "Medium": "中等", "Hard": "困难"}[data["difficulty"]]
    tags = " · ".join(data.get("tags") or [])
    link = f"{SITE}/problems/{slug}/"
    if not title or data.get("url", link) != link:
        raise CliError("题目标题或链接与题目标识不符。")
    meta = " · ".join(x for x in (f"[力扣原题]({link})", level, tags) if x)
    return number, link, f"# {number}. {title}\n\n{meta}\n"


def initial(now):
    return {
        "首次解题": now,
        "最近复习": EMPTY,
        "最近更新": now,
        "解题轮次": "1",
        "历史通过": EMPTY,
        "最近失败": EMPTY,
        **ROUND_FIELDS,
    }


def split_note(text):
    head, marker, rest = text.partition(BEGIN)
    if not marker:
        return head, {}, ""
    block, end, history = rest.partition(END)
    fields = {}
    for line in block.strip().splitlines():
        if line in ("## 解题摘要", ""):
            continue
        key, sep, value = line.removeprefix("- ").partition("：")
        if not sep or key in fields:
            raise CliError("笔记摘要格式有变动，请先检查摘要区，原文已保留。")
        fields[key] = value
    if not end or not initial("").keys() <= fields.keys():
        raise CliError("笔记摘要不完整，未覆盖原文。")
    return head, fields, history


def read_summary(path):
    # 按题目筛选只需读题头和摘要，不加载历次源代码与评测输出。
    lines = []
    with path.open(encoding="utf-8") as src:
        for line in src:
            if line.startswith("## ") and BEGIN not in lines:
                break
            lines.append(line.rstrip("\n"))
            if lines[-1] == END:
                break
    head, fields, _ = split_note("\n".join(lines))
    return head.strip(), fields


def render(head, fields, history):
    if any(END in value or BEGIN in value for value in fields.values()):
        raise CliError("摘要含有保留标记，未写入。")
    summary = "\n".join(f"- {k}：{v}" for k, v in fields.items())
    return f"{head}{BEGIN}\n## 解题摘要\n\n{summary}\n{END}{history}"


def open_round(fields, now):
    return f"\n\n## 第 {fields['解题轮次']} 次解题 · {now}\n"


def save(path, text, original):
    if re.search(
        r"(?i)LEETCODE_SESSION\s*=|csrftoken\s*=|^\s*(?:cookie|authorization):", text, re.MULTILINE
    ):
        raise CliError("内容疑似包含凭据，未写入笔记。")
    # 整体替换摘要和历史，避免写到一半损坏旧笔记。新文件不覆盖已有文件。
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(text)
            out.close()
            if original is None:
                os.link(temp, path)
            elif path.is_symlink() or path.read_text(encoding="utf-8") != original:
                raise CliError("笔记刚被修改，请先重新读取。")
            else:
                temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def block(value, mode="text"):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
    return f"{fence}{mode}\n{text.rstrip()}\n{fence}"


def snapshot(root, number, lang, head, kind):
    problem, _, path = locate(root, number, lang)
    if problem["id"] != number or f"[力扣原题]({SITE}/problems/{problem['slug']}/)" not in head:
        raise CliError("源文件对应的题目与笔记不符，请先检查本地索引。")
    code = path.read_text(encoding="utf-8")
    if not code.strip():
        raise CliError("源文件为空，未写入笔记。")
    return execution_context(problem, lang, kind, code), code


def local_result(data):
    cases = data["cases"]
    flags = [case["passed"] for case in cases]
    if not flags or any(f is not None and type(f) is not bool for f in flags):
        raise CliError("本地样例为空或结果格式异常。")
    summary = (
        f"共 {len(flags)} 条，{flags.count(True)} 通过，"
        f"{flags.count(False)} 失败，{flags.count(None)} 未校验。"
    )
    lines = [summary]
    for i, case in enumerate(cases, 1):
        if case["passed"] is not True:
            lines.append(f"样例 {i} · {VERDICTS[case['passed']]}\n\n{block(case, 'json')}")
    passed = False if False in flags else (None if None in flags else True)
    return "\n\n".join(lines), passed


def online_result(data):
    passed = data["passed"]
    if data["state"] != "SUCCESS" or (passed is not None and type(passed) is not bool):
        raise CliError("判题尚未完成或结果格式异常，请按原任务复查。")
    fields = [VERDICTS[passed], f"任务 `{data['task']}`"]
    if data.get("total_correct") is not None and data.get("total_testcases") is not None:
        fields.append(f"通过用例 {data['total_correct']}/{data['total_testcases']}")
    for key in ("status_msg", "status_runtime", "status_memory"):
        if data.get(key):
            fields.append(str(data[key]))
    lines = [" · ".join(fields)]
    if passed is not True:
        for key, label in (
            ("last_testcase", "最后用例"),
            ("expected_code_answer", "预期结果"),
            ("code_answer", "实际结果"),
            ("expected_output", "预期输出"),
            ("code_output", "程序输出"),
            ("compile_error", "编译错误"),
            ("runtime_error", "运行错误"),
        ):
            if key in data:
                lines.append(f"{label}\n\n{block(data[key])}")
    return "\n\n".join(lines)


def record_result(root, context, fields, history):
    data = json.loads(read_input())
    if data.get("context") != context:
        raise CliError("结果与题号、语言、操作或当前源码版本不符，未写入。请保留原结果。")
    kind = context["kind"]
    if kind == "test":
        body, passed = local_result(data)
    else:
        task = data["task"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task) or task_context(root, task) != context:
            raise CliError("任务与本地记录不符，未写入。请核对工作目录与任务 ID。")
        if any(f"\n{verdict} · 任务 `{task}`" in history for verdict in VERDICTS.values()):
            raise CliError("此任务已记录，请勿重复写入。")
        body = online_result(data)
        passed = data["passed"]
    if not passed or fields["学习状态"] != "已通过":
        fields["学习状态"] = "待提交" if passed else "测试中"
    if kind == "submit":
        fields["本轮提交"] = VERDICTS[passed]
        if passed:
            fields["学习状态"] = "已通过"
            fields["历史通过"] = "已通过"
    if passed:
        fields["当前卡点"] = EMPTY
    elif passed is False:
        fields["最近失败"] = fields["最近更新"]
    return body


def discuss(args, fields):
    stage = args.stage
    body = read_input()
    state = fields["学习状态"]
    if args.review:
        fields["学习状态"] = "待复习"
    elif stage == "方案" and state in (EMPTY, "已读题", "思考中"):
        fields["学习状态"] = "已确定方案"
    elif stage in ("思路", "提示", "纠错") and state in (EMPTY, "已读题"):
        fields["学习状态"] = "思考中"
    if stage in BRIEF:
        fields[BRIEF[stage]] = " ".join((args.brief or body.splitlines()[0]).split())
    for name, value in (("时间复杂度", args.time), ("空间复杂度", args.space)):
        if value:
            fields[name] = " ".join(value.split())
    return body


def update(args, root, number, original, now):
    head, fields, history = split_note(original)
    if not fields:
        # 旧版只有题头和时间线，保留原段落，不推测当时的学习状态。
        head, sep, tail = original.partition("\n## ")
        fields = initial(EMPTY)
        fields["学习状态"] = EMPTY
        history = open_round(fields, "原有记录") + sep + tail
        head += "\n"
    fields["最近更新"] = now
    if args.action == "redo":
        history += "\n### 本轮小结\n\n" + "".join(
            f"- {key}：{fields[key]}\n" for key in ROUND_FIELDS if fields[key] != EMPTY
        )
        fields.update(ROUND_FIELDS)
        fields["解题轮次"] = str(int(fields["解题轮次"]) + 1)
        fields["最近复习"] = now
        history += open_round(fields, now)
    elif args.action == "add":
        body = discuss(args, fields)
        history += f"\n### {args.stage} · {now}\n\n{body}\n"
    else:
        lang = language(args.lang)
        kind = "test" if args.action == "code" else args.kind
        context, code = snapshot(root, number, lang, head, kind)
        digest = context["source_sha256"]
        version = f"{LANGUAGES[lang]} · `{digest[:12]}`"
        marker = f"<!-- {lang} SHA-256 {digest} -->"
        current = history.rsplit(f"\n## 第 {fields['解题轮次']} 次解题 · ", 1)[-1]
        if marker not in current:
            mode = "python" if lang == "python3" else lang
            history += f"\n### 实现 · {version} · {now}\n{marker}\n\n{block(code, mode)}\n"
            fields["学习状态"] = "已实现"
        if args.action == "result":
            body = record_result(root, context, fields, history)
            history += f"\n### {RESULTS[kind]} · {version} · {now}\n\n{body}\n"
    return render(head, fields, history)


def list_notes(folder, args):
    rows = []
    for path in folder.glob("*.md"):
        if path.is_symlink() or not path.is_file():
            continue
        head, fields = read_summary(path)
        state = fields.get("学习状态", EMPTY)
        if args.status and state != args.status:
            continue
        if args.unfinished and state in ("已通过", "待复习"):
            continue
        if args.unsubmitted and fields.get("本轮提交") != EMPTY:
            continue
        if args.failed and fields.get("最近失败", EMPTY) == EMPTY:
            continue
        title = head.partition("\n")[0]
        rows.append((fields.get("最近更新", ""), f"{title} · {state} · {path}"))
    for updated, line in sorted(rows, reverse=True):
        print(updated, line)


def run(args):
    root = Path(settings().get("workspace", "solutions")).expanduser().absolute()
    folder = root / "notes"
    if folder.is_symlink():
        raise CliError("笔记目录不能使用符号链接。")
    if args.action == "list":
        return list_notes(folder, args)
    if args.action == "start":
        number, link, header = question_header(json.loads(read_input()))
    else:
        number = problem_id(args.number)
    path = folder / f"{number}.md"
    if path.is_symlink():
        raise CliError("笔记文件不能使用符号链接。")
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    if args.action == "start":
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists():
            fields = initial(now)
            save(path, render(header + "\n", fields, open_round(fields, now)), None)
        elif link not in split_note(path.read_text(encoding="utf-8"))[0]:
            raise CliError("同题号已有不同来源的笔记，请先核对原题链接。")
    elif not path.is_file():
        raise CliError(f"本地没有第 {number} 题的解题笔记。")
    elif args.action == "show":
        if args.summary or args.progress:
            head, fields = read_summary(path)
            print(head.partition("\n")[0] if args.progress else head)
            for key, value in fields.items():
                if not args.progress or key in ("学习状态", "解题轮次", "最近更新"):
                    print(f"- {key}：{value}")
        else:
            sys.stdout.write(path.read_text(encoding="utf-8"))
        return
    else:
        original = path.read_text(encoding="utf-8")
        save(path, update(args, root, number, original, now), original)
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    listing = commands.add_parser("list", help="按最近更新排序列出本地笔记")
    listing.add_argument("--status", choices=STATES)
    listing.add_argument("--unfinished", action="store_true", help="还没完成的练习")
    listing.add_argument("--unsubmitted", action="store_true", help="本轮无正式提交记录")
    listing.add_argument("--failed", action="store_true", help="曾记录测试或判题失败")
    commands.add_parser("start", help="从查题 JSON 建立笔记，保留已有内容")
    for action, hint in (
        ("show", "按题号回看"),
        ("redo", "明确重做时开始下一轮"),
        ("add", "追加讨论并更新摘要"),
        ("code", "保存当前实现"),
        ("result", "记录已有 CLI 结果"),
    ):
        sub = commands.add_parser(action, help=hint)
        sub.add_argument("number", help="力扣页面题号")
        if action == "show":
            view = sub.add_mutually_exclusive_group()
            view.add_argument("--summary", action="store_true", help="查看解题摘要")
            view.add_argument(
                "--progress", action="store_true", help="只看进度，隐藏提示、标签和方案"
            )
        if action == "add":
            sub.add_argument("stage", choices=STAGES)
            sub.add_argument("--brief", help="概括本次思路、方案、纠错或进度")
            sub.add_argument("--time", help="时间复杂度")
            sub.add_argument("--space", help="空间复杂度")
            sub.add_argument("--review", action="store_true", help="标为待复习")
        if action == "result":
            sub.add_argument("kind", choices=RESULTS)
        if action in ("code", "result"):
            sub.add_argument("--lang", required=True, choices=("java", "python", "python3"))
    try:
        run(parser.parse_args())
    except CliError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except (KeyError, TypeError, ValueError, AttributeError):
        print("输入格式不符合要求，请核对题号、笔记内容或 CLI JSON。", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print("本地读写失败，请核对工作目录、索引和文件权限。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
