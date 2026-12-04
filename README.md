# Imperial-loop

> 面向固定五人研发团队的 AI 原生多人协作研发平台（工程原型）。以“中央决策 + 部门自治”的朝廷组织模型协调任务、Agent、Worker、测试与交付。

**当前研发以 Master PRD V2.2、Engineering Roadmap V2.2 和 V3.1 授权为准。** Phase 状态、验收证据和阻断事项见项目状态。旧 Stage 工程成果作为历史和复用依据保留。

[研发入口](AGENTS.md) · [有效基线索引](docs/governance/BASELINE_MANIFEST.json) · [项目状态](docs/progress/PROJECT_STATE.md) · [历史集成与复审台账](docs/reports/hungerg-historical-integration-ledger.md) · [CI Control Plane](.github/workflows/ci-control-plane.yml)

## 项目定位

Imperial-loop 第一阶段**只面向固定五人的研发团队**，不提前扩展为通用 SaaS、多租户平台。设计目标是让成员以自然语言提出任务，由中央控制面组织 Agent 和 Worker 协作，保留可追溯的开发、审查、合并与交付证据。

规划中的完整流程：

`用户下达需求 → 内阁立案 → 户部准入 → 兵部调度 → 工部执行 → 刑部/都察院验收 → 受控合并 → 账本归档与内阁回奏`

以上是 **Master PRD 目标流程**，不是当前产品已经完成真实模型执行和端到端验收的声明。内阁作为统一的人类交互入口、六部职责、项目授权和高风险人工审批均受已批准需求及治理协议约束。

## 旧 Stage 工程历史

