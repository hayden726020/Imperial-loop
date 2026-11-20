# Imperial-loop

阶段 0（预研验证）工程基线 · 朝廷式 DS Bot。当前阶段只做技术事实核查、工程骨架和阶段 2 验收准备，**不开发正式 MVP**。

## 基线

- 产品需求基线：`Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx`（Master PRD V1.0，2026-11-20 批准）
- 详细设计背景：`Plan/朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx`（V3.2）
- 基线权威顺序：合法治理与已确认决议 > 已批准 Master PRD > 正式任务修订 > 子 PRD/技术设计 > Agent 即时计划
- `Plan/` 中的 DOCX 是只读基线，不得就地覆盖；新增内容只能另建文件

## 远端基线

- `origin/main`：`b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`
- 远端原有 `README.md` 仅有 `# Imperial-loop`；本文件保留该标题并补充阶段 0 内容
- 本分支从 `origin/main` 创建，不包含本地孤立历史
- 远端接入记录见 [阶段 0 远端接入记录](docs/reports/stage0-remote-integration.md)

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
├─ docs/
│  ├─ reports/                   # 阶段 0 事实报告、集成记录与风险清单
│  ├─ plans/                     # 阶段 2 测试与验收方案
│  ├─ standards/                 # Git 协作规范
│  └─ templates/                 # 子 PRD 模板
├─ scripts/
│  └─ verify_stage0.py           # 阶段 0 工件与环境自检（默认零写入）
├─ tests/
│  └─ test_stage0_artifacts.py   # 标准库 unittest 自测（tempfile 隔离）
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
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

`verify_stage0.py` 默认**不写任何文件**，只检查必需工件、章节、证据标签、DOCX SHA-256、相对链接和敏感性模式；任一检查失败时退出码为非零。需要留证据时显式指定输出目录：

```powershell
python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence
```

测试使用 `tempfile` 隔离，不在仓库生成动态证据。两条必检命令后 `git status --porcelain` 应为空。

## 阶段边界

- 本阶段不实现中央账本、Worker 调度、GUI、模型调度、刑部验收或发布链；这些属于阶段 1 及以后。
- 本阶段不声称任何待验证能力已经可用；报告中的结论必须带证据等级。
- `origin/main` 已获取；本分支从该提交创建；未修改 `main`，未强制推送。
- 远端 `main` 当前仅含 `README.md`；本分支新增阶段 0 文件与批准 Plan 基线，以保证五份交付和验证完整。
- 当前本地 `chore/stage0-bootstrap` 含历史敏感信息，未被带入本分支，**绝不可推送**。
- 推送/PR 状态见 [阶段 0 远端接入记录](docs/reports/stage0-remote-integration.md)。
- 不修改系统设置、仓库权限、账号授权；不开放公网端口；不产生付费调用。