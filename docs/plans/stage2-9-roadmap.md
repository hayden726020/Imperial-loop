# 阶段 2–9 自主研发总路线图

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v1.3（阶段 2–7 工程集成与三项缺陷收口同步） |
| 日期 | 2026-11-26 |
| 依据 | Master PRD V1.0 §12/§13.5、V3.2、所有者《全项目自主研发授权与执行总指令 V1.0》、所有者 2026-11-24 方案 A 冷启动合并特批、[授权补充协议](../standards/autonomous-stage2-9-supplement.md) |
| 历史基线 | 截至当时的本地主线 `0a99596`（PR #18）及此前 PR #5/6/7/9/10/11/12/13/14/15/16/17/19 引用仅用于追溯历史检查点；当前主线以 GitHub `main` 提交记录与 [README](../../README.md) 为准，不在本文件固定会迅速过期的 SHA |
| 当前状态 | 阶段 1 已关：最终冻结 run `45111553435` / PR #4，首绿 run `45044820832` 保留在既有历史台账。阶段 2 控制面 S1 `b9246d0` → S2 `bcd8030` → S3 `e2aaa07` → S4 `1d63cdf` → S5 `e156917` 已按所有者 2026-11-24 **方案 A（一次性冷启动合并特批）**经 PR #10 `ebbdb8c` 以 `--no-ff` 历史与 `001`–`006` 六份迁移合入 `main`；合后主线回执 108/108（`[文档依据·未实测]`）。**阶段 2 真实端到端与产品刑部独立验收尚未完成，阶段 2 未宣布产品级关闭**。阶段 3–7 指定工程切片已分别经 [PR #21](https://github.com/hayden726020/Imperial-loop/pull/21)、[#22](https://github.com/hayden726020/Imperial-loop/pull/22)、[#23](https://github.com/hayden726020/Imperial-loop/pull/23)、[#24](https://github.com/hayden726020/Imperial-loop/pull/24)、[#25](https://github.com/hayden726020/Imperial-loop/pull/25) 整批合入 `main`，Batch-2～Batch-6 台账随 [PR #26](https://github.com/hayden726020/Imperial-loop/pull/26) 同步；三项集中复审缺陷修复经 [PR #27](https://github.com/hayden726020/Imperial-loop/pull/27)、[#28](https://github.com/hayden726020/Imperial-loop/pull/28)、[#29](https://github.com/hayden726020/Imperial-loop/pull/29) 合入并工程验证，收口见 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md)。PR #30 更新 README、PR #31 恢复 Stage 0 链接并同步收口台账。**代码合入与工程验证不等于阶段正式关闭或产品刑部验收；阶段 3–9 尚未完成正式验收**。§3 各检查点中的隔离分支与短 SHA 均为截至当时的历史引用 |
| 可续接入口 | 本文件、[S1–S4 检查点台账](../reports/stage2-s1-s4-control-plane-checkpoint.md)、[S5 全链整合报告](../reports/stage2-s5-mvp-integration-report.md)、[阶段 3 S1–S2 检查点台账](../reports/stage3-s1-s2-worker-checkpoint.md)、[阶段 3 S3 队列检查点台账](../reports/stage3-s3-worker-pool-queue-checkpoint.md)、[阶段 4 S1 多模块门禁检查点台账](../reports/stage4-s1-multimodule-ci-checkpoint.md)、[阶段 4 S2 本地多模块端到端检查点台账](../reports/stage4-s2-multimodule-e2e-checkpoint.md)、[阶段 5 S1 Bug 自动闭环检查点台账](../reports/stage5-s1-bug-lifecycle-checkpoint.md)、[阶段 5 S2 构建/发布/回滚检查点台账](../reports/stage5-s2-release-rollback-checkpoint.md)、[阶段 6 S1 组织/部门编制、认证与账号池/额度治理检查点台账](../reports/stage6-s1-org-governance-checkpoint.md)、[阶段 7 S1 礼部知识记忆与可复用 Skill 经验沉淀检查点台账](../reports/stage7-s1-knowledge-skill-checkpoint.md)、[首切片子 PRD](stage2-mvp-first-slice-sub-prd.md)、[首切片任务计划](stage2-mvp-first-slice-task-plan.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md)、[历史集成台账](../reports/hungerg-historical-integration-ledger.md)；下一可续接：ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012）`[待准入]` |

Master §12 的三个里程碑不可混淆：阶段 2 技术 MVP、阶段 5 首个集成产品版本、阶段 9 五人团队完整目标版本。阶段 2–8 的日常 QA 由团队承担；阶段 5/8 主观产品体验与阶段 9 所有者最终裁决单独保留。

## 1. 阶段路线图

