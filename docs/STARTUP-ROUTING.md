# 启动路由：为什么只有这么多字

这份文档解释 `project-initial` 的启动链设计，以及 `python init.py` 打印的 token 预算从何而来。它不参与 Agent 的默认启动路径；当你想改 `AGENTS.md`、`config/triad.json` 或预算规则时再读。

## 问题

大多数 Agent 配置会在启动阶段就把治理文档、控制面规则、门禁说明和示例一次性塞进上下文，常见开销是 5,000–80,000 tokens。真正被用到的往往只是其中与当前任务相关的一小部分。

`project-initial` 的目标是让**首次启动路径 ≤ 2,500 tokens**。手段不是压缩文档，而是把“读什么”变成路由问题：启动链里只放索引和契约入口，规则正文留在 `.ai-triad/` 中按需加载。

## 三层加载模型

| 层 | 内容 | 何时进入上下文 |
| --- | --- | --- |
| 路由层 | 根目录 `AGENTS.md`、`config/triad.json` | 每次启动。只告诉 Agent 有哪些面、入口在哪、什么不要预加载。 |
| 契约层 | 三件套各自的 `AGENTS.md` | 任务命中某个面时加载对应的那一份。 |
| 资产层 | `docs/`、`decisions/`、`reports/`、`examples/`、`oracle/`、`artifacts/`、`.agent-manager/`、`src/`、`tests/` 等 | 仅当任务明确需要，由 Agent 显式读取具体文件。 |

`AGENTS.md` 里的路由表由 `init.py` 根据 `config/triad.json` 生成（标记为 `project-initial:routing:start` / `project-initial:routing:end`）。改路由描述或挂载路径时改配置，不要手改生成块——手改会在下次运行时被覆盖，`--check` 也会报告它已过期。

## 资源拉取与规范加载是两件事

- **资源拉取**发生在 `init.py`：启动时按锁把三件套完整浅克隆到 `.ai-triad/`；项目展开期间不自动重新克隆。只有显式升级锁、`--refresh` 或挂载损坏时才重新拉取。
- **规范加载**发生在任务里：收到任务指令后，Agent 先读根 `AGENTS.md`，只选一个匹配的入口契约；契约自身要求再读哪些文档才继续读。`ai-agent-manager` 的 `adapter prepare --task` 是任务级路由入口。
- 不应按每个任务自动拉取上游：那会让锁失效，同一项目在不同 session 使用不同治理/门禁语义，并增加网络、凭据与上下文成本。任务发现规范缺口时，走“升级锁 → `--refresh` → 重跑门禁”的显式流程。

## 启动链包含哪些文件

`init.py` 在生成后统计以下五份文件，全部按 UTF-8 解码后的字符数计算：

| 文件 | 字符数（当前锁定版本） | 作用 |
| --- | ---: | --- |
| `AGENTS.md` | 1,306 | 路由契约与生成的路由表 |
| `config/triad.json` | 847 | 来源、commit 锁、挂载路径、预算 |
| `.ai-triad/AI-Agent-Governance/AGENTS.md` | 3,653 | 治理面入口契约 |
| `.ai-triad/ai-agent-manager/AGENTS.md` | 1,324 | 控制面入口契约 |
| `.ai-triad/ai-coding/AGENTS.md` | 2,709 | 交付门禁面入口契约 |
| **合计** | **9,839** | **≈ 2,460 tokens** |

- 估算公式：`ceil(总字符数 / chars_per_token)`，`chars_per_token` 默认 4，对应“约 4 字符 / token”的常用粗算。
- 预算：`budget_tokens` 默认 2,500。当前余量 40 tokens。
- 超出预算时 `init.py` 打印 `[warn]` 并继续（退出码仍为 0）；`--check` 同样只警告不失败。预算的作用是提醒“启动链里混进了重型文件”，不是精确计费。

> 这是保守程度有限的粗估：中文在真实 tokenizer 下通常高于 4 字符 / token，而英文往往接近或低于 4。它适合做趋势和护栏，不应被当作账单。若启动链接近上限，优先删减内容而不是调高 `budget_tokens`。

## 为什么把 `triad.json` 也算进去

Agent 实际启动时会读它来确认挂载路径和锁定版本，所以它是真实成本的一部分，而不是“配置外”的免费文件。把它压到 847 字符（保留完整 40 位 commit SHA）是有意的：可读、可手改、可审计，同时不挤占预算。

