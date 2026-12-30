"""区分页面题号、URL slug 和判题使用的内部题号。"""

import random
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .transport import CliError, SITE

PLANS = {
    "hot100": ("top-100-liked", "LeetCode 热题 100"),
    "interview150": ("top-interview-150", "面试经典 150 题"),
}
LIST = """query problemsetQuestionList($skip: Int, $limit: Int, $filters: QuestionListFilterInput) {
  problemsetQuestionList(categorySlug: "", skip: $skip, limit: $limit, filters: $filters) {
    total hasMore questions {
      frontendQuestionId title titleCn titleSlug difficulty paidOnly acRate
      topicTags { name nameTranslated slug }
    }
  }
}"""
QUESTION = """query questionData($slug: String!, $templates: Boolean!) {
  question(titleSlug: $slug) {
    questionId questionFrontendId title titleSlug difficulty isPaidOnly
    translatedTitle translatedContent content hints
    topicTags { name translatedName slug }
    metaData @include(if: $templates)
    exampleTestcases @include(if: $templates)
    sampleTestCase @include(if: $templates)
    codeSnippets @include(if: $templates) { langSlug code }
  }
}"""
DAILY = "query questionOfToday { todayRecord { date question { titleSlug } } }"
PLAN = """query studyPlanV2Detail($slug: String!) {
  studyPlanV2Detail(planSlug: $slug) {
    planSubGroups { name questions { questionFrontendId title titleSlug difficulty paidOnly } }
  }
}"""


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.script_starts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "pre"):
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in ("sup", "sub"):
            self.script_starts.append((tag, len(self.parts)))
        elif tag == "img":
            image = dict(attrs)
            self.parts.append(f"[图片 {image.get('src') or image.get('alt', '')}]")

    def handle_endtag(self, tag):
        if tag in ("p", "pre", "li"):
            self.parts.append("\n")
        elif self.script_starts and tag == self.script_starts[-1][0]:
            _, start = self.script_starts.pop()
            value = "".join(self.parts[start:]).strip()
            del self.parts[start:]
            if value:
                marker = "^" if tag == "sup" else "_"
                self.parts.append(marker + (value if value.isalnum() else f"({value})"))

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(markup):
    parser = TextParser()
    parser.feed(markup or "")
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts).replace("\xa0", " ")).strip()


def slug_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
        raise CliError("题目标识无效，请检查题号或链接。")
    return value


def identifier(value):
    value = value.strip()
    if "://" in value:
        url = urlsplit(value)
        parts = url.path.strip("/").split("/")
        if (
            url.scheme != "https"
            or url.netloc != "leetcode.cn"
            or len(parts) < 2
            or parts[0] != "problems"
        ):
            raise CliError("只接受 https://leetcode.cn/problems/ 下的题目链接。")
        return None, slug_value(parts[1])
    if value.isdecimal() or " " in value or "." in value:
        return value, None
    return None, slug_value(value)


def summary(row):
    number = row.get("frontendQuestionId") or row.get("questionFrontendId")
    slug = slug_value(row.get("titleSlug"))
    if not number:
        raise CliError("力扣响应缺少页面题号。")
    tags = row.get("topicTags") or []
    return {
        "id": str(number),
        "title": row.get("titleCn") or row.get("translatedTitle") or row["title"],
        "slug": slug,
        "difficulty": row["difficulty"].capitalize(),
        "ac_rate": row.get("acRate"),
        "paid": bool(row.get("paidOnly") or row.get("isPaidOnly")),
        "tags": [
            tag.get("nameTranslated") or tag.get("translatedName") or tag["name"] for tag in tags
        ],
        "url": f"{SITE}/problems/{slug}/",
    }


def describe(row):
    data = summary(row)
    data["description"] = plain_text(row.get("translatedContent") or row.get("content"))
    if not data["description"]:
        if data["paid"]:
            raise CliError(f"当前账号无权查看该会员题，请在站点确认权限。{data['url']}")
        raise CliError("力扣未返回题目内容。")
    data["hints"] = [plain_text(h) for h in row.get("hints") or []]
    return data


class Catalog:
    def __init__(self, http):
        self.http = http

    def listing(self, skip=0, limit=20, **filters):
        filters = {k: v for k, v in filters.items() if v}
        result = self.http.query(LIST, skip=skip, limit=limit, filters=filters)
        page = result["problemsetQuestionList"]
        return {
            "total": page["total"],
            "more": page["hasMore"],
            "items": [summary(row) for row in page["questions"]],
        }

    def resolve(self, value):
        number, slug = identifier(value)
        if slug:
            return slug
        page = self.listing(searchKeywords=number)
        for item in page["items"]:
            if item["id"].casefold() == number.casefold():
                return item["slug"]
        raise CliError(f"搜索结果中没有精确匹配题号 {number} 的题目，请使用题目链接。")

    def detail(self, value, *, templates=False):
        slug = self.resolve(value)
        question = self.http.query(QUESTION, slug=slug, templates=templates)["question"]
        if not question:
            raise CliError("未找到题目，请检查题号或链接。")
        if question["titleSlug"] != slug:
            raise CliError("返回的题目与请求不一致。")
        return question

    def daily(self):
        records = self.http.query(DAILY)["todayRecord"]
        if not records:
            raise CliError("今天还没有每日一题。")
        record = records[0]
        row = self.detail(record["question"]["titleSlug"])
        return {**describe(row), "date": record["date"]}

    def random(self, filters):
        page = self.listing(limit=1, **filters)
        if not page["total"]:
            raise CliError("没有符合条件的题目。")
        index = random.randrange(page["total"])
        if index:
            page = self.listing(skip=index, limit=1, **filters)
        if not page["items"]:
            raise CliError("题库已变化，请重试。")
        return page["items"][0]

    def plan(self, name):
        slug = PLANS[name][0] if name in PLANS else slug_value(name)
        plan = self.http.query(PLAN, slug=slug)["studyPlanV2Detail"]
        if not plan:
            raise CliError("未找到学习计划，请检查题单名称。")
        items = [
            {**summary(row), "group": group["name"]}
            for group in plan["planSubGroups"]
            for row in group["questions"]
        ]
        if not items:
            raise CliError("该学习计划没有可用的题目。")
        return {"plan": slug, "total": len(items), "items": items}

    def doctor(self):
        question = self.detail("1", templates=True)
        if question["titleSlug"] != "two-sum" or not question.get("codeSnippets"):
            raise CliError("题号解析或模板字段异常。")
        return {
            "question": describe(question)["title"],
            "daily": self.daily()["date"],
            "plans": {name: self.plan(name)["total"] for name in PLANS},
        }