| 阶段 | 目标 | CORE 关联 | 主要依赖 | 验收与证据 | 放行责任 | 阻塞/续接 |
|---|---|---|---|---|---|---|
| 2 最小端到端 MVP | 皇帝下旨→内阁→户部准入→兵部调度→工部子 PRD/开发→刑部独立验收→受控合并→内阁回奏 | 001/002/003/004/005/006/007/008/012/015 | 阶段 1 账本/权限/Worker/GUI；真实 Git/Worker/执行器；产品刑部 | MVP-A/B/C 真实端到端 + NEG-01~12 适用项；Task→Revision→Attempt→Git→测试→合并→回奏 | 工程关口：规划师记录 + Grok 独立复核；正式记录权属 `[待裁决]`；产品刑部真实验收为阶段关闭前提 | S1–S5 已按所有者 2026-11-24 方案 A 冷启动特批经 PR #10 `ebbdb8c` 合入 `main`（合后 108/108 回执，`[文档依据·未实测]`）；S2 冷启动与 `004/005/006` 合流顺序已落地；**真实端到端与产品刑部独立验收未完成，阶段 2 未关闭**；真实模型/额度/Worker/远端 Git 未验；S1–S5 均只做控制面与账本 |
| 3 多 Worker 协作 | 成员机资源分配、并发隔离、断电排队、租约与安全接力 | 003/005/007/015 | 阶段 2；多机/多 Worker 环境 | 多机并发不超售；旧租约不可覆盖；断线恢复或安全等待 | 工程关口 + Grok；M3 特别审批 | ST3-S1~S3（`a6782b5`/`3fd48ed`/`1560f2a`）经 PR #21 整批合入 `main`，RW-03 释放恢复修复经 PR #28 合入；跨物理机/断电实验未验；资源硬限需真机；阶段未关闭 |
| 4 工程质量完整化 | 多模块 Git/PR/CI、刑部多层审查、合并分级与回归 | 001/003/007/008/015 | 阶段 2/3；多模块测试项目 | 需求→代码→独立验收→合并证据全链稳定；返工回归 | 工程关口 + Grok；M3/R3 例外 | ST4-S1/S2（`3ac7f17`/`013dc60`）经 PR #22 整批合入 `main`，RW-01 合并门禁修复经 PR #27 合入；多模块 CI/合并分级与本地 Git/Worktree 端到端未产品验收；GitHub Free 自建门禁；阶段未关闭 |
| 5 Bug 与交付集成版 | Bug 自动派单、构建/发布、真实复测/回滚、三端兼容追踪 | 009/010/013/015 | 阶段 2–4；构建/发布环境 | 报告 Bug→目标环境复测→版本分发/结案不混淆 | 工程关口 + Grok；**阶段 5 主观体验所有者** | ST5-S1/S2（`e523c34`/`c808b46`）经 PR #23 整批合入 `main`；构建/发布/回滚未接真实 CI/KMS/部署；Android 真机未验；阶段未关闭 |
| 6 组织/资源治理扩展 | 军机处、吏部、户部、兵部、理藩院规划/编制/认证/账号接入增强 | 004/006/014/003/005 | 阶段 2–5；组织与账号策略 | 各部门关键场景可验；授权/额度/资源策略有效 | 工程关口 + Grok；额度/组织所有者 | ST6-S1（`b03bc70`）经 PR #24 合入 `main`；组织/账号/额度策略未产品验收；付费调用禁止；阶段未关闭 |
| 7 知识成长与继承 | 礼部 S1–S3 Skill 候选/验证/发布/继承、项目知识、Agent 档案 | 011 | 阶段 2–6；知识/Skill 存储 | 正式与候选 Skill 区分；来源可追踪；失效可处理 | 工程关口 + Grok；S3 发布责任 | ST7-S1（`0a1b199`）经 PR #25 合入 `main`；知识/Skill 生态与模型进化未产品验收；不得以文档冒充能力；阶段未关闭 |
| 8 GUI 与治理完整化 | 第 20 章纳入视图、治理/审计/健康、复杂恢复与可视化 | 012/015/013 | 阶段 2–7；完整 GUI/可观测 | 全域可观测且不虚构状态；安全机制持续完善 | 工程关口 + Grok；**阶段 8 完整 GUI 集中体验所有者** | 完整 GUI/复杂恢复未开发；主观体验单独保留；下一步 ST8-S1 `[待准入]` |
| 9 五人团队完整版验收 | 全量 CORE、场景、权限、工程与负向系统级回归 | 001–015 | 阶段 2–8 全部 | 覆盖矩阵无未经批准缺项；真实数据/工程证据齐全；最终版本 | Grok 独立复核 + **所有者最终裁决** | 阶段 2–8 不得预填；最终产品体验/发布未完成 |

## 2. CORE 到阶段映射

