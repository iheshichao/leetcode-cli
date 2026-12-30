"""通过已安装的 leetcode-cn-cli 查询本人做题状态，全程只读。"""

import argparse
import json
import sys
from itertools import islice
from pathlib import Path

try:
    from leetcode_cli.account import whoami
    from leetcode_cli.catalog import Catalog
    from leetcode_cli.transport import CliError, Transport, read_session, settings
except ModuleNotFoundError:
    sys.exit("请用安装了 leetcode-cn-cli 的虚拟环境运行本脚本。")

STATUS = {"solved": "AC", "attempted": "TRIED", "unseen": "NOT_STARTED"}
PAGE_SIZE = 100


def pages(catalog, status, **filters):
    """完整遍历时校验总数，避免在题库变动或分页重复时错误标为已完成。"""
    seen = set()
    total = None
    while True:
        page = catalog.listing(skip=len(seen), limit=PAGE_SIZE, status=STATUS[status], **filters)
        if total is None:
            total = page["total"]
        if total != page["total"] or (page["more"] and not page["items"]):
            raise CliError("题库分页发生变化，请重新查询。")
        for row in page["items"]:
            if row["slug"] in seen:
                raise CliError("题库返回了重复题目，请重新查询。")
            seen.add(row["slug"])
            yield row
        if not page["more"]:
            if len(seen) != total:
                raise CliError("返回的题目数量与站点总数不符，请重新查询。")
            return


def candidates(catalog, args):
    difficulty = args.difficulty.upper() if args.difficulty else None
    if not args.plan:
        yield from pages(catalog, args.status, difficulty=difficulty, tags=args.tag)
        return

    plan = catalog.plan(args.plan)["items"]
    if args.status == "unseen" and not args.tag:
        # 题单没有提交状态。扣除两类已尝试题，避免下载整站几千道未做题。
        tried = {r["slug"] for s in ("solved", "attempted") for r in pages(catalog, s)}
        eligible = {r["slug"] for r in plan} - tried
    else:
        eligible = {
            r["slug"] for r in pages(catalog, args.status, difficulty=difficulty, tags=args.tag)
        }
    for row in plan:
        if row["slug"] in eligible and (not difficulty or row["difficulty"].upper() == difficulty):
            eligible.remove(row["slug"])
            yield row


def query(catalog, args):
    studied = set()
    if args.status == "unseen" and not args.include_notes:
        folder = Path(settings().get("workspace", "solutions")).expanduser() / "notes"
        if folder.is_symlink():
            raise CliError("笔记目录不能使用符号链接。")
        studied = {
            path.stem for path in folder.glob("*.md") if not path.is_symlink() and path.is_file()
        }
    rows = (
        row
        for row in candidates(catalog, args)
        if row["id"] not in studied and (not args.free or not row["paid"])
    )
    selected = list(islice(rows, args.limit + 1)) if args.limit else list(rows)
    more = bool(args.limit and len(selected) > args.limit)
    if more:
        selected.pop()
    fields = ("id", "title", "difficulty", "slug", "url", "paid", "group")
    return {
        "status": args.status,
        "count": len(selected),
        "more": more,
        "items": [{k: row[k] for k in fields if k in row} for row in selected],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("status", choices=STATUS, help="已通过、尝试未通过、从未尝试")
    parser.add_argument("--difficulty", choices=("easy", "medium", "hard"))
    parser.add_argument("--tag", action="append", help="力扣标签 slug，可重复")
    parser.add_argument("--plan", help="hot100、interview150 或题单 slug")
    parser.add_argument("--free", action="store_true", help="排除会员题")
    parser.add_argument("--include-notes", action="store_true", help="unseen 只按站点状态筛选")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--limit", type=int, help="最多返回多少题，未做题默认只取 10 道")
    size.add_argument("--all", action="store_true", help="返回全部匹配题目")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 必须为正整数")
    if args.status == "unseen" and not args.limit and not args.all:
        args.limit = 10
    try:
        http = Transport(read_session())
        whoami(http)
        result = query(Catalog(http), args)
    except CliError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return exc.code
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        print('{"error":"读取会话或力扣返回数据失败，请检查登录和接口状态。"}', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
