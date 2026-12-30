"""中文终端展示。JSON 使用原始字段，便于脚本调用。"""

import json
import re
from datetime import datetime

LEVELS = {"easy": "简单", "medium": "中等", "hard": "困难"}
LABELS = {
    "command": "对应命令",
    "username": "用户名",
    "slug": "标识",
    "premium": "会员",
    "source": "解答文件",
    "cases_file": "测试样例",
    "lang": "语言",
    "url": "链接",
    "message": "提示",
    "solved": "已通过",
    "attempted": "尝试中",
    "untouched": "未尝试",
    "question": "题库与详情",
    "daily": "每日一题",
    "plans": "题单题数",
    "task": "判题任务",
    "state": "判题状态",
    "passed": "结果",
    "status_msg": "站点消息",
    "status_runtime": "耗时",
    "status_memory": "内存",
    "total_correct": "通过用例",
    "total_testcases": "用例总数",
    "code_answer": "实际结果",
    "code_output": "程序输出",
    "expected_code_answer": "预期结果",
    "expected_output": "预期输出",
    "compile_error": "编译错误",
    "runtime_error": "运行错误",
    "last_testcase": "最后用例",
}
VERDICT = {True: "通过", False: "未通过", None: "未校验"}


def show_value(value):
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "是" if value else "否"
    return json.dumps(value, ensure_ascii=False)


def title(row):
    level = LEVELS.get(row["difficulty"].lower(), row["difficulty"])
    group = f"[{row['group']}] " if row.get("group") else ""
    rate = f"  {row['ac_rate']:.1%}" if row.get("ac_rate") is not None else ""
    return f"{row['id']:>5}  {level}  {group}{row['title']}{rate}" + (
        "  [会员]" if row["paid"] else ""
    )


def lines(data):
    if "items" in data:
        yield from (title(row) for row in data["items"])
        yield f"本页 {len(data['items'])} 题，共 {data['total']} 题"
    elif "id" in data:
        if "date" in data:
            yield f"每日一题  {data['date']}"
        yield title(data)
        if data["tags"]:
            yield " · ".join(data["tags"])
        yield data["url"]
        if "description" in data:
            yield "\n" + data["description"]
        for i, hint in enumerate(data.get("hints", []), 1):
            yield f"提示 {i}  {hint}"
    elif "cases" in data:
        for i, case in enumerate(data["cases"], 1):
            expected = f"  预期 {show_value(case['expected'])}" if "expected" in case else ""
            yield f"样例 {i}  {VERDICT[case['passed']]}  实际 {show_value(case['actual'])}{expected}"
    elif isinstance(data.get("plans"), list):
        for plan in data["plans"]:
            yield f"{plan['alias']:<15}  {plan['title']}  ({plan['slug']})"
    elif "submissions" in data:
        for row in data["submissions"]:
            when = datetime.fromtimestamp(int(row["timestamp"])).strftime("%Y-%m-%d %H:%M")
            yield f"{row['id']}  {when}  {row['lang']}  {row['statusDisplay']}  {row['title']}"
        if not data["submissions"]:
            yield "没有提交记录。"
        if data.get("more") and data.get("last_key"):
            yield f"下一页游标  {data['last_key']}"
    else:
        for key, value in data.items():
            if key == "context":
                continue
            text = VERDICT[value] if key == "passed" else show_value(value)
            yield f"{LABELS.get(key, key)}  {text}"


def render(data):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", "\n".join(lines(data)))
