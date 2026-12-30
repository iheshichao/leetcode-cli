"""管理本地解答、题号映射和可编辑的样例。"""

import hashlib
import json
import re
import sqlite3
from contextlib import closing

from .catalog import identifier, plain_text, slug_value, summary
from .transport import CliError

INDEX = ".lc.sqlite3"
SOURCES = {"python3": "solution.py", "java": "Solution.java"}


def execution_context(problem, lang, kind, code):
    """标记实际运行的源码版本，供复查和本地记录核对。"""
    return {
        "id": problem["id"],
        "slug": problem["slug"],
        "lang": lang,
        "kind": kind,
        "source_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
    }


def save_task(root, task, context):
    with closing(sqlite3.connect(root / INDEX)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS tasks (task TEXT PRIMARY KEY, context TEXT NOT NULL)"
        )
        db.execute("INSERT INTO tasks VALUES (?, ?)", (task, json.dumps(context)))


def task_context(root, task):
    index = root / INDEX
    if not index.is_file():
        return None
    with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'"
        ).fetchone():
            return None
        row = db.execute("SELECT context FROM tasks WHERE task = ?", (task,)).fetchone()
    return json.loads(row[0]) if row else None


def language(value):
    if value == "python":
        return "python3"
    if value not in SOURCES:
        raise CliError("语言应为 python、python3 或 java。")
    return value


def examples(question, metadata):
    raw = question.get("exampleTestcases") or question.get("sampleTestCase") or ""
    width = len(metadata.get("params") or [])
    lines = raw.strip().splitlines()
    if not width or not lines or len(lines) % width:
        return []
    try:
        values = [json.loads(line) for line in lines]
    except ValueError:
        return []
    cases = [{"args": values[i : i + width]} for i in range(0, len(values), width)]
    content = plain_text(question.get("translatedContent") or question.get("content"))
    outputs = re.findall(r"(?im)^\s*(?:输出|output)\s*[:：]\s*([^\n]+)", content)
    if len(outputs) == len(cases):
        for case, output in zip(cases, outputs):
            try:
                case["expected"] = json.loads(output)
            except ValueError:
                pass  # 非 JSON 的示例只展示实际结果
    return cases


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise CliError(f"{path.name} 不是有效的 JSON。") from None


def index_problem(root, problem):
    with closing(sqlite3.connect(root / INDEX)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS problems (
            id TEXT PRIMARY KEY COLLATE NOCASE,
            slug TEXT NOT NULL UNIQUE,
            question_id TEXT NOT NULL,
            meta TEXT NOT NULL
        )""")
        db.execute(
            "INSERT OR IGNORE INTO problems VALUES (?, ?, ?, ?)",
            (problem["id"], problem["slug"], problem["question_id"], json.dumps(problem["meta"])),
        )
        row = db.execute(
            "SELECT id, question_id, meta FROM problems WHERE slug = ?", (problem["slug"],)
        ).fetchone()
        if not row or (row[0], row[1], json.loads(row[2])) != (
            problem["id"],
            problem["question_id"],
            problem["meta"],
        ):
            raise CliError("本地题号或方法签名与站点不一致，请检查工作目录。")


def local_problem(root, value):
    number, slug = identifier(value)
    index = root / INDEX
    if not index.is_file():
        raise CliError("没有本地题目索引，请先执行 lc init。")
    with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            "SELECT id, slug, question_id, meta FROM problems WHERE id = ? OR slug = ?",
            (number, slug),
        ).fetchone()
    if not row:
        raise CliError("找不到本地题目，请先执行 lc init。")
    data = dict(row)
    slug_value(data["slug"])
    if not data["question_id"].isdecimal():
        raise CliError("本地内部题号格式错误。")
    data["meta"] = json.loads(data["meta"])
    return data


def initialize(root, question, lang):
    data = summary(question)
    snippet = next(
        (s["code"] for s in question.get("codeSnippets") or [] if s["langSlug"] == lang), None
    )
    if not snippet:
        raise CliError("该题没有可用的语言模板，请检查语言及会员权限。")
    folder = root / data["slug"]
    if folder.is_symlink():
        raise CliError("题目目录不能使用符号链接。")
    source = folder / SOURCES[lang]
    if source.exists():
        raise CliError(f"{source} 已存在，未覆盖。")
    metadata = json.loads(question.get("metaData") or "{}")
    problem = {
        "id": data["id"],
        "slug": data["slug"],
        "question_id": str(question["questionId"]),
        "meta": metadata,
    }
    folder.mkdir(parents=True, exist_ok=True)
    index_problem(root, problem)
    cases = folder / "cases.json"
    if not cases.exists():
        with cases.open("x", encoding="utf-8") as out:
            json.dump(examples(question, metadata), out, ensure_ascii=False, indent=2)
            out.write("\n")
    if lang == "java" and "import java.util.*;" not in snippet:
        snippet = "import java.util.*;\n\n" + snippet
    with source.open("x", encoding="utf-8") as out:
        out.write(snippet.rstrip() + "\n")
    return {"source": str(source), "cases_file": str(folder / "cases.json"), "lang": lang}


def locate(root, value, requested=None):
    data = local_problem(root, value)
    folder = root / data["slug"]
    langs = [lang for lang, file in SOURCES.items() if (folder / file).is_file()]
    if not requested and len(langs) > 1:
        raise CliError("存在多种解答，请用 --lang 选择语言。")
    if not langs or (requested and requested not in langs):
        raise CliError("找不到解答文件，请先执行 lc init。")
    lang = requested or langs[0]
    source = folder / SOURCES[lang]
    if source.is_symlink() or folder.is_symlink():
        raise CliError("解答目录和源文件不能使用符号链接。")
    return data, lang, source


def load_cases(folder):
    cases = read_json(folder / "cases.json")
    if not cases or not isinstance(cases, list):
        raise CliError('请在 cases.json 中添加样例，例如 [{"args":[1,2],"expected":3}]。')
    if any(not isinstance(c, dict) or not isinstance(c.get("args"), list) for c in cases):
        raise CliError("每条样例必须包含 args 数组。")
    return cases


def run_input(source):
    cases = load_cases(source.parent)
    return "\n".join(
        json.dumps(arg, ensure_ascii=False, separators=(",", ":"))
        for case in cases
        for arg in case["args"]
    )
