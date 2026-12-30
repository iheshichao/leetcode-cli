# LeetCode CLI · 力扣中国站

在终端里用中文找题、生成 Python 或 Java 模板、离线跑样例。需要在线判题时，再登录力扣中国站。所有查询都支持 `--json`，可供脚本和 AI Agent 使用。

```text
$ lc 预览 随机来一道简单的数组题
对应命令  lc random --difficulty easy --tag array
```

[快速开始](#快速开始) · [中文用法](#用中文描述) · [本地刷题](#本地刷题) · [在线判题](#账号与在线判题) · [常见问题](#常见问题)

## 快速开始

需要 Python 3.11 或更高版本。基础命令仅依赖 Python 标准库，[浏览器登录](#浏览器登录)另需安装可选依赖。若要在本地测试 Java 解答，还需将 `javac` 和 `java` 加入 PATH，项目已用 JDK 21 验证。

在 macOS 或 Linux 上获取当前开发版，进入项目目录就能试用。以下两条 `./lc` 命令不访问力扣，也不需要登录。

```bash
git clone https://github.com/iheshichao/leetcode-cli.git
cd leetcode-cli
./lc
./lc 题单
```

想在其他目录直接使用 `lc`，可在项目目录创建虚拟环境并安装。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
lc --help
```

在新终端中需重新激活虚拟环境。下文的 `./lc` 适用于项目根目录，安装后可替换为 `lc`。

| 想做什么 | 命令 | 需要的条件 |
| --- | --- | --- |
| 学习中文用法 | `lc`、`lc 预览 今天刷什么` | 离线可用 |
| 查看题目和学习计划 | `lc 第 1 题`、`lc plan show hot100` | 联网，会员题受账号权限限制 |
| 创建本地解答 | `lc 生成第1题的Java模板` | 联网获取模板 |
| 检查自己的解答 | `lc 用Java本地测试第1题` | 已初始化且已编写解答，可离线执行 |
| 查看进度、试运行或正式提交 | `lc stats`、`lc run 1`、`lc submit 1` | 联网并登录，后两者会上传源代码 |

## 用中文描述

只记 `lc` 即可。直接输入 `lc` 看示例，未安装时在项目根目录用 `./lc`。中文可以加空格，也可以整句加引号。加上“预览”只显示对应命令，不联网、不执行。

```bash
lc 预览 随机来一道简单的数组题
lc 今天刷什么
lc 第 1 题
lc 两数之和
lc 找 5 道中等难度的动态规划题 --json
lc 从热题100里随机抽一道
lc 生成第1题的Java模板
lc 用Java本地测试第1题
lc 查看我的刷题进度
lc 最近十条提交记录
```

中文描述由[本地规则](src/leetcode_cli/description.py)解析，不调用大模型。筛题可组合难度和一个常用标签，数量支持阿拉伯数字及中文一到十。指定一道时随机抽题，多道时按列表返回。要按标题查找标签同名的题目，用 `lc 搜索 二分查找`。

**不要在描述中填写凭据。** 未识别的普通文本可能作为搜索关键词发送给力扣。模糊的提交或运行请求会提示重试，明确指定题号的中文提交仍需在终端确认。

## 查询与学习计划

```bash
./lc list --difficulty easy --tag array --page 1 --limit 10
./lc search "两数之和"
./lc show 1
./lc show two-sum --json
./lc show "LCR 001"
./lc show https://leetcode.cn/problems/two-sum/description/
./lc daily
./lc random --difficulty medium
./lc plan list
./lc plan show hot100
./lc plan random interview150
./lc open two-sum
```

- `list`、`search`、`random` 支持 `easy`、`medium`、`hard` 和可重复的 `--tag`。随机选题先取总数，再请求随机位置的一题，可能包含会员题。
- 题号按字符串精确匹配搜索结果，未命中可直接传 slug 或中国站题目链接。slug 保留大小写。题目内容优先中文，缺失时用英文。
- `plan list` 列出内置别名。`plan show` 和 `plan random` 也接受学习计划 URL 末尾的 slug。

### JSON 与退出码

`--json` 可放在子命令前后。以下示例可离线验证脚本接收到的数据。

```text
$ lc 预览 找 5 道中等难度的动态规划题 --json
{"command": "lc list --difficulty medium --tag dynamic-programming --limit 5"}
```

结果写入 stdout，命令错误写入 stderr。退出码 0 表示命令执行完成，1 表示网络、权限或数据问题，2 表示参数或确认缺失，3 表示编译、执行或答案检查失败，130 表示用户中断。检查本地样例要读取 `cases[].passed`，在线判题要读取 `passed`。值为 `null` 表示未校验。

## 本地刷题

```bash
./lc init 1 --lang python
# 编辑 solutions/two-sum/solution.py
./lc test 1 --lang python
./lc init 1 --lang java
# 编辑 solutions/two-sum/Solution.java
./lc test 1 --lang java --json
```

`init` 联网获取模板，只创建缺失的文件。工作目录内的 `.lc.sqlite3` 保存页面题号、内部题号、slug 和方法签名，按题号或 slug 索引，迁移时请一起保留。两种语言共享题目目录下的 `cases.json`。样例可手动修改，例如以下自定义输入。

```json
[{"args": [[4, 8, 13], 17], "expected": [0, 2]}]
```

`test` 只运行本地文件，在临时目录内执行普通 `Solution` 方法。请先检查源文件，子进程具有当前用户权限。每条样例按方法签名依次传参。输出示例无法解析成单行 JSON 时，手动填写 `expected`，省略则仅展示实际结果。输入无法解析时，需自行补充样例。

本地按 JSON 值和数组顺序比较，不处理多解、浮点容差或自定义判题。适用于基本类型和数组。设计类、链表、二叉树、原地修改等题目建议使用 `run --input`。同一题已有两种语言时，请传 `--lang` 或设置默认语言。

可选配置位于 `~/.config/leetcode-cli/config.toml`。相对工作目录以执行命令的位置为准。用 `LEETCODE_HOME` 指定其他配置目录。

```toml
workspace = "solutions"
language = "python3"
```

### 用 Codex 续做和复习

仓库提供 [leetcode-skill](skills/leetcode-skill/SKILL.md)。首次安装时在项目根目录执行以下命令。已有同名 Skill 时先比对本地改动。

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R skills/leetcode-skill "${CODEX_HOME:-$HOME/.codex}/skills/"
```

Skill 默认使用 `~/workspace/AI/leetcode-cli` 下的虚拟环境。其他安装位置可在启动 Codex 前设置 `LEETCODE_CLI_ROOT` 为项目绝对路径。更新 CLI 源码后，非可编辑安装需重新执行 `python -m pip install .`。

在 Codex 中可以说“继续第 15 题，给我一个提示”“列出还没提交的练习”或“重新做第 15 题，先别给答案”。按题号优先读取本地记录。纯查题或回看不写入，开始练习后由 Codex 调用脚本更新 `solutions/notes/<页面题号>.md` 的摘要、分轮过程、代码与结果。直接运行 CLI 不会自动生成笔记。笔记目录默认由 Git 忽略。

```bash
.venv/bin/python -IB skills/leetcode-skill/scripts/notes.py list --unfinished
.venv/bin/python -IB skills/leetcode-skill/scripts/notes.py show 15 --summary
```

Skill 默认在提交前用当前代码跑本地样例。失败或未校验时先反馈，在线试运行和正式提交都需用户明确要求。学习状态与力扣的通过记录分开维护。更多用法见[解题笔记说明](skills/leetcode-skill/references/notes.md)。

## 账号与在线判题

### 浏览器登录

在项目根目录使用上面创建的虚拟环境。首次安装浏览器支持后，执行以下登录命令。

```bash
. .venv/bin/activate
python -m pip install '.[browser]'
lc login --browser
lc whoami
```

在新窗口中手动登录力扣中国站。命令会等待 5 分钟，检测到 Cookie 后向力扣确认登录状态，成功后自动关闭窗口并保存会话。访客 Cookie 不会覆盖旧会话。关闭窗口、取消、超时或验证失败都会保留原文件。

浏览器模式使用 Playwright 创建独立的临时窗口，不读取日常浏览器的个人资料。优先使用 Playwright 已安装的 Chromium，否则调用本机 Chrome。若没有可用浏览器，可执行 `python -m playwright install chromium`。中文命令为 `lc 浏览器登录`。

### 手动刷新

| 场景 | 命令 | 操作 |
| --- | --- | --- |
| 希望重新登录并自动更新 | `lc refresh --browser` | 等同于 `lc login --browser`，在新窗口登录 |
| 已在日常浏览器登录 | `lc refresh` 或 `lc 刷新Cookie` | 在终端出现隐藏输入提示后，粘贴本人力扣中国站的单行 Cookie，支持带 `Cookie:` 前缀 |
| 分别输入两项凭据 | `lc login` | 依次隐藏输入 `LEETCODE_SESSION` 和 `csrftoken`，也支持环境变量 `LEETCODE_SESSION` 和 `LEETCODE_CSRFTOKEN` |

手动输入无需安装 Playwright。只取 `LEETCODE_SESSION` 与 `csrftoken`，通过账号校验后替换配置目录的 `session.json`。文件以明文保存，在 macOS/Linux 上权限为 `0600`。不要把 Cookie 写入命令参数、聊天、日志或仓库。`lc logout` 只移除 CLI 的本地会话。

### 查看记录与判题

```bash
./lc whoami
./lc stats
./lc history --limit 10
./lc run 1 --lang python
./lc run 1 --lang java --input inputs.txt
./lc submit 1 --lang java
./lc logout
```

- `history` 支持 `--page`、`--limit` 和上一页返回的 `--last-key`。会话过期时重新登录。
- `run` 上传解答和本地样例试运行，可用 `--input` 指定每个参数占一行的力扣输入文件。`submit` 会正式提交源文件，在终端确认后执行。非交互或 JSON 模式必须加 `--yes`。
- 仅轮询判题状态，不自动重发代码。等待超时后在原工作目录执行 `./lc check <任务ID>`。未取得任务 ID 时先查看提交记录，避免重复提交。
- `test`、`run`、`submit` 的 JSON 包含 `context`，记录页面题号 `id`、`slug`、语言 `lang`、操作 `kind` 及源码摘要 `source_sha256`。`test` 还会返回每个样例的 `args`。在线任务收到 ID 后会将 ID 与上述信息写入工作区的 `.lc.sqlite3`，不在任务表中保存源码或凭据。复查使用原任务的上下文，即使源码已经变化。
- 没有本地记录的旧任务，如果无法从响应确认判题类型，仅有成功状态码时结果为未校验。知道原操作时可使用 `./lc check <任务ID> --kind run` 或 `--kind submit`。这不会补造源码版本记录。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| 终端找不到 `lc` | 在项目根目录执行 `./lc`，或激活安装时使用的虚拟环境。 |
| 离线预览正常，查题失败 | 执行 `./lc doctor`。它匿名检查题号搜索、详情、模板、每日一题和内置题单。连接失败时检查 DNS 与 HTTPS 代理。 |
| 通过题号找不到题目 | 试用 `./lc show two-sum` 或完整题目链接。链接中的大小写需要保留。 |
| 本地测试找不到索引 | 回到执行 `init` 的目录，或把 `workspace` 设置为已有解答目录的绝对路径。 |
| 样例显示“未校验” | 在 `cases.json` 中补充 `expected` 后再次运行 `test`。 |
| 试运行或提交后等待超时 | 用原任务 ID 执行 `lc check`，没有 ID 时先查 `lc history`。 |

## 接口与验证

这是非官方客户端。请在获得授权的范围内使用，遵守[力扣服务条款](https://leetcode.cn/terms/)。站点可能调整接口。自动化测试使用模拟响应。浏览器登录、身份验证、进度及提交历史已在中国站手动验证，在线判题仍待联调。

| 项目 | 取值及用途 |
| --- | --- |
| 站点 | `https://leetcode.cn`，查询使用 `POST /graphql/`，不跟随重定向 |
| 查询 | `problemsetQuestionList`、`question`、`todayRecord`、`studyPlanV2Detail` |
| 账户 | `userStatus`、`userProfileUserQuestionProgress`、`submissionList` |
| 在线判题 | `/problems/{slug}/interpret_solution/` 试运行，`/problems/{slug}/submit/` 提交，`/submissions/detail/{id}/check/` 查询 |
| 题单 | [hot100](https://leetcode.cn/studyplan/top-100-liked/) 和 [interview150](https://leetcode.cn/studyplan/top-interview-150/) |
| 分页与超时 | 从第 1 页开始，每页默认 20 条。HTTP 超时 12 秒，本地编译及运行各 15 秒，错误最多展示末尾 2000 个字符 |
| 判题 | 最多查询 30 次，间隔 1 秒。状态码 10 表示提交通过，试运行另查样例比较结果 |

接口参考 [LeetCode-Query](https://github.com/JacobLinCool/LeetCode-Query/tree/main/src/graphql/leetcode-cn) 和 [leetgo](https://github.com/j178/leetgo/blob/959e9dee05ad2ce7d6f5e8f91e9143428bc6b478/leetcode/client.go)。

## 开发

入口在 `src/leetcode_cli/cli.py`，请求封装在 `transport.py`，题库和账号逻辑分别在 `catalog.py`、`account.py`。本地工作区由 `workspace.py` 管理，`runner.py` 负责执行样例。离线测试使用 `tests/fixtures/` 下自编的求和题，不会登录或提交。

```bash
python3 -m unittest discover -s tests -v
python3 -m pip wheel . --no-deps -w dist
```

如已安装 Ruff，可执行 `ruff check lc src tests skills` 和 `ruff format --check lc src tests skills`。

欢迎通过 [GitHub Issues](https://github.com/iheshichao/leetcode-cli/issues) 反馈问题。请附上 Python 版本、脱敏后的复现命令、预期结果和实际退出码。不要上传会话文件、完整请求头或含有私人路径的日志。
