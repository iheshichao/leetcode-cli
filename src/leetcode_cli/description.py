"""将常用中文说法转换成现有参数列表，不执行 shell 命令。"""

import re

from .transport import CliError

EXAMPLES = """直接说想做什么，例如
  lc 今天刷什么
  lc 第 1 题
  lc 两数之和
  lc 随机来一道简单的数组题
  lc 找 5 道中等难度的动态规划题
  lc 从热题100里随机抽一道
  lc 浏览器登录
  lc 刷新Cookie
  lc 查看我的刷题进度
  lc 题单

在描述前加「预览」可离线查看对应命令。用 lc --help 查看完整帮助。"""

LEVELS = {"简单": "easy", "容易": "easy", "中等": "medium", "困难": "hard"}
TAGS = {
    "数组": "array",
    "字符串": "string",
    "哈希表": "hash-table",
    "哈希": "hash-table",
    "动态规划": "dynamic-programming",
    "链表": "linked-list",
    "二叉树": "binary-tree",
    "双指针": "two-pointers",
    "滑动窗口": "sliding-window",
    "二分查找": "binary-search",
    "贪心": "greedy",
    "排序": "sorting",
    "回溯": "backtracking",
    "栈": "stack",
    "队列": "queue",
    "图": "graph",
    "树": "tree",
    "数学": "math",
    "深度优先搜索": "depth-first-search",
    "广度优先搜索": "breadth-first-search",
}
ALIASES = {
    "今日一题": "daily",
    "每日一题": "daily",
    "今天的题": "daily",
    "今天刷什么": "daily",
    "今日题目": "daily",
    "今天的题目": "daily",
    "今天的每日一题": "daily",
    "今天的每日一题是什么": "daily",
    "题库": "list",
    "题目列表": "list",
    "当前用户": "whoami",
    "我是谁": "whoami",
    "刷题进度": "stats",
    "刷题统计": "stats",
    "做题统计": "stats",
    "我刷了多少题": "stats",
    "登录": "login",
    "登陆": "login",
    "刷新登录": "refresh",
    "刷新登陆": "refresh",
    "退出登录": "logout",
    "检查连接": "doctor",
}
PLANS = {
    "热题100": "hot100",
    "hot100": "hot100",
    "面试经典150": "interview150",
    "面试150": "interview150",
    "interview150": "interview150",
}
NUMBER = r"第?([0-9]+)(?:道题|题|号题?)?"
NUMERALS = {word: str(i) for i, word in enumerate("一二三四五六七八九十", 1)}
LANG = r"(java|python3?)"
ACTION = {"打开": "open", "初始化": "init", "本地测试": "test", "测试": "test", "提交": "submit"}


def practice(text):
    """完整消费练习描述，避免把含有标签的题名当作筛选条件。"""
    random_pick = "随机" in text
    text = text.replace("随机", "", 1)
    plan = re.fullmatch(
        rf"(?:从)?({'|'.join(PLANS)})(?:题单|题)?(?:里|中)?"
        r"((?:抽|来|选|挑)?1(?:道题?|题))?",
        text,
        re.I,
    )
    if plan:
        return ["plan", "random" if random_pick or plan[2] else "show", PLANS[plan[1].lower()]]

    rest = re.sub(r"^(?:给我|我想)?(?:推荐|来|抽|选|挑|找|列出|练习|练|刷|做)?", "", text)
    amount = re.search(r"([0-9]+)(?:道|个|题)", rest)
    if amount:
        rest = rest[: amount.start()] + rest[amount.end() :]
    level = next((key for key in LEVELS if key in rest), None)
    if level:
        rest = rest.replace(level, "", 1)
    tag = next((key for key in TAGS if key in rest), None)
    if tag:
        rest = rest.replace(tag, "", 1)
    if re.sub(r"难度为?|相关|关于|类型|的|题目|题|类|几道", "", rest):
        return None
    if not (tag or level or amount or random_pick):
        return None
    count = int(amount[1]) if amount else None
    if random_pick and count not in (None, 1):
        raise CliError("随机抽题每次只抽一道。列出多道题可以说「找 5 道数组题」。", 2)
    args = ["random"] if count == 1 or random_pick else ["list"]
    if level:
        args.extend(["--difficulty", LEVELS[level]])
    if tag:
        args.extend(["--tag", TAGS[tag]])
    if count is not None and count != 1:
        args.extend(["--limit", str(count)])
    return args


def translate(words):
    if any(word.startswith("-") for word in words):
        raise CliError("中文描述只支持 --json 选项，其他参数请搭配英文命令使用。", 2)
    raw = " ".join(words).strip().rstrip("？?！!。")
    raw = re.sub(
        r"^请?\s*(?:帮我|麻烦|我想)?\s*(?:查看|看看|查找一下|查一下|找一下|看一下|查询|查下|看|查)?\s*",
        "",
        raw,
    )
    if m := re.fullmatch(r"(?:搜索|搜一下|搜)\s*(.+)", raw):
        return ["search", m[1]]
    text = re.sub(r"\s+", "", raw)
    name = text.removeprefix("我的")
    if name in ("浏览器登录", "浏览器登陆"):
        return ["login", "--browser"]
    if name.lower() == "刷新cookie":
        return ["refresh"]
    if name in ALIASES:
        return [ALIASES[name]]
    if name in ("题单", "题单列表", "学习计划", "有哪些题单"):
        return ["plan", "list"]
    text = re.sub(r"两(?=[道条])", "2", text)
    text = re.sub(
        r"(?<![一二三四五六七八九十])([一二三四五六七八九十])(?=[道个题条次])",
        lambda m: NUMERALS[m[1]],
        text,
    )
    if m := re.fullmatch(r"(?:我的)?(?:最近的?)?(?:([0-9]+)(?:条|次))?提交(?:记录|历史)", text):
        return ["history", "--limit", m[1]] if m[1] else ["history"]
    if m := re.fullmatch(NUMBER, text):
        return ["show", m[1]]
    if m := re.fullmatch(r"(LCR|LCP|LCS)([0-9]+)", text, re.I):
        return ["show", f"{m[1].upper()} {m[2]}"]
    if raw.startswith("https://") or re.fullmatch(r"[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)+", raw):
        return ["show", raw]
    if m := re.fullmatch(rf"(?:用{LANG})?(打开|初始化|本地测试|测试|提交){NUMBER}", text, re.I):
        return [ACTION[m[2]], m[3]] + (["--lang", m[1].lower()] if m[1] else [])
    if m := re.fullmatch(rf"生成{NUMBER}的?{LANG}(?:代码)?模板", text, re.I):
        return ["init", m[1], "--lang", m[2].lower()]
    if args := practice(text):
        return args
    if not text or re.search(
        r"提交|上传|运行|登[录陆]|刷新|密码|执行|测试|初始化|删除|生成|随机|推荐|打开|cookie",
        text,
        re.IGNORECASE,
    ):
        raise CliError("没能确定要执行的操作。输入 lc 看示例，按题名查找可用「lc 搜索 题名」。", 2)
    return ["search", raw]