| CORE | 首次落地 | 完整验收 | 当前状态（截至阶段 1；后续合并与验收进度见上表与 §3） |
|---|---|---|---|
| CORE-001 中央任务账本 | 1 | 9 | 部分实现 |
| CORE-002 自然语言下旨 | 2 | 9 | 开发中（S1 `b9246d0` 经 PR #10 `ebbdb8c` 已合入 `main`；合后 108/108 回执；待真实端到端与产品刑部验收） |
| CORE-003 多用户/项目权限 | 1 | 9 | 部分实现 |
| CORE-004 Agent 组织/部门 | 2 | 9 | 开发中（S3 `e2aaa07` 经 PR #10 `ebbdb8c` 已合入 `main`；组织全量未实现） |
| CORE-005 分布式 Worker | 2 | 9 | 部分实现 |
| CORE-006 执行器/模型调度 | 2 | 9 | 开发中（S3 `e2aaa07` 经 PR #10 `ebbdb8c` 已合入 `main`；真实执行器未接线） |
| CORE-007 Git 隔离/受控合并 | 2 | 9 | 开发中（S4 `1d63cdf` 经 PR #10 `ebbdb8c` 已合入 `main`；仍仅临时本地 Git 验证） |
| CORE-008 独立刑部验收 | 2 | 9 | 开发中（S2 `bcd8030` 经 PR #10 `ebbdb8c` 已合入 `main`；冷启动已按方案 A 裁决；产品刑部真实验收未完成） |
| CORE-009 Bug 自动闭环 | 5 | 9 | 未开始 |
| CORE-010 构建发布回滚 | 5 | 9 | 未开始 |
| CORE-011 知识记忆/Skill | 7 | 9 | 未开始 |
| CORE-012 统一 GUI 中台 | 1 | 9 | 部分实现 |
| CORE-013 内阁群聊/通知 | 2 | 9 | 开发中（S4 `1d63cdf` 经 PR #10 `ebbdb8c` 已合入 `main`；真实通知未接线） |
| CORE-014 账号池/额度治理 | 2 | 9 | 开发中（S3 `e2aaa07` 经 PR #10 `ebbdb8c` 已合入 `main`；真实额度未接线） |
| CORE-015 安全审计/应急 | 1 | 9 | 部分实现 |

本表是计划映射，不改变 Master 原始 CORE 或覆盖矩阵状态；每阶段完成时回填同一覆盖矩阵。表中状态为阶段 1 后的历史口径；阶段 3–7 指定工程切片已合入 `main`（PR #21–#25），但正式阶段验收与产品刑部验收未完成，因此不把任何 CORE 改为“已验证”。当前口径以 [覆盖矩阵](../standards/master-prd-coverage-matrix.md) 与 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md) 为准。

## 3. 阶段 2 切片与首个可实现工作

阶段 2 按 Master §13 与既有 [MVP A/B/C 测试方案](../plans/stage2-mvp-test-acceptance-plan.md) 划分，不以五机/全量 GUI/生产发布为门槛。第一切片（S1）选择依赖最少、可独立验证的：

**正式下旨、讨论/查询/命令分流与 TaskRevision 写入接口契约**

- 主要 CORE-002；支撑 CORE-001/003/015。
- 复用现有 `create_task`：同一事务创建 Task + Revision 1；复用 `task.create` 的 supreme_governor/developer 与项目成员策略。
- 同键同请求体回放原响应；同键不同体 409 `idempotency_conflict`；首次创建不使用 `revision_conflict`；后续修订版本冲突另述。
- 分类理由/授权依据写入 TaskEvent/审计载荷；TaskRevision 现无这两字段，若入 Revision 需迁移并重算 `content_hash`。
- 已实现接口契约与账本/审计逻辑，并随 PR #10 `ebbdb8c` 合入 `main`（提交 `b9246d0`）。
- 不依赖真实模型、真实 Git、Worker、刑部；不触碰 M3 权限模型。
- 子 PRD 与任务计划见 [首切片子 PRD](stage2-mvp-first-slice-sub-prd.md)、[任务计划](stage2-mvp-first-slice-task-plan.md)。
- 准入前需确认：权限模型不变、任务账本契约可扩展、无付费模型调用。若触碰权限/核心架构，按实质升级，不强行归 M2。

### 3.1 S1–S5 控制面与整合检查点（2026-11-24，PR #10 合入后）

S1–S4 四个控制面切片与 S5 全链整合均已通过 Grok 独立工程复核，并按所有者 2026-11-24 **方案 A（一次性冷启动合并特批）**，由千巡执行标准 Merge（`--no-ff`，保留完整 S1→S2→S3→S4→S5 历史与 `001`–`006` 六份迁移）经 PR #10 合入 `main` `ebbdb8c`；合后主线回执 108/108（`[文档依据·未实测]`）。S1–S4 详细回执见 [S1–S4 检查点台账](../reports/stage2-s1-s4-control-plane-checkpoint.md)；S5 合并链、108/108 回执与覆盖项见 [S5 全链整合报告](../reports/stage2-s5-mvp-integration-report.md)。

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| S1 | CORE-002 | `feat/stage2-s1-intent-ledger` | `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89` | `tests/stage2` 26/26 passed，5.19s | PR #10 `ebbdb8c` 已合入 `main` |
| S2 | CORE-008 | `feat/stage2-s2-xingbu-acceptance` | `bcd803079920415148c43c4629689c1bcdcbc671` | `tests/stage2_xingbu` 11/11 passed，4.45s | PR #10 `ebbdb8c` 已合入 `main`；冷启动已按方案 A 裁决 |
| S3 | CORE-004/006/014 | `feat/stage2-s3-admission-dispatch` | `e2aaa07f4ea065c3a8641bfa086f78e8f3982971` | `tests/stage2_admission` 10/10 passed，5.67s | PR #10 `ebbdb8c` 已合入 `main` |
| S4 | CORE-007/013 | `feat/stage2-s4-git-merge-cabinet` | `1d63cdfcd6d4bdf5dc051b9c7d5d2f0eb8dc9940` | `tests/stage2_cabinet` 5/5 passed，2.63s | PR #10 `ebbdb8c` 已合入 `main` |
| S5 | CORE-002/004/006/007/008/013/014 | `feat/stage2-s5-mvp-integration` | `e1569177472091dee91caa959ac142f1f39ce5e5` | 108/108 passed（哈基米 27/27 32.76s + 81/81 20.06s；Grok 27/27 30.62s + 81/81 38.12s）；S5-08 首轮通过 | PR #10 `ebbdb8c` 已合入 `main` |

