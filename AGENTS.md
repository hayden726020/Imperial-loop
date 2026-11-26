# Agent 开发约束

本文件适用于在本仓库工作的所有人类成员与 AI Agent。它不替代 Master PRD；发生冲突时按下列权威顺序处理：

1. 合法治理者授权与已确认决议
2. 已批准的 Master PRD 当前版本
3. 经授权的项目策略与正式 TaskRevision
4. 子 PRD / 技术设计
5. Agent 的即时计划、聊天输出或模型自述

## 1. 阶段边界

- 阶段 0、1 已完成；阶段 1 最终冻结 run `45111553435` / PR #4，首绿 run `45044820832` 保留在既有历史台账。以下 SHA 与分支均为**截至当时**的历史引用，不代表当前主线：阶段 1 基线 `8111fec`、阶段 2 合并基线 `ebbdb8c`、通用控制面 CI 基线 `0a99596`（PR #18，`.github/workflows/ci-control-plane.yml` 已随之合入），以及阶段 3–7 隔离分支提交 `a6782b5`/`3fd48ed`/`1560f2a`、`3ac7f17`/`013dc60`、`e523c34`/`c808b46`、`b03bc70`、`0a1b199`。阶段 2 控制面 S1–S5 已按所有者 2026-11-24 **方案 A（一次性冷启动合并特批）**，经授权由千巡通过标准 Merge（保留 S1 `b9246d0` → S2 `bcd8030` → S3 `e2aaa07` → S4 `1d63cdf` → S5 `e156917` 的 `--no-ff` 历史与 `001`–`006` 六份迁移）经 PR #10 `ebbdb8c` 合入 `main`；合后主线回执 108/108（`[文档依据·未实测]`）。S2 冷启动合并与 `004/005/006` 合流顺序已按方案 A 落地，不再列为 `[待裁决]`；但**阶段 2 真实端到端与产品刑部独立验收尚未完成，阶段 2 尚未宣布产品级关闭**。阶段 3 三切片、阶段 4 两切片、阶段 5 两切片、阶段 6 首切片与阶段 7 首切片的指定工程代码已分别经 [PR #21](https://github.com/hayden726020/Imperial-loop/pull/21)、[#22](https://github.com/hayden726020/Imperial-loop/pull/22)、[#23](https://github.com/hayden726020/Imperial-loop/pull/23)、[#24](https://github.com/hayden726020/Imperial-loop/pull/24)、[#25](https://github.com/hayden726020/Imperial-loop/pull/25) 整批合入 `main`，Batch-2～Batch-6 集成证据随 [PR #26](https://github.com/hayden726020/Imperial-loop/pull/26) 同步，详见 [历史集成台账](docs/reports/hungerg-historical-integration-ledger.md)。三项集中复审缺陷修复已分别经 [PR #27](https://github.com/hayden726020/Imperial-loop/pull/27)（RW-01）、[#28](https://github.com/hayden726020/Imperial-loop/pull/28)（RW-03）、[#29](https://github.com/hayden726020/Imperial-loop/pull/29)（未注册动作键默认拒绝）合入并完成工程验证，见 [历史缺陷修复最终收口报告](docs/reports/historical-defects-final-closure.md)。当前主线与工程状态以 GitHub `main` 提交记录、[README](README.md) 与上述收口文档为准，本文件不固定会迅速过期的主线 SHA。
- 下一可续接步骤为阶段 8 首切片 ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012），保持 `[待准入]`。
- 阶段 2–9 的授权、关口、M1/M2/M3 边界以 [补充协议](docs/standards/autonomous-stage2-9-supplement.md) 与 [总路线图](docs/plans/stage2-9-roadmap.md) 为准；阶段 5/8 主观体验与阶段 9 最终裁决仍由所有者保留。
- 阶段 2 工程代码 PR **原要求**在产品刑部独立验收具备并通过前保持不合并（方案 A 冷启动特批为所有者 2026-11-24 明确授权的一次性例外）；该条为历史关口描述，实际合并以所有者后续正式授权与 GitHub 记录为准。阶段 1 W12 标签工作流只适用于指定阶段 1 head 分支，不是通用 CI；Grok 与绿色 CI 都不能替代刑部。
- 阶段 2 全 MVP 与阶段 3–9 尚未完成正式阶段验收；S1–S5 与阶段 3–7 指定工程切片已合入 `main`，不等于产品验收通过或相应阶段关闭，S5 本地 E2E 亦不等同真实端到端。PR #27/#28/#29 三项代码修复已完成工程收口（`review_passed / merged / verified`），仍不等于产品刑部验收或阶段关闭。各阶段真实验收状态以 [总路线图](docs/plans/stage2-9-roadmap.md) 与 [覆盖矩阵](docs/standards/master-prd-coverage-matrix.md) 为准。
- 阶段 2 全 MVP 与阶段 3–9 不得跳过 `[待准入]`；ST8-S1 未准入前不得编码或表述为已实现。
- 需要新增产品能力时，先对照 Master PRD 的 CORE 编号与阶段路线，提交正式变更或任务修订，不得由 Agent 自行扩围。
- 所有技术结论区分实测、文档依据、需开发、暂不可行、待验证；不得把“文档已写”表述为“能力已实现”。

## 2. 只读与保留