以下为 **2026-11-26 的 GitHub 主线快照**。持续状态以 [`main` 提交记录](https://github.com/hayden726020/Imperial-loop/commits/main/) 与相应 PR 为准，不在 README 中固定一个会迅速过期的主线 SHA。

| 阶段 | 已进入主线的工程成果 | 正式阶段状态 |
| --- | --- | --- |
| **0 · 预研与工程基线** | 初始基线、可行性与风险报告（[PR #1](https://github.com/hayden726020/Imperial-loop/pull/1)） | **已完成** |
| **1 · 中央基础** | 身份/RBAC、任务账本、基础 Worker 与三视图 GUI（[PR #2](https://github.com/hayden726020/Imperial-loop/pull/2)、[PR #4](https://github.com/hayden726020/Imperial-loop/pull/4)） | **工程阶段已关闭** |
| **2 · 最小研发闭环** | S1–S5 控制面和本地 MVP-A/B/C 测试切片（[PR #10](https://github.com/hayden726020/Imperial-loop/pull/10)） | **未关闭**：真实端到端与产品刑部验收不足 |
| **3 · Worker 调度** | ST3-S1～S3：fencing、Daemon、资源池/队列（[PR #21](https://github.com/hayden726020/Imperial-loop/pull/21)） | 工程切片已合并，**未正式关闭** |
| **4 · 工程质量与受控合并** | ST4-S1～S2：多模块门禁、Git/Worktree 本地适配与回归（[PR #22](https://github.com/hayden726020/Imperial-loop/pull/22)） | 工程切片已合并，**未正式关闭** |
| **5 · Bug 与发布治理** | ST5-S1～S2：Bug 闭环、构建/发布/回滚账本（[PR #23](https://github.com/hayden726020/Imperial-loop/pull/23)） | 工程切片已合并，**未正式关闭** |
| **6 · 组织与资源治理** | ST6-S1：组织编制、账号池和额度策略账本（[PR #24](https://github.com/hayden726020/Imperial-loop/pull/24)） | 工程切片已合并，**未正式关闭** |
| **7 · 知识与 Skill** | ST7-S1：知识/Skill 版本化与审核状态账本（[PR #25](https://github.com/hayden726020/Imperial-loop/pull/25)） | 工程切片已合并，**未正式关闭** |
| **8 · GUI 与治理完整化** | ST8-S1 隔离工作树及在制成果保留 | **旧路线已停止**；完整 GUI 尚未交付 |
| **9 · 五人团队完整版** | 全量集成与最终验收 | **未开始正式验收** |

阶段 3–7 的历史代码在 Batch-2～Batch-6 中整批集成，最终台账同步见 [PR #26](https://github.com/hayden726020/Imperial-loop/pull/26)。随后，集中工程复审发现的三项缺陷修复也已进入 `main`：

- [PR #27](https://github.com/hayden726020/Imperial-loop/pull/27)：旧 `begin_merge` / `merge` 状态转换必须校验正式合并记录（RW-01）。
- [PR #28](https://github.com/hayden726020/Imperial-loop/pull/28)：Worker 主动释放租约后恢复任务并重新入队（RW-03）。
- [PR #29](https://github.com/hayden726020/Imperial-loop/pull/29)：未注册的授权动作键默认拒绝（fail-closed）。

上述 PR 已合并，**不表示所有历史设计风险、跨机器测试或产品级验收已经完成**。旧文档中的“尚未合并”可能是历史检查点描述，应以对应的真实 PR 和当前主线为准。

## 当前可检验的工程能力

这些能力主要以 **FastAPI 控制面、SQLite 账本、接口与自动化测试** 形式存在，并非全部都具备最终产品级对接：

- **身份、项目与任务**：RBAC、项目隔离、任务修订、生命周期、事件、审计与幂等约束。
- **MVP 治理链条**：意图分类、准入/调度门禁、刑部验收证据、Git 交付及合并记录、内阁回奏账本。
- **Worker 运行控制**：租约、fencing token、Daemon 接力、领取队列、释放/回收与恢复。
- **多模块交付治理**：本地 Git/Worktree 适配、CI/审查证据、M1–M3 分级门禁。
- **Bug、构建与发布**：缺陷去重、复测、发布版本、撤销和回滚的控制面状态与审计。
- **组织、额度、知识**：部门与账号池治理账本、只读额度评估、知识条目与 Skill 审核/版本/引用机制。
- **现有 Web GUI**：个人工作台、任务中台、Worker 管理，深浅色主题；数据取自真实 API，而非静态 Mock。

**当前尚未完成/不能据此宣称可用**：真实外部模型与 CLI 全链调用、跨物理机故障恢复和并发验收、生产级 GitHub/CI 信任验证、真实构建签名与部署、完整内阁群聊和阶段 8 GUI、产品刑部的真实端到端验收。

部分设计策略仍待明确裁决，例如历史交付的门禁兼容、并发额度预留、Skill 历史版本引用，以及开发者上报 CI 证据的可信边界。详见 [集成台账](docs/reports/hungerg-historical-integration-ledger.md) 与 [历史治理补充协议](docs/standards/autonomous-stage2-9-supplement.md)。

## 技术栈与目录

- **后端**：Python（CI 使用 3.14）、FastAPI、Uvicorn、SQLAlchemy、Pydantic。
- **持久化**：SQLite，版本化 SQL 迁移 `001`–`015`；其中 `014_phase1_d3d4_core_contracts.sql` 与 `015_phase1_rbac_mandates.sql` 已在隔离迁移分支存在、处于 Phase 1 切片审查范围，Phase 1 尚未完成，`016` 起尚未实现；不把单机 SQLite 测试视为跨机一致性证明。
- **前端**：原生 HTML/CSS/JavaScript，FastAPI 同源提供资源；当前无需 Node 前端构建。
- **质量关口**：pytest、unittest、Ruff、GitHub Actions；Windows GUI Job 使用 Playwright/Microsoft Edge。

```text
control_plane/               FastAPI、领域服务、Worker、Web GUI
  web/                       index.html / styles.css / app.js
migrations/                  SQL 迁移（001–015）
tests/                       分阶段单元、HTTP、集成和 GUI 回归
scripts/                     阶段 0/1 必检脚本
docs/                        子 PRD、路线图、标准、验证与集成台账
Plan/                        已批准的只读 DOCX 需求基线
.github/workflows/           CI Control Plane
requirements-control-plane.txt
AGENTS.md                    所有人类成员与 Agent 的工程约束
```

## 本地启动

建议使用 **Python 3.14**，与当前 CI 环境保持一致。在仓库根目录安装依赖：

```bash
python -m pip install -r requirements-control-plane.txt
python -m control_plane
```

默认访问：**http://127.0.0.1:8765/**。

首次使用可在 GUI 中初始化最高治理者并妥善保存**仅显示一次**的 Actor Token；已有身份可通过 Token 登录。不要把 Token、数据库或私有凭据提交到仓库。

常用环境变量（均为可选）：

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `IMPERIAL_HOST` | `127.0.0.1` | 监听地址；默认仅本机 |
| `IMPERIAL_PORT` | `8765` | HTTP 端口 |
| `IMPERIAL_DB_URL` | `sqlite:///data/control-plane.db` | 数据库存储地址 |
| `IMPERIAL_BOOTSTRAP_TOKEN` | 未设置 | 仅在初始化条件满足时用于最高治理者引导；属于敏感值 |

**安全提醒**：当前是研发环境控制面，不具备可直接公网部署的完整身份、TLS、限流与生产安全方案；不要将服务暴露在不可信网络中。

## 测试与 CI

从仓库根目录运行基础检查：

```bash
python -B scripts/verify_stage0.py
python -B scripts/stage1_checks.py
python -B -m unittest discover -s tests -q
python -B -m pytest -p no:cacheprovider tests/stage1 -q
```

更完整的阶段测试、Ruff 参数和 GUI 回归口径以 [`CI Control Plane` 工作流](.github/workflows/ci-control-plane.yml) 为准：

| CI Job | 环境 | 检查内容 |
| --- | --- | --- |
| `static-gate` | Ubuntu / Python 3.14 | Ruff、阶段 0/1 检查、unittest、差异检查 |
| `control-plane-tests` | Ubuntu / Python 3.14 | 自动发现阶段控制面测试目录并运行 pytest |
| `gui-regression` | Windows / Python 3.14 | Playwright + Edge 的真实 DOM GUI 回归 |

本地运行完整测试可能需要额外安装 Playwright 或解决 httpx 对 IPv6 回环地址的特定环境解析问题；这些阻断**不得记作测试通过**。CI 的触发条件带路径过滤：仅修改 README 等文档时，可能不会自动触发上述工作流。

## 基线、协作与验收边界

- **正式产品基线**：`Plan/Imperial_Harness_Master_PRD_V2.2(1).docx` 与 `Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx`（[manifest](docs/governance/BASELINE_MANIFEST.json) 登记为 ACTIVE，version 2.2）；旧 `Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx` 与 `Plan/朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx` 为 ARCHIVED 只读归档原件。`Plan/` 下的已批准 DOCX **只读，不得覆盖**。
- **阶段 0 基线文档**：[仓库与工程基线报告](docs/reports/stage0-repository-baseline.md) · [DS Bot / DSH 技术可行性验证报告](docs/reports/stage0-dsbot-dsh-feasibility.md) · [本地开发环境与执行器验证报告](docs/reports/stage0-local-environment.md) · [阶段 0 未解决问题与风险清单](docs/reports/stage0-open-issues-risks.md) · [审查修正记录](docs/reports/stage0-review-followup.md) · [阶段 0 远端接入记录](docs/reports/stage0-remote-integration.md)。
- **决策优先级**：所有者正式授权和裁决 ＞ Master PRD V2.2 与 Engineering Roadmap V2.2 ＞ 已冻结架构与契约：[ADR-08_FINAL](docs/adr/ADR-08_FINAL.md) 仅精确覆盖与 V2.2 冲突的明确增量条款、其余条款仍以 V2.2 为准；[ADR-09_FINAL](docs/adr/ADR-09_FINAL.md) 将外部分支保护正式配置及真实正负向验收后移 Phase 6，未通过不得进入 Phase 7，不改 Phase 0 其余强制门禁 ＞ 正式 TaskRevision ＞ 子 PRD/技术设计 ＞ Agent 即时计划。
- **研发纪律**：使用隔离分支与 PR，验证对应 Commit，遵守独立复核、M1/M2/M3 权限和真实证据要求；不要绕过仓库保护或制造虚假绿色 CI。
- **阶段验收**：工程代码合入、自动化测试、独立工程复审、产品刑部验收和所有者最终裁决应分别记录。阶段 5/8 的主观体验与阶段 9 最终裁决保留给所有者。

推荐继续阅读：[历史缺陷修复最终收口报告](docs/reports/historical-defects-final-closure.md) · [阶段 1 出口证据](docs/reports/stage1-exit-evidence.md) · [阶段 2 MVP 测试方案](docs/plans/stage2-mvp-test-acceptance-plan.md) · [工程协作规范](docs/standards/git-collaboration.md) · [Agent 开发约束](AGENTS.md)。

---

*本 README 为项目首页与研发进度入口，不替代 Master PRD、正式阶段关口记录或独立验收报告。*