- 合入 `main` 不等于产品验收通过或阶段 2 关闭；**真实端到端与产品刑部独立验收仍未完成**，Grok 复核不能替代刑部。
- S5 端到端在临时本地 Git 仓库/Worktree（仅 `git config --local`）完成；真实远端 Git、真实消息与付费调用未执行，标 `[需开发]`/`[待验证]`。
- 阶段 3 ST3-S1/ST3-S2/ST3-S3 当时已通过 Grok 工程复核并本地提交，后续经 PR #21 整批合入 `main`；阶段 4 S1–S2 的检查点见 §3.3。

### 3.2 阶段 3 S1–S3 检查点（2026-11-24）

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| ST3-S1 | CORE-005；支撑 003/007/015 | `feat/stage3-s1-worker-fencing-handoff`（基线 `ebbdb8c`） | `a6782b5ad640a7e1cb8012091b6a84584c71f46d` | `tests/stage3_worker_fencing` 20/20 passed，6.68s；哈基米全量 128/128（`[文档依据·未实测]`） | 经 [PR #21](https://github.com/hayden726020/Imperial-loop/pull/21) 合入 `main`；未产品验收 |
| ST3-S2 | CORE-005；支撑 003/007/015 | `feat/stage3-s2-worker-daemon-fencing`（基线 `a6782b5`） | `3fd48ed458a66aa1180cece0973216ef7ab765df` | `tests/stage3_worker_daemon` + `test_worker_daemon_unit.py` + `tests/stage3_worker_fencing` 46/46 passed，14.01s；哈基米全量 154/154（`[文档依据·未实测]`） | 经 PR #21 合入 `main`；未产品验收 |
| ST3-S3 | CORE-005；支撑 003/007/015 | `feat/stage3-s3-worker-pool-queue`（基线 `3fd48ed`） | `1560f2aef88af019e2fd3a4a93565270d7561374` | `tests/stage3_worker_pool_queue` + `tests/stage3_worker_daemon` + `test_worker_daemon_unit.py` + `tests/stage3_worker_fencing` 61/61 passed，33.08s；哈基米全量 169/169（`[文档依据·未实测]`） | 经 PR #21 合入 `main`；未产品验收 |

- ST3-S1 含 `migrations/007_worker_fencing_handoff.sql` 与不可变 `lease_handoffs` 台账；ST3-S2 零新增迁移；ST3-S3 新增 `migrations/008_worker_pool_queue.sql`（容量视图、离线排队、`claim-next`、断线自动重入队），`001`–`007` 零改动，5 个既有测试文件共 14 行迁移断言同步。
- 阶段 3 三份契约与 `007`/`008` 迁移当时位于对应工程分支，现已随 PR #21 合入 `main`；契约见 [S1 子 PRD](stage3-s1-worker-fencing-handoff-sub-prd.md)、[S2 子 PRD](stage3-s2-worker-daemon-fencing-sub-prd.md)、[S3 子 PRD](stage3-s3-worker-pool-queue-sub-prd.md)，完整回执与口径备注见 [阶段 3 S1–S2 检查点台账](../reports/stage3-s1-s2-worker-checkpoint.md) 与 [阶段 3 S3 队列检查点台账](../reports/stage3-s3-worker-pool-queue-checkpoint.md)。
- 工程复核不等同产品刑部验收；阶段 2 与阶段 3 均未关闭；阶段 4 S1–S2 已转入 §3.3。

### 3.3 阶段 4 S1–S2 检查点（2026-11-24）

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| ST4-S1 | CORE-007 / CORE-008；支撑 001/003/015 | `feat/stage4-s1-multimodule-ci-merge-tier`（基线 `1560f2a`） | `3ac7f178ea6747745a13d9332b27081cca722cae` | 8 套件 114/114 passed，52.05s；哈基米全量 195/195（`[文档依据·未实测]`） | 经 [PR #22](https://github.com/hayden726020/Imperial-loop/pull/22) 合入 `main`；未产品验收 |
| ST4-S2 | CORE-007 / CORE-008；支撑 001/003/015 | `feat/stage4-s2-multimodule-e2e-regression`（基线 `3ac7f17`） | `013dc60d7d1875814633405d2eacaf1e50ffe38f` | R2 `tests/stage4_multimodule_e2e` 11/11 passed，35.78s；哈基米 11/11（42.09s）与既有 195/195 合计 206/206（`[文档依据·未实测]`） | 经 PR #22 合入 `main`；未产品验收 |

- ST4-S1 改动 20 files（+3394/−21）：6 个 `control_plane/` 模块、新增 `migrations/009_multimodule_ci_merge_tier.sql`（规则/快照/CI/层/M3 审批五表与 6 个 append-only 触发器）、6 个既有测试文件共 18 行迁移断言 8→9、`tests/stage4_multimodule_ci/` 5 文件 26 条用例与两份 v0.3 冻结契约；`migrations/001`–`008` 零改动。
- ST4-S1 实现口径：快照在 `create_delivery` 同事务按路径段边界冻结；空快照项目零新增拒绝；快照非空时 `functional` 派生与层端点并入交付提交人（403 `self_acceptance_forbidden` 且整笔不落库）；CI 终态更新需新幂等键；6 原因码由 `merge-gate-check`/`create_merge` 共用；effective=M3 强制 `supreme_governor` 并兼容 006 CHECK；新增 10 个端点。
- ST4-S1 契约、`009` 迁移与新测试套件当时位于 ST4-S1 工程分支，现已随 PR #22 合入 `main`；契约见 [S1 子 PRD](stage4-s1-multimodule-ci-merge-tier-sub-prd.md)，完整回执与口径备注见 [阶段 4 S1 多模块门禁检查点台账](../reports/stage4-s1-multimodule-ci-checkpoint.md)。
- ST4-S2 改动 8 files（+2168）：新增 `control_plane/git_adapter.py`（532 行）与 `tests/stage4_multimodule_e2e/` 5 文件（ADAPT-01~07、NEG-4A、E2E-4A/4B/4C 共 11 条用例）；两份已准入 v0.4 冻结契约随分支提交；`migrations/001`–`009` 与既有 195 项测试零改动。
- ST4-S2 实现口径：四个本地受控接口；规范化 `git rev-parse --git-common-dir` 拒绝与宿主共用 `.git` 的主工作区及全部链接工作区，`check-ref-format` 在隔离目标仓执行；`inspect_delivery_diff` 拒绝 `Plan/` 路径；`merge-tree --write-tree` 丢弃首行 40 位树 OID 解析冲突并保留 `--trivial-merge` 只读回退；受控 `--no-ff` 仅在存在 `MERGE_HEAD` 时 `merge --abort`；`exit_code` 0..255 CI 映射；返工链 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`。
- ST4-S2 契约、适配器与新测试套件当时位于 ST4-S2 工程分支，现已随 PR #22 合入 `main`；契约见 [S2 子 PRD](stage4-s2-multimodule-e2e-regression-sub-prd.md)，完整回执与口径备注见 [阶段 4 S2 本地多模块端到端检查点台账](../reports/stage4-s2-multimodule-e2e-checkpoint.md)。
- 工程复核不等同产品刑部验收；阶段 2、3、4 均未关闭；阶段 5 S1 已转入 §3.4。

### 3.4 阶段 5 S1–S2 检查点（2026-11-24）

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| ST5-S1 | CORE-009；支撑 001/003/008/015 | `feat/stage5-s1-bug-lifecycle-ledger`（基线 `013dc60`） | `e523c34b8206ceb11a29f2a036e74f6938a923fc` | R2 `tests/stage5_bug_lifecycle` 13/13 passed，4.13s；哈基米 13/13（4.41s）与既有 217/217 合计 230/230（`[文档依据·未实测]`） | 经 [PR #23](https://github.com/hayden726020/Imperial-loop/pull/23) 合入 `main`；未产品验收 |
| ST5-S2 | CORE-010；支撑 007/009/015 | `feat/stage5-s2-release-rollback-ledger`（基线 `e523c34`） | `c808b46622d48f5677aec5033b98d715838fd4bf` | R2 `tests/stage5_release_rollback` 20/20 passed，6.19s；哈基米 20/20（6.75s）与既有 230/230 合计 250/250（`[文档依据·未实测]`） | 经 PR #23 合入 `main`；未产品验收 |

- ST5-S1 改动 20 files（+2849/−19）：新增 `migrations/010_bug_lifecycle_ledger.sql`（四表、6 个 append-only 触发器、活跃指纹 partial unique index、`version` CAS）、`control_plane/bugs.py`（1033 行）、`tests/stage5_bug_lifecycle/` 5 文件 13 条用例；修改 `api.py`/`models.py`/`schemas.py`/`service.py`（6 动作键、11 端点）；7 个既有测试文件共 24 行迁移断言（23 改 + 1 新增）；两份 v0.3 冻结契约；`migrations/001`–`009` 零改动。
- 实现口径：指纹仅归一化 `symptom`/`error_signature`，`module_key`/`dedup_key` 原值参与；内部 `_create_fix_task_locked` 同写锁同事务原子派单；8 身份复测/关闭隔离、`retest_round==fix_round`、`duplicate_fix_task` 仅 `fixing/retesting`、显式 reopen 活跃指纹 409；关闭须 `create_merge` + `begin_merge` + `merge` 的 `merged` + `merge_sha`。
- 契约、`010` 迁移、内核与测试套件当时位于 ST5-S1 工程分支，现已随 PR #23 合入 `main`；契约见 [S1 子 PRD](stage5-s1-bug-lifecycle-ledger-sub-prd.md)，完整回执与口径备注见 [阶段 5 S1 Bug 自动闭环检查点台账](../reports/stage5-s1-bug-lifecycle-checkpoint.md)。
- ST5-S2 改动 21 files（+2655/−26）：新增 `migrations/011_release_rollback_ledger.sql`（六表、8 个 append-only 触发器、构建与生效指针 `version` CAS）、`control_plane/release.py`（755 行）、`tests/stage5_release_rollback/` 5 文件 20 条用例；修改 `api.py`/`models.py`/`schemas.py`/`service.py`（7 动作键、12 端点）；8 个既有测试文件共 31 行迁移断言（29 改 + 2 新增）；两份 v0.3 冻结契约；`migrations/001`–`010` 零改动。
- ST5-S2 实现口径：构建状态机 `created → verified/failed`（`revoked` 终态不可逆）；R0–R3 环境映射 `R0/dev`、`R1/staging`、`R2/preprod`、`R3/production`；R3 审批绑定 `project_id + build_id + artifact_sha256 + target_env + release_level='R3'`，缺/换包触发 `r3_approval_missing`/`r3_approval_stale`；发布/回滚强制 `supreme_governor`，`403 r3_requires_governor` 在幂等回放前判定；项目级读/写入口非成员统一 `404 not_found`；发布与回滚同事务更新双指针并 CAS；审计经 `audit_events`，对 Bug 三表零写入；`platform_compat_json` 仅记录三端声明。
- ST5-S2 契约、`011` 迁移、内核与测试套件当时位于 ST5-S2 工程分支，现已随 PR #23 合入 `main`；契约见 [S2 子 PRD](stage5-s2-release-rollback-ledger-sub-prd.md)，完整回执与口径备注见 [阶段 5 S2 构建/发布/回滚检查点台账](../reports/stage5-s2-release-rollback-checkpoint.md)。
- 工程复核不等同产品刑部验收；阶段 2、3、4、5 均未关闭。

### 3.5 阶段 6 S1 检查点（2026-11-24）

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| ST6-S1 | CORE-004 / CORE-006 / CORE-014；支撑 003 | `feat/stage6-s1-org-governance-ledger`（基线 `c808b46`） | `b03bc7066ca9f89e50913aa603f70af0e37ce837` | R1 30/30（29.92s）不通过 → R2 **32/32 passed（33.33s）**；哈基米 32/32（11.45s）与既有 250/250 合计 282/282（`[文档依据·未实测]`） | 经 [PR #24](https://github.com/hayden726020/Imperial-loop/pull/24) 合入 `main`；未产品验收 |

- ST6-S1 改动 22 files（+4203/−33）：新增 `migrations/012_org_governance_ledger.sql`（173 行，六表、4 个 append-only 触发器、2 个 partial unique index、`version` CAS）、`control_plane/org_governance.py`（1320 行）、`tests/stage6_org_governance/` 5 文件 32 条用例；修改 `api.py`/`models.py`/`schemas.py`/`service.py`（13 动作键至 87、16 端点）；9 个既有测试文件共 30 改 + 12 新增 = 42 行迁移断言（另 1 行函数名）；两份 v0.2 冻结契约；`migrations/001`–`011` 零改动。
- ST6-S1 实现口径：部门九键与 `max_active_agents`；认证 `pending → certified → suspended → revoked`（revoked 终态）；认证入岗在 `COUNT(certified) < max_active_agents` 后对 `org_departments` 行 CAS 并同时 CAS roster，`rowcount != 1` → 409 `stale_version`；吊销理由 ≥8 字符；`credential_ref` 仅 `vault://` 句柄且全部自由文本经 `SECRET_PATTERNS` 扫描；账号池 `subscription`/`api` 分账、`supreme_governor` 独占审批；额度策略默认级/部门级、`quota_usage_ledger` append-only；`evaluate-dispatch` 只读，`department_cap_exceeded` 仅入 `warnings`；路径级跨项目 404、请求体他项 id 返回 200 + `*_missing`。
- ST6-S1 契约、`012` 迁移、内核与新测试套件当时位于 ST6-S1 工程分支，现已随 PR #24 合入 `main`；契约见 [S1 子 PRD](stage6-s1-org-governance-ledger-sub-prd.md)，完整回执与口径备注见 [阶段 6 S1 组织/部门编制、认证与账号池/额度治理检查点台账](../reports/stage6-s1-org-governance-checkpoint.md)。
- 工程复核不等同产品刑部验收；阶段 2、3、4、5、6 均未关闭。

### 3.6 阶段 7 S1 检查点（2026-11-25）

| 切片 | 主要 CORE | 分支 | Commit | Grok 工程复核 | 状态 |
|---|---|---|---|---|---|
| ST7-S1 | CORE-011 | `feat/stage7-s1-knowledge-skill-ledger`（基线 `b03bc70`） | `0a1b1995921059ebee57a9852abde9045f680f16` | Grok ST7-S1-08 R1 **31/31 passed（70.22s）**；哈基米 31/31（55.01s）与既有 233/233 合计 264/264（`[文档依据·未实测]`） | 经 [PR #25](https://github.com/hayden726020/Imperial-loop/pull/25) 合入 `main`；未产品验收 |

- ST7-S1 改动 23 files（+3855/−37）：新增 `migrations/013_knowledge_skill_ledger.sql`（七表、10 个 append-only 触发器）、`control_plane/knowledge.py`、`tests/stage7_knowledge_skill/` 5 文件 31 条用例；修改 `api.py`/`models.py`/`schemas.py`/`service.py`（15 动作键至 102、17 路由至 142，`/skills/events` 注册于 `/skills/{skill_id}` 之前、`/knowledge/search` 动作键为 `knowledge.search`）；10 个既有测试文件共 35 改 + 17 新增 = 52 行迁移断言同步 12→13（另 2 行函数名修改）；两份 v0.2 冻结契约；`migrations/001`–`012` 零改动。
- ST7-S1 实现口径：`/submit` 仅收 `outcome="submit"`（含 Skill `rejected → pending`），`/review` 禁收 `submit`，非法 outcome 在 `_idempotent` 之前返回 403；追加新版本同事务将 status 降回 `pending`，并用 `expected_version` 对头表 `version` 做 CAS（`rowcount != 1` 返回 409 `stale_version` 回滚）；服务端内容哈希使用 `strip()` 后单 `\n` 拼接的 UTF-8 SHA-256，请求模型 `extra="forbid"`；全部自由文本经 `SECRET_PATTERNS` 扫描，命中 422 `credential_material_detected`，审计只记字段名；同项目不存在与跨项目统一 404 `not_found`，引用路径对既有业务表零写入。
- ST7-S1 契约、`013` 迁移、内核与新测试套件当时位于 ST7-S1 工程分支，现已随 PR #25 合入 `main`；契约见 [S1 子 PRD](stage7-s1-knowledge-skill-ledger-sub-prd.md)，完整回执与口径备注见 [阶段 7 S1 礼部知识记忆与可复用 Skill 经验沉淀检查点台账](../reports/stage7-s1-knowledge-skill-checkpoint.md)。
- 工程复核不等同产品刑部验收；阶段 2、3、4、5、6、7 均未关闭；三项集中复审缺陷修复已完成工程收口（`review_passed / merged / verified`，见 [收口报告](../reports/historical-defects-final-closure.md)），但不改变上述阶段状态；下一可续接步骤 ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012）保持 `[待准入]`。

## 4. 准入、证据与放行

三层门禁不可互相替代：

- **本地研发/自测**：隔离 worktree 内跑单测、服务/HTTP、静态检查；本地全绿不等于 PR 可合并、阶段通过或产品验收。
- **工程 PR 门禁**：PR 必须有适用于该 PR 的 CI 且覆盖最新 head；Grok 独立工程复核；最新 `main`、无阻断/冲突；M1/M2 后由千巡串行合并并验证。**产品刑部能力具备且通过前，阶段 2 工程代码 PR 保持不合并。**
- **产品真实端到端 MVP**：MVP-A/B/C 在真实 Git/Worker/模型/账本上完成并由产品刑部独立验收；Grok/绿色 CI 不能替代。未来阶段关口签署权属未明确时保留 `[待裁决]`；阶段 5/8 体验与阶段 9 所有者最终裁决单列。

每阶段统一流程：

1. 子 PRD 准入：CORE/继承约束/非目标/正常/异常/负向验收/证据链齐全。
2. 实现与自测：真实命令、退出码、失败保留；Mock 不冒充真集成。
3. 独立复核：Grok 只读；不与开发同实例；真实端到端独立验收未做时，Grok 不得替代产品刑部。
4. M 级判定：纯文档/规划 PR 在 M1 门禁满足时可合并；阶段 2 工程代码 PR 必须先由产品内刑部独立验收通过，才进入 M1/M2 自动合并判定；M3/R3 特别审批；费用/权限/主线保护不越权。
5. 合并：满足适用门禁后，由千巡核验并执行。门禁包含该 PR **最新 head** 的适用 CI、Grok 工程复核、最新 `main`、无阻断/冲突；Grok/绿色 CI 不替代刑部；合并串行并核对。
6. 阶段关口：按 §13.5 五项证据表记录；未满足保持未完成/受阻；不预填通过。

证据归档建议：`docs/reports/` + 脱敏 artifact；包含版本/Commit、命令、退出码、环境、证据哈希、复核者。artifact 过期或无归档截图时，结论只保留可复现命令与账本证据，不以截图单独证明。

## 5. 当前实际 CI 覆盖与后续合法方案

- 现有 `.github/workflows/w12-full-regression.yml` 仅由 `pull_request: labeled` 触发，并且只适用于指定阶段 1 head 分支/三目录；**不是通用 CI**。Batch-1 多阶段通用控制面 CI（`.github/workflows/ci-control-plane.yml` 与 `docs/plans/stage2-5-ci-and-integration-closure-plan.md`）已随 PR #18 `0a99596`（Actions Run `#45417580536` 三 Job `static-gate` / `control-plane-tests` 152 passed / `gui-regression` 3 passed 全绿，`[文档依据·未实测]`）合入 `main`，成为覆盖控制面静态门禁、动态测试发现与 GUI 回归的通用主线 CI。
- 阶段 2 PR 必须使用适用于该 PR 的 CI，且覆盖最新 head；不得用阶段 1 W12 结果或绿色标签冒充阶段 2 门禁。绿色 CI 与 Grok 工程终审均不能替代产品刑部独立验收。
- GitHub Free 私有库原生分支保护未核实；只使用自建流程门禁（最新 SHA、CI、独立复核、冲突、合并后验证），不得宣称原生强制保护。2026-11-27 所有者 [ADR-09_FINAL](../adr/ADR-09_FINAL.md) 裁决：Phase 0 外部分支保护门禁调整为「可行性调查、风险登记、临时研发隔离方案真实验证」（调查取证已完成），「正式配置及真实正负向验收」后移 Phase 6，未通过不得进入 Phase 7。
- 阶段 2 工程代码分支 S1–S5 已按所有者方案 A 经 PR #10 `ebbdb8c` 合入 `main`；合入采用 `--no-ff` 保留各切片原始提交与 `001`–`006` 六份迁移。阶段 3–7 切片当时均在隔离分支提交并通过工程复核，后续已按批次整批合入：ST3-S1~S3（`a6782b5`/`3fd48ed`/`1560f2a`）经 PR #21、ST4-S1/S2（`3ac7f17`/`013dc60`）经 PR #22、ST5-S1/S2（`e523c34`/`c808b46`）经 PR #23、ST6-S1（`b03bc70`）经 PR #24、ST7-S1（`0a1b199`）经 PR #25；Batch-2～Batch-6 台账随 PR #26 同步。三项缺陷修复经 PR #27/#28/#29 合入并完成工程验证；README 与 Stage 0 链接收口见 PR #30/#31。上述短 SHA 均为截至当时的历史引用；当前 CI 与主线状态以 GitHub Actions Run 与 `main` 提交记录为准（最新主线 Run `45767250307` 三 Job success，`[实测]`）。纯文档/规划 PR 另按 M1 门禁执行。
- 下一可续接步骤阶段 8 首切片 ST8-S1 在契约 `[待准入]` 前不编码。

## 6. 阶段 5/8/9 保留事项

- 阶段 5 首次集中产品体验、阶段 8 完整 GUI 集中验收：按所有者 V1.0 安排单独保留，不是 Master §12 原退出证据改写。
- 阶段 9 最终裁决：所有者；团队只提供工程与覆盖证据。
- Android 真机/SDK/Gradle/AVD：阶段 2 不启动；若阶段 2 选择 Android 真实项目，另立子 PRD 并补真机/构建验证。

## 7. 风险与未决

| 风险/未决 | 影响 | 责任 | 处理 |
|---|---|---|---|
| 产品刑部真实端到端验收未完成 | S1–S5 控制面已经 PR #10 `ebbdb8c` 合入 `main`，但真实端到端与产品刑部独立验收尚未完成，阶段 2 不能关闭；Grok 复核不能替代刑部 | 组织/治理 | 待真实端到端与产品刑部验收；阶段 2 保持未关闭 |
| 正式关口签署权属 | 阶段 2–8 放行记录可能无合法签署人 | 所有者/治理者 | 签署权属待裁决；不预填阶段 |
| 真实模型/CLI/额度未验 | 执行器/户部准入无法闭环 | 所有者授权、团队验证 | 只用合法渠道；禁止付费试用冒充 |
| 真实 Git/Worker/跨物理机 | MVP 场景无法全真 | 团队/环境 | 先接口切片；环境不足标受阻 |
| GitHub Free 分支保护 | 原生保护未核实，合并存在操作风险 | 千巡/规划师 | 未核实前按自建验收门禁执行：最新 SHA、适用 CI、独立复核、冲突检查、千巡串行合并与合并后验证；不得宣称原生保护。2026-11-27 [ADR-09_FINAL](../adr/ADR-09_FINAL.md) 裁决：正式配置及真实正负向验收后移 Phase 6（`DEFERRED_TO_PHASE_6`），Phase 6 未通过不得进入 Phase 7。 |
| Android 真机/主观体验 | 阶段 5/8 人类体验未闭环 | 所有者 | 延期保留，不要求手验手机 |
| 阶段 2 全 MVP/阶段 3–9 未完成正式验收 | 路线图不等于实现；S1–S5 经 PR #10 `ebbdb8c` 合入 `main`，阶段 3–7 指定工程切片经 PR #21–#25 合入，但真实端到端与产品刑部验收未完成，各阶段未关闭 | 全体 | `tests/stage1_worker` 27 项 `[待验证]`；`tests/stage1_gui_v02` 浏览器、真实远端 Git/消息/付费调用 `[待验证]`/`[需开发]`；三项缺陷修复经 PR #27/#28/#29 完成工程收口（`review_passed / merged / verified`），不等于阶段验收；每阶段重新准入/取证，不预填通过 |
| 阶段 5 第二切片 ST5-S2 已合入、未产品验收 | 构建/发布/回滚仅本地账本，真实 CI/KMS/部署未接线 | 全体 | ST5-S2 `c808b46` 经 PR #23 合入 `main`；真实构建/签名/部署/Android 真机与产品刑部验收未完成；阶段 5 后续裁决 |
| 阶段 6 首切片 ST6-S1 已合入、未产品验收 | 组织/账号/额度仅本地账本，真实供应商/付费/跨机未接线 | 全体 | ST6-S1 `b03bc70` 经 PR #24 合入 `main`；组织/额度/账号策略与产品刑部验收未完成 |
| 阶段 7 首切片 ST7-S1 已合入、未产品验收 | 知识/Skill 仅本地账本，真实模型自动提取/运行时注入/淘汰未接线 | 全体 | ST7-S1 `0a1b199` 经 PR #25 合入 `main`；知识/Skill 生态与产品刑部验收未完成；下一步 ST8-S1 另行准入 |
