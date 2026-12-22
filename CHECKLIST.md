# CHECKLIST — project-initial

更新日期：2026-12-22

当前里程碑：`0.1.0`（尚未打 git tag，见 [CHANGELOG.md](CHANGELOG.md)）

本清单反映仓库当前可交付状态与设计边界；Agent 的启动路由契约仍以 [AGENTS.md](AGENTS.md) 为准。

## 已完成（0.1.0）

### 路由与契约

- [x] 根 `AGENTS.md` 只保留路由指针、启动顺序、禁止预加载清单与 Handoff 契约
- [x] 路由表由 `init.py` 从 `config/triad.json` 生成，位于受控标记之间
- [x] 三件套入口分别指向 Governance、Manager、Coding 的 `AGENTS.md`
- [x] 覆盖式 `HANDOFF.md` 契约与 [docs/HANDOFF.template.md](docs/HANDOFF.template.md)

### 引导脚本 init.py

- [x] 按完整 commit SHA 拉取三件套到 `.ai-triad/`（默认浅取，远端不支持时退化完整 fetch）
- [x] 已有挂载命中锁时复用；锁漂移时报错并要求 `--refresh`
- [x] 入口契约缺失时 fail-closed，不刷新路由块
- [x] `--refresh` 按锁重建挂载
- [x] `--check` 离线只校验、不写入
- [x] `--check-updates` 联网只读比较上游 ref 与 commit 锁
- [x] 启动链 token 预算报告（默认预算 2,500，超限警告不阻断）
- [x] 配置校验：挂载必须在 `.ai-triad/` 下且互不嵌套，commit 必须为完整 40 位 SHA 等
- [x] `GITHUB_TOKEN` 仅用于私有 fork / 私有变体，不写入 argv、日志或 `.git/config`

### 文档与仓库

- [x] [README.md](README.md)：定位、三条命令、参数、配置、升级节奏、边界与测试
- [x] [docs/STARTUP-ROUTING.md](docs/STARTUP-ROUTING.md)：三层加载、预算构成、更新检查与维护规则
- [x] [docs/HANDOFF.template.md](docs/HANDOFF.template.md)：Handoff 字段模板
- [x] [CHANGELOG.md](CHANGELOG.md)：0.1.0 变更记录
- [x] [CHECKLIST.md](CHECKLIST.md)：本文件
- [x] `.env.example`、`.gitignore`、`.gitattributes`、MIT `LICENSE`

### 验证记录

- [x] `python -m unittest discover -s tests -v`：12 个离线测试通过
- [x] `python init.py --check`：通过；启动链 9,839 字符 ≈ 2,460 tokens，预算 2,500，余量 40
- [x] `python init.py --check-updates`：三件套均为 `up to date`（`ac06c69` / `dc6927a` / `534abdd`）
- [x] GitHub 仓库描述已更新为项目当前定位

## 设计边界（有意不做）

- [x] 不按每个任务自动重新拉取或自动升级三件套；升级走显式锁变更流程
- [x] 不把三件套源码复制进本仓库；`.ai-triad/` 始终被 `.gitignore` 忽略
- [x] 不把三件套的完整文档放入默认启动链；启动预算保持 ≤ 2,500 tokens 的护栏
- [x] 不替代三件套各自的治理闸门、任务路由或交付门禁，只提供入口指针

## 后续候选（未承诺）

- [ ] 为 `0.1.0` 创建 git tag 与 GitHub Release
- [ ] 若上游三件套未来引入 submodule 或 Git LFS，再按需补充获取策略（当前锁定版本未使用）
- [ ] 视需要增加周期性 `--check-updates` 提醒或升级 PR 自动化；当前保持手动显式升级
