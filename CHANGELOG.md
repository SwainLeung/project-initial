# Changelog

本文件记录 `project-initial` 对使用者可见的变更。日期使用 `YYYY-MM-DD`，条目按时间倒序排列；当前版本尚未创建 git tag。

## [0.1.0] - 2026-12-22

首个可用版本，汇总提交 `8281aec`（核心引导与路由）与 `add84b5`（只读更新检查与结构化 Handoff）。

### Added

- 薄路由仓库结构：[AGENTS.md](AGENTS.md) 路由型操作契约、[config/triad.json](config/triad.json) 三件套来源与完整 commit 锁、`.env.example`、`.gitignore`、`.gitattributes`、MIT `LICENSE`。
- [init.py](init.py) 一次性引导脚本：
  - 按完整 commit SHA 浅克隆三件套到 `.ai-triad/`，该目录被 `.gitignore` 忽略；
  - 已有挂载且命中锁时复用；锁不一致时报错并提示 `--refresh`；
  - 入口契约 `AGENTS.md` 缺失时 fail-closed，不刷新路由块；
  - 刷新根 `AGENTS.md` 中 `project-initial:routing` 标记之间的路由表；
  - 按“字符数 ÷ 4”估算启动链 token，默认预算 2,500，超限只警告不阻断。
- `python init.py --refresh`：丢弃现有挂载并按锁重建，用于升级锁或从损坏状态恢复。
- `python init.py --check`：离线只校验、不写入；挂载缺失、commit 不符、入口缺失或路由块过期均以非 0 退出。
- `python init.py --check-updates`：只读联网，通过 `git ls-remote` 对比每个锁与上游 ref 当前 tip；不写配置、不触碰挂载；有可用更新时仍以 0 退出。
- Git 容错：Git for Windows 的 schannel 在非交互宿主下报 `SEC_E_NO_CREDENTIALS` 时自动改用 OpenSSL 重试；远端不支持 shallow 时退化为完整 fetch。
- 私有 fork 支持：`GITHUB_TOKEN` 经环境变量传给一次性 credential helper，不写入命令行参数、日志或 `.git/config`；公共路径无 token 时不参与凭据流程。
- 覆盖式 Handoff 契约与 [docs/HANDOFF.template.md](docs/HANDOFF.template.md)：记录 `triad_lock`、`loaded`、`next`，正文不超过 3 行。
- 文档：[README.md](README.md) 与 [docs/STARTUP-ROUTING.md](docs/STARTUP-ROUTING.md)，说明分层加载、预算构成、升级节奏、设计边界与维护规则。
- 离线测试 [tests/test_init.py](tests/test_init.py)：12 个用例，覆盖克隆、幂等复用、锁漂移、fail-closed、路由块刷新、预算警告、`--check-updates` 只读检查与配置校验。

### Verified

- 锁定版本：Governance `ac06c69`、Manager `dc6927a`、Coding `534abdd`。
- 启动链：9,839 字符 ≈ 2,460 tokens（预算 2,500，余量 40）。
- `python -m unittest discover -s tests -v`：12 个测试全部通过。
- `python init.py --check`：退出码 0。
- `python init.py --check-updates`：三件套均为 `up to date`。

### Notes

- 三件套源码不进入本仓库；`.ai-triad/` 由 `init.py` 管理且始终被忽略。
- 仓库不按每个任务自动重新拉取或自动升级三件套；升级通过 `--check-updates` 检查、修改 commit 锁、`--refresh` 完成。
- 版本号 `0.1.0` 仅记录在文档中，当前尚未创建 git tag 或 GitHub Release。
