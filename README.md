# Imperial-loop

阶段 0（预研验证）已完成；当前进入阶段 1（中央基础），目标为身份/项目、中央账本、Worker 注册、基础 GUI 与任务状态。阶段 2 的完整研发闭环尚未实现。

## 基线

- 产品需求基线：`Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx`（Master PRD V1.0，2026-11-20 批准）
- 详细设计背景：`Plan/朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx`（V3.2）
- 基线权威顺序：合法治理与已确认决议 > 已批准 Master PRD > 正式任务修订 > 子 PRD/技术设计 > Agent 即时计划
- `Plan/` 中的 DOCX 是只读基线，不得就地覆盖；新增内容只能另建文件

## 远端基线

- `origin/main`：`7c068887ea726de072d1c8f59e6330a2d625be09`（阶段 0 PR #1 已合并）
- 远端原有 `README.md` 仅有 `# Imperial-loop`；本文件保留该标题并补充阶段 0/1 内容
- 当前阶段 1 分支从 `origin/main` 创建，不包含本地孤立历史
- 阶段 0 接入记录见 [阶段 0 远端接入记录](docs/reports/stage0-remote-integration.md)

## 阶段 1 中央基础（进行中）

第一批已实现持久化账本与服务契约，不包含完整阶段 2 闭环：

- [阶段 1 子 PRD](docs/stage1/01-sub-prd-control-plane.md)
- [中央任务账本 V0.1 子 PRD](docs/stage1/06-sub-prd-ledger-v01.md)
- [控制面架构](docs/stage1/02-architecture.md)
- [API 契约](docs/stage1/03-api-contract.md)
- [任务计划与 P1 映射](docs/stage1/04-stage1-task-plan.md)
- [DSH 扩展接口探测](docs/stage1/05-dsh-interface-probe.md)
- [第一批交付与验证记录](docs/reports/stage1-batch1-report.md)
- [P0 中央任务账本 V0.1 交付与验证记录](docs/reports/stage1-p0-report.md)

本批 CORE：CORE-001（中央账本）、CORE-003（最小 V0.1 鉴权与项目隔离；生产限制见子 PRD）、CORE-004（身份）、CORE-005（Worker 注册基础）、CORE-012（GUI 契约）、CORE-015（审计）。

## 阶段 0 范围

本阶段交付五份报告/方案，并建立可供阶段 1、2 继承的最小工程结构：

1. [项目仓库与工程基线报告](docs/reports/stage0-repository-baseline.md)
2. [DS Bot / DSH 技术可行性验证报告](docs/reports/stage0-dsbot-dsh-feasibility.md)
3. [本地开发环境与执行器验证报告](docs/reports/stage0-local-environment.md)
4. [阶段 2 MVP 测试与验收方案](docs/plans/stage2-mvp-test-acceptance-plan.md)
5. [阶段 0 未解决问题与风险清单](docs/reports/stage0-open-issues-risks.md)

审查退回项的处理与复测记录：[审查修正记录](docs/reports/stage0-review-followup.md)。

工程约束与协作规则：

- [Agent 开发约束](AGENTS.md)
- [Git 协作规范](docs/standards/git-collaboration.md)
- [子 PRD 模板](docs/templates/sub-prd-template.md)
- [PR 模板](.github/pull_request_template.md)

## 目录结构

```text
.
├─ Plan/                         # 只读基线文档（DOCX 原件）
├─ control_plane/                # 阶段 1 FastAPI/账本服务/适配层
├─ migrations/                   # SQL 迁移
├─ docs/
│  ├─ reports/                   # 阶段 0 报告与阶段 1 证据
│  ├─ plans/                     # 阶段 2 测试与验收方案
│  ├─ stage1/                    # 阶段 1 子 PRD/架构/API/任务计划
│  ├─ standards/                 # Git 协作规范
│  └─ templates/                 # 子 PRD 模板
├─ control_plane/web/            # 零构建 GUI（index/styles/app.js）
├─ scripts/
│  ├─ verify_stage0.py           # 阶段 0 工件与环境自检（默认零写入）
│  └─ stage1_checks.py           # 阶段 1 服务层行为检查
├─ tests/
│  ├─ test_stage0_artifacts.py   # 阶段 0 unittest
│  └─ stage1/                    # 阶段 1 pytest 目标测试
├─ evidence/
│  └─ stage0/                    # 证据说明（不追踪动态 JSON）
├─ .github/
│  └─ pull_request_template.md
├─ AGENTS.md
└─ README.md
```

## 快速验证

要求：Python 3.11+（当前机器为 3.14.0）。脚本只读取本机信息，不联网、不安装依赖、不产生费用。

```powershell
python scripts/stage1_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

阶段 1 服务层检查使用临时 SQLite，不写仓库；阶段 0 自检默认零写入。API pytest 目标：

```powershell
python -m pytest tests/stage1 -v
```

HTTP/ASGI、真实 `uvicorn` 重启与 GUI HTTP 端到端链路已在具备端口权限的审查环境实测通过 `[实测]`；浏览器真实 DOM 点击/无头浏览器渲染仍需打开页面或使用无头浏览器验证 `[待验证]`。本会话的服务层检查不能替代 HTTP/浏览器验收。

## 启动与 GUI

```powershell
python -m control_plane
```

默认访问 `http://127.0.0.1:8765/`。静态页面由 FastAPI 同源托管，无 Node 构建依赖。

环境变量：

- `IMPERIAL_HOST`：监听地址，默认 `127.0.0.1`，不要开放公网
- `IMPERIAL_PORT`：端口，默认 `8765`
- `IMPERIAL_DB_URL`：SQLite URL，默认 `sqlite:///data/control-plane.db`
- `IMPERIAL_BOOTSTRAP_TOKEN`：仅当库中无最高治理者时用于自动初始化；不要把真实值写入仓库

GUI 覆盖任务列表/创建/详情/六维状态/版本历史/事件与审计；所有数据来自真实 API。首次使用可初始化最高治理者并复制一次性 Token，之后用 Token 登录；Token 仅存 `sessionStorage`。

`verify_stage0.py` 默认**不写任何文件**，只检查必需工件、章节、证据标签、DOCX SHA-256、相对链接和敏感性模式；任一检查失败时退出码为非零。需要留证据时显式指定输出目录：

```powershell
python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence
```

测试使用 `tempfile` 隔离，不在仓库生成动态证据。两条必检命令后 `git status --porcelain` 应为空。

## 阶段边界

- 阶段 1 已实现最小 V0.1 鉴权/项目隔离、六维账本与基础 GUI；尚未实现完整阶段 2 闭环、真实 Worker 调度、通知或模型路由/发布链。
- 当前只提供本地 loopback API/GUI；Token 无过期/轮换/限流/TLS，不得在非可信网络暴露 `[需开发]`。
- 不声称任何待验证能力已经可用；报告中的结论必须带证据等级。
- `origin/main` 为 `7c06888`；当前分支从该提交创建；未修改 `main`，未强制推送。
- 当前本地 `chore/stage0-bootstrap` 含历史敏感信息，未被带入当前分支，**绝不可推送**。
- 不修改系统设置、仓库权限、账号授权；不开放公网端口；不产生付费调用。