## 三件套的版本锁

`config/triad.json` 中每个条目同时记录 `ref` 和 `commit`：

- `commit` 非空时，`init.py` 直接按完整 SHA 浅取（`git fetch --depth 1 origin <sha>`），不跟随分支漂移。
- 已有挂载的 `HEAD` 与锁不一致时，默认运行直接报错并提示 `python init.py --refresh`，不会悄悄把 Agent 路由到另一个版本。
- `commit` 为 `null` 时退化为跟踪 `ref` 最新提交；脚本仍可使用，但可复现性下降，不建议在共享配置里这样写。
- 远端不支持 shallow 时（如 dumb HTTP）自动退化为完整 fetch；Git for Windows 的 schannel 在非交互宿主下报 `SEC_E_NO_CREDENTIALS` 时自动改用 OpenSSL 重试一次。

## 上游更新检查与升级节奏

`python init.py --check-updates` 是只读联网模式：对每个条目用 `git ls-remote` 解析 `ref` 对应的上游 tip，与 `commit` 比较并报告 `up to date` / `update available`。它不写配置、不刷新路由块、不触碰挂载；成功执行时即使有可用更新也以 0 退出，网络或解析失败以非 0 退出。

检查节奏：项目启动时；每个里程碑或阶段门禁前；任务确实发现规范缺口时。确认升级的步骤：审查上游变更 → 修改 `config/triad.json` 的 `commit` → `python init.py --refresh` → `python init.py --check` 与测试 → 提交 `config/triad.json` 和刷新后的 `AGENTS.md`。不要在任务中途静默升级。

## fail-closed 在哪里

1. 配置不合法（缺少 triad 条目、挂载不在 `.ai-triad/` 下、挂载嵌套、commit 不是 40 位十六进制等）直接报错退出。
2. 挂载已有但不是 git checkout、或 `HEAD` 与锁不一致，报错退出（`--refresh` 可重建）。
3. 任一入口文件（默认 `AGENTS.md`）缺失或解析到挂载之外，报错退出，**不**生成或刷新路由块。
4. 根 `AGENTS.md` 缺少或重复路由标记对，报错退出。
5. `--check` 发现上述任一问题或路由块过期，退出码为 1；预算超限只是警告。

## Handoff 为什么是覆盖式

`AGENTS.md` 要求任务结束时只覆盖根目录 `HANDOFF.md`，格式见 `docs/HANDOFF.template.md`。YAML header 至少记录：

- `triad_lock`：本次任务实际使用的三件套短 SHA（取自 `AGENTS.md` 路由表），让下一个 session 知道用的是哪版规范；
- `loaded`：本次实际读过的入口契约或关键文档，作为指针而不是完整阅读日志；
- `next`：一个明确的下一步动作。

正文不超过 3 行。它是给下一个 session 的“当前指针”，不是追加式日志；日志会不断增长并再次变成上下文黑洞。`HANDOFF.md` 被 `.gitignore` 忽略，属于本地工作状态，不进入仓库历史。

## 明确不进入启动链

- `.ai-triad/*/docs/`、`reports/`、`decisions/` 等治理全文；
- `.ai-triad/ai-agent-manager/.agent-manager/`、`src/`、`tests/`、`examples/`；
- `.ai-triad/ai-coding/` 下的 `oracle/`、`examples/`、`reports/`、`artifacts/`、`data/`、`src/`、`tests/`；
- 三件套的 `README.md`、`CHECKLIST.md`、`CHANGELOG.md` 等——除非任务明确要求。

路由只是入口，不是禁令：Agent 确认需要时可以显式读取上述文件，但读取动作应当由任务触发，而不是在启动时预读。

## 维护规则

- 本仓库不存放三件套源码副本；`.ai-triad/` 始终被忽略，只由 `init.py` 管理。
- 想让更多内容进入启动链，先改 `config/triad.json` 并跑 `python init.py`，看预算报告与 diff；不要静默修改生成的 `AGENTS.md`。
- 三件套自身 `AGENTS.md` 变长时，预算会上升。处理方式优先级：保持启动链不动 → 精简本仓库的路由描述 → 经评审后调整 `budget_tokens`，并在本文件与提交信息里说明理由。
- 修改三件套的治理/控制/门禁规则请到对应仓库进行；`project-initial` 只通过升级 `commit` 锁来吸收它们的变更。
