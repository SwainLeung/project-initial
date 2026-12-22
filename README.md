# project-initial

> 极薄的路由层 + 一次性的脚手架脚本：项目启动时把三件套接到本地，让 Agent 只加载当下需要的那一份契约。

[AI-Agent-Governance](https://github.com/SwainLeung/AI-Agent-Governance)（治理面）、[ai-agent-manager](https://github.com/SwainLeung/ai-agent-manager)（控制面）、[ai-coding](https://github.com/SwainLeung/ai-coding)（交付门禁面 / VibeDelivery）各自维护规则。`project-initial` 不复制、不改写它们，只负责在项目第 0 天用最小的上下文成本把它们接好：仓库本身只保留“指针”和一份确定性的引导脚本。

## 当前状态

- 当前里程碑：**0.1.0**（2026-12-22，尚未打 git tag），变更记录见 [CHANGELOG.md](CHANGELOG.md)
- 交付状态：核心启动闭环可用；12 个离线测试通过，详见 [CHECKLIST.md](CHECKLIST.md)
- 启动链预算：9,839 字符 ≈ 2,460 tokens（预算 2,500，余量 40）
- 三件套锁定：Governance `ac06c69` / Manager `dc6927a` / Coding `534abdd`

## 三条命令

要求：Python 3.9+ 与 Git。

```bash
git clone https://github.com/SwainLeung/project-initial.git my-new-project
cd my-new-project
python init.py
```

把脚本最后打印的 startup prompt 粘贴到 Agent 的第一个上下文窗口，或直接告诉 Agent：`Read AGENTS.md and follow its startup path.`

## init.py 做什么

一次运行只做三件事，全部是确定性的 clone / 校验 / 生成：

1. **拉取**：按 `config/triad.json` 中锁定的完整 commit SHA，把三件套浅克隆（`--depth 1`）到 `.ai-triad/`。该目录已被 `.gitignore` 忽略，不会进入你的仓库历史。
2. **校验**：每个挂载的入口契约 `AGENTS.md` 必须存在，否则 fail-closed：报错退出，不刷新路由块。
3. **生成与计量**：刷新根目录 `AGENTS.md` 中 `project-initial:routing` 标记之间的路由表；按“字符数 ÷ 4”粗估首次启动链的 token 成本，超过预算（默认 2,500）只警告、不阻断。

当前锁定版本的实测启动链：**9,839 字符 ≈ 2,460 tokens**（预算 2,500，余量 40）。构成与依据见 [docs/STARTUP-ROUTING.md](docs/STARTUP-ROUTING.md)。

### 参数

| 命令 | 行为 |
| --- | --- |
| `python init.py` | 默认：缺少的挂载按锁克隆；已有且命中锁定 commit 的直接复用；刷新路由块并报告预算。幂等，可重复运行。 |
| `python init.py --refresh` | 丢弃 `.ai-triad/` 下现有挂载，按 `config/triad.json` 重新克隆（升级锁或从损坏状态恢复时用）。 |
| `python init.py --check` | 只校验不写入：挂载缺失、commit 不符、入口缺失、路由块过期均以非 0 退出；不联网。 |
| `python init.py --check-updates` | 只读联网：用 `git ls-remote` 解析每个 `ref` 的上游 tip，与锁定 commit 对比并报告 `up to date` / `update available`；不写任何文件，有可用更新也以 0 退出。 |
| `python init.py --help` | 查看帮助。 |

## 启动后 Agent 读什么

默认启动链只有五份文件：

- `AGENTS.md`：路由型操作契约，只回答“当前任务该加载哪个入口”；
- `config/triad.json`：来源、锁定 commit、挂载路径与预算，仅在需要这些事实时读取；
- 三件套各自的 `AGENTS.md`：与任务匹配的那一个才加载。

其余内容（`docs/`、`reports/`、`decisions/`、`examples/`、`oracle/`、`artifacts/`、`.agent-manager/`、`src/`、`tests/` 等）默认不可见，任务明确需要时再由 Agent 显式读取。为什么只有这么多字，见 [docs/STARTUP-ROUTING.md](docs/STARTUP-ROUTING.md)。

## 仓库结构

```text
project-initial/
├── README.md                  # 人类入口
├── CHANGELOG.md               # 版本变更记录
├── CHECKLIST.md               # 当前交付状态与设计边界
├── AGENTS.md                  # 路由型操作契约（含 init.py 生成的路由块）
├── init.py                    # 一次性脚手架脚本
├── config/
│   └── triad.json             # 三件套来源、commit 锁、挂载路径、预算
├── docs/
│   ├── STARTUP-ROUTING.md     # 启动链与 token 预算的说明
│   └── HANDOFF.template.md    # 覆盖式 HANDOFF.md 的格式模板
├── tests/
│   └── test_init.py           # 离线测试（本地 git 仓库夹具）
├── .env.example               # GITHUB_TOKEN（仅私有 fork 需要）
├── .gitignore                 # 忽略 .ai-triad/、.env、HANDOFF.md 等
├── .gitattributes             # 统一换行符
└── LICENSE                    # MIT
```

## 配置

`config/triad.json` 是唯一事实源。每个 triad 条目支持：

| 字段 | 说明 |
| --- | --- |
| `repo` | Git 仓库地址。默认指向 `SwainLeung/*` 公开仓库，可改为自己的 fork。 |
| `ref` | 分支或 tag 名；`commit` 为空时按它拉取最新提交。 |
| `commit` | 40 位完整 commit SHA。`init.py` 实际按此 SHA fetch，保证治理面的变化不会悄悄改变本地路由。 |
| `mount` | 本地挂载路径，必须位于 `.ai-triad/` 下且互不嵌套。 |
| `route` | 生成到 `AGENTS.md` 路由表中的“任务类型”描述。 |
| `entry` | 可选，入口契约相对挂载的路径，默认 `AGENTS.md`。 |

顶层 `budget_tokens`（默认 2500）与 `chars_per_token`（默认 4）控制预算报告。

**升级锁**：先运行 `python init.py --check-updates` 查看哪些源有更新；审查上游 diff 后，取新的完整 SHA（例如 `git ls-remote <repo> refs/heads/main`）写入对应 `commit`，运行 `python init.py --refresh`，再运行 `python init.py --check` 与测试，最后把 `config/triad.json` 与刷新后的 `AGENTS.md` 一起提交。

## 随项目展开：升级节奏与 Handoff

`init.py` 只在项目启动、显式升级锁或挂载损坏时拉取资源；任务执行期间不自动重新克隆三件套，避免规则版本在任务中途漂移。默认启动链只读根 `AGENTS.md`，再由任务指令选择对应的入口契约，其余文档只在任务明确需要时读取。

建议的节奏：

| 时机 | 动作 |
| --- | --- |
| 项目启动 | `python init.py` |
| 每次接收任务 | 读根 `AGENTS.md`，只加载匹配的入口契约及其指向文件 |
| 里程碑 / 阶段门禁 / 任务发现规范缺口 | `python init.py --check-updates` → 审查并升级锁 → `--refresh` → 重跑门禁与测试 |
| 任务结束 | 覆盖根目录 `HANDOFF.md`：记录本次 `triad_lock`、`loaded` 契约、`next` 下一步与不超过 3 行正文 |

`HANDOFF.md` 是本地指针，已被 `.gitignore` 忽略；格式见 [docs/HANDOFF.template.md](docs/HANDOFF.template.md)。关于“资源拉取”与“规范加载”为何分开，见 [docs/STARTUP-ROUTING.md](docs/STARTUP-ROUTING.md)。

## 私有 fork 与 GITHUB_TOKEN

默认上游都是公开仓库，不需要任何凭据。如果 `triad.json` 指向私有 fork：

```bash
cp .env.example .env
# 编辑 .env，填入 GITHUB_TOKEN=...
python init.py --refresh
```

也可以直接设置同名环境变量（环境变量优先于 `.env`）。token 只用于回答 git 的 credential 提示：它经环境变量传给一次性的 credential helper，不写入命令行参数、日志或 `.git/config`。脚本始终禁用交互式提示，凭据缺失或无效时会快速失败。公共路径在无 token 时会清空 credential helper，完全不参与凭据流程。

## 与三件套的边界

- **Governance**：`project-initial` 不替代 `AI-Agent-Governance` 的 `prepare_project_context.py` 启动闸门，只负责把仓库放到 `.ai-triad/` 并在路由表中声明入口；scope 检查仍由治理脚本执行。
- **Manager**：`ai-agent-manager` 的 `adapter prepare` 是任务级路由入口。任务涉及“技能选择 / 脚本 vs Skill / 执行图”时才加载它的 `AGENTS.md`，不预加载 registry 或 traces。
- **Coding**：VibeDelivery 的门禁、oracle 与测试较重，只在交付阶段按需加载；`.ai-triad/` 下的源码始终只读，`init.py` 不会修改它们（`--refresh` 只是整体重新克隆）。

## 开发与测试

```bash
python -m unittest discover -s tests -v
python init.py --check
```

测试完全离线：用本地临时 git 仓库与 localhost HTTP 夹具模拟三件套，覆盖克隆、幂等复用、锁漂移、fail-closed、路由块刷新、token 预算警告与 `--check-updates` 只读更新检查。

## License

MIT，见 [LICENSE](LICENSE)。
