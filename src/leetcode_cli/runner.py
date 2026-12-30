"""显式运行本地解答。只在临时目录中编译和执行。"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .transport import CliError
from .workspace import execution_context, load_cases

LOCAL_TIMEOUT = 15
ERROR_TAIL = 2000

PY_DRIVER = """
import json, runpy, sys, typing
from contextlib import redirect_stdout
method, cases = json.load(sys.stdin)
answers = []
with redirect_stdout(sys.stderr):
    solution = runpy.run_path(sys.argv[1], init_globals=vars(typing).copy())["Solution"]
    for args in cases:
        answers.append(getattr(solution(), method)(*args))
print(json.dumps(answers, allow_nan=False))
"""

JAVA_DRIVER = r"""
import java.util.*;
import java.lang.reflect.Array;

class LcTests {
    static String json(Object obj) {
        if (obj == null) return "null";
        if (obj instanceof Number || obj instanceof Boolean) return obj.toString();
        if (obj instanceof String || obj instanceof Character) {
            StringBuilder text = new StringBuilder("\"");
            for (char c : obj.toString().toCharArray()) {
                if (c == '"' || c == '\\') text.append('\\');
                if (c < 32) text.append(String.format("\\u%04x", (int)c));
                else text.append(c);
            }
            return text.append('"').toString();
        }
        StringJoiner out = new StringJoiner(",", "[", "]");
        if (obj instanceof Iterable<?>) {
            for (Object item : (Iterable<?>)obj) out.add(json(item));
        } else if (obj.getClass().isArray()) {
            for (int i = 0; i < Array.getLength(obj); i++) out.add(json(Array.get(obj, i)));
        } else throw new IllegalArgumentException("不支持的返回类型");
        return out.toString();
    }

    public static void main(String[] args) throws Exception {
        java.io.PrintStream result = System.out;
        System.setOut(System.err);
        StringJoiner out = new StringJoiner(",", "[", "]");
        // CALLS
        result.println(out);
    }
}
"""


def execute(command, folder, stdin=""):
    env = {k: v for k, v in os.environ.items() if not k.startswith("LEETCODE_")}
    try:
        proc = subprocess.run(
            command,
            cwd=folder,
            input=stdin,
            encoding="utf-8",
            capture_output=True,
            timeout=LOCAL_TIMEOUT,
            env=env,
        )
    except FileNotFoundError:
        raise CliError(f"找不到 {command[0]}，请安装对应运行环境。") from None
    except subprocess.TimeoutExpired:
        raise CliError(f"本地编译或运行超过 {LOCAL_TIMEOUT} 秒。") from None
    if proc.returncode:
        raise CliError(f"本地编译或执行失败。\n{proc.stderr[-ERROR_TAIL:]}", 3)
    return proc.stdout


def java_type(kind):
    if kind.endswith("[]"):
        return java_type(kind[:-2]) + "[]"
    if kind not in {"integer", "int", "long", "double", "string", "boolean", "char"}:
        raise CliError(f"Java 本地测试暂不支持 {kind}，请使用 lc run。")
    return {"integer": "int", "string": "String"}.get(kind, kind)


def literal(value, kind):
    if kind.endswith("[]") and isinstance(value, list):
        elements = ", ".join(literal(v, kind[:-2]) for v in value)
        return "new " + java_type(kind) + "{" + elements + "}"
    if isinstance(value, (list, dict)):
        raise CliError("样例参数类型与 Java 方法签名不一致。")
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if kind == "char":
        return raw + ".charAt(0)"
    return raw + "L" if kind == "long" else raw


def java_answers(folder, source, method, params, cases):
    calls = []
    for case in cases:
        args = ", ".join(literal(arg, param["type"]) for arg, param in zip(case["args"], params))
        calls.append(f"out.add(json(new Solution().{method}({args})));")
    driver = folder / "LcTests.java"
    driver.write_text(JAVA_DRIVER.replace("// CALLS", "\n".join(calls)), encoding="utf-8")
    execute(["javac", "-encoding", "UTF-8", "-d", str(folder), str(source), str(driver)], folder)
    return execute(["java", "-cp", str(folder), "LcTests"], folder)


def matches(actual, expected):
    # Python 中 True == 1，判题时应区分布尔值和数字。
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual is expected
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(matches(a, b) for a, b in zip(actual, expected))
    return actual == expected


def test_solution(problem, lang, source):
    cases = load_cases(source.parent)
    metadata = problem["meta"]
    method = metadata.get("name") or ""
    params = metadata.get("params") or []
    if not re.fullmatch(r"[a-zA-Z_]\w*", method) or metadata.get("systemdesign"):
        raise CliError("仅支持普通 Solution 方法，设计类题目请用 lc run。")
    if any(len(c["args"]) != len(params) for c in cases):
        raise CliError("样例参数数量与方法签名不一致，请检查 cases.json。")
    code = source.read_text(encoding="utf-8")
    with TemporaryDirectory(prefix="lc-test-") as temp:
        folder = Path(temp)
        source = folder / source.name
        source.write_text(code, encoding="utf-8")
        if lang == "java":
            raw = java_answers(folder, source, method, params, cases)
        else:
            data = json.dumps([method, [c["args"] for c in cases]])
            raw = execute([sys.executable, "-I", "-c", PY_DRIVER, str(source)], folder, data)
    try:
        answers = json.loads(raw)
    except ValueError:
        raise CliError("无法解析本地解答的输出。") from None
    if not isinstance(answers, list) or len(answers) != len(cases):
        raise CliError("本地解答返回的结果数量不正确。")
    results = []
    for case, answer in zip(cases, answers):
        result = {"args": case["args"], "actual": answer, "passed": None}
        if "expected" in case:
            result.update(expected=case["expected"], passed=matches(answer, case["expected"]))
        results.append(result)
    return {"cases": results, "context": execution_context(problem, lang, "test", code)}