- `Plan/` 下的 DOCX 是批准基线，禁止修改、覆盖、另存同名文件。
- 不删除、不回退、不覆盖其他 Bot 或成员已有的文件与提交。
- 开始工作前检查工作区状态；发现未提交改动时先辨明来源，必要时绕行，不得清理他人改动。
- 不修改远端 `main`，不强制推送，不改写已推送历史，不改仓库或系统权限。
- 不使用 `git reset --hard`、`git clean -fdx`、`git push --force` 等破坏性命令，除非有明确人工授权且仅作用于自己的临时分支。

## 3. 分支与提交

- 阶段 1 开发分支 `feat/stage1-control-plane` 与阶段 2 治理文档分支 `docs/stage2-autonomous-governance` 均为**历史分支**，当时分别从 `origin/main` 与已核实 `main` 创建；不得 rebase 或 cherry-pick 本地孤立历史。
- 本地 `chore/stage0-bootstrap` 是孤立根历史，含敏感环境文本，**绝不可推送**；不得把其历史带入后续分支。
- 当前后续分支：`feat/<task-id>-<slug>`、`fix/<bug-id>-<slug>`、`docs/<slug>`、`chore/<slug>`，均从最新 `origin/main` 新建；不要复用上述历史分支作为当前开发分支。
- 提交信息使用 Conventional Commits：`type(scope): summary`，正文写明关联 CORE/Task、变更范围、验证命令与结果。
- 一个提交只表达一个逻辑变更；不把格式化、重构和功能混在一起。
- 未获得明确要求时不要提交；提交后不要自行合并或发布。

## 4. 验证要求

任何代码、脚本或文档结构改动完成后，必须实际运行：

```powershell
python scripts/stage1_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

阶段 1 服务层检查使用临时 SQLite；目标 API 测试为 `python -m pytest tests/stage1 -v`。若 TestClient/ASGI 被执行环境拒绝，必须如实记录“HTTP 未实测”，不得用服务层结果冒充。

验证纪律：

- 默认检查必须零写入；不得覆写已追踪证据或生成未跟踪快照。
- 需要证据时显式执行 `python scripts/verify_stage0.py --output-dir <临时目录>`。
- 测试必须使用 `tempfile` 隔离，不得写仓库。
- 必检命令后 `git status --porcelain` 应为空；若有变化，先辨明来源再继续。

并在交付说明中写明：

- 改了哪些文件
- 实际执行的完整命令
- 命令退出码与关键输出
- 未验证项及原因

禁止只凭“代码看起来正确”或“CI 应该会过”报告完成。失败时先读错误信息，再修复并重跑受影响检查。

## 5. 证据等级

所有技术结论必须使用以下标签之一，并附证据：

| 标签 | 含义 |
|---|---|
| `[实测]` | 在当前机器或当前会话实际执行并观察到结果 |
| `[文档依据·未实测]` | 来自官方文档、仓库说明或基线文档，但未在本机验证 |
| `[需开发]` | 当前不具备，需要在后续阶段实现 |
| `[暂不可行]` | 在现有约束或许可下不能按目标方式使用 |
| `[待验证]` | 信息不足或验证被阻塞，不能下结论 |

禁止把模型生成内容、聊天自述、演示动画或未执行的命令当作事实。

## 6. 安全与资源

- 不记录、打印或提交任何密钥、Token、Cookie、密码、私钥或账号凭据。
- 不在文档、脚本、测试或证据中写入本机用户名、用户目录、主机名、SSH 别名或内网地址；需要示例时使用 `<redacted-*>`。
- 当前孤立历史含敏感环境信息，绝不可推送；不得擅自改写或删除历史，接入时从 `origin/main` 新建分支。
- 不为绕过许可而共享个人订阅、复制登录态或代登；订阅/API 使用须符合服务商条款。
- 不开放公网监听端口；不擅自安装付费服务；不发起付费模型调用。
- Worker 与任务不得读取私人目录、关闭审计、提升系统管理员权限或突破成员设定的资源硬上限。
- 发现疑似凭据泄露时停止操作，保留现场并在报告中标注，不自行扩散。

## 7. 多 Bot 协作

- 本仓库可能同时有其他 Bot 工作；每次写入前尽量确认最新状态。
- 不使用“最后写入者覆盖”的方式解决冲突；保留双方改动并在 PR 中说明。
- 需要另一位 Bot 行动时才发送消息；不发送感谢、确认或状态回声。
- 交付给独立审查者时提供只读证据：文件路径、命令、日志、提交 SHA，不要求对方复现代理环境。

## 8. 子 PRD 触发条件

出现下列任一情况时，编码前必须生成结构化子 PRD（可使用 [模板](docs/templates/sub-prd-template.md)）：

- 新功能、跨模块改动或共享接口/数据模型变更
- 影响权限、项目隔离、账本状态语义或发布策略
- 需要多个 Worker、多个 Agent 或独立验收
- 需求存在未决产品取舍，或与 Master PRD 硬约束可能冲突

简单文档修改可使用精简记录，但不得省略目标、继承约束和验收条件。

## 9. 完成定义

一项工作只有在下列条件同时满足时才可报告完成：

- 改动已落盘且不破坏既有资产
- 必需检查已实际执行并通过，默认检查后工作区干净
- 证据已写入交付说明或显式输出目录（不污染追踪文件）
- 未验证项、阻塞和风险已明确列出
- 未越权提交、推送、合并或改动权限
- 未推送含敏感信息的孤立历史
