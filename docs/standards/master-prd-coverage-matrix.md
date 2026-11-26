# Master PRD 需求覆盖矩阵

## 0. 文档控制

| 项目 | 内容 |
|---|---|
| 依据 | [验收协作规范 V1.0](../standards/acceptance-collaboration.md)（2026-11-22）与 `Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx` |
| 基线提交 | `51c4b881db5509dc7d9d8457ec9823b0138546cf` |
| 冻结快照 | `.runtime/takeover-freeze-docs-20261121-231606/manifest.json`，2026-11-21 23:16:06，37 个文件；原始基线只读；第六次 W12 使用 v6 工程快照 |
| 当前出口台账 | [阶段 1 出口证据与待核台账](../reports/stage1-exit-evidence.md)（2026-11-22） |
| 历史主线基线 | 截至当时的本地 `main` `0a99596`（PR #18）及此前 PR #5/6/7/9/10/11/12/13/14/15/16/17/19 引用仅用于追溯历史检查点；当前主线以 GitHub `main` 提交记录与 [README](../../README.md) 为准 |
| 最新检查点同步 | 阶段 2–7 工程切片集成与三项缺陷收口（2026-11-26）：[历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md)、[历史集成台账](../reports/hungerg-historical-integration-ledger.md)；原 ST7-S1 检查点见 [阶段 7 S1 台账](../reports/stage7-s1-knowledge-skill-checkpoint.md)（2026-11-25） |
| W12 第六次测试基线 | `feat/stage1-worker-lease-gui-v02`，head `b3bfb13`、merge checkout `fec704f`。[PR #4 合并记录](https://github.com/hayden726020/Imperial-loop/pull/4)。 |
| 矩阵性质 | 新增文档，不在 37 文件冻结清单内；不改变 Master PRD 原件 |
| 覆盖范围 | 按 Master PRD 原始 CORE-001—015 逐项建档；不只看本批 |

状态只使用规范规定的六种：**未开始、开发中、部分实现、待验收、已验证、受阻**。状态由实际证据决定；延期、未来阶段和所有者裁决写在独立列，不把“延期”当成“已验证”。

## 1. 状态判定规则

- **已验证**：有当前真实执行证据，自动化/工程证据完整，必要人工裁决不缺失。
- **待验收**：实现和证据存在，但正式独立验收或所有者裁决未完成。
- **部分实现**：只覆盖 CORE 的一部分，且有可复现证据；缺口明确。
- **开发中**：有进行中的实现，但证据不足以进入部分实现/待验收。
- **受阻**：存在明确外部或环境阻塞，当前不能继续取得必要证据。
- **未开始**：尚无本批实现或证据。

CORE 共 15 项，Master 原始表初始/完整阶段如下：001(1/9)、002(2/9)、003(1/9)、004(2/9)、005(2/9)、006(2/9)、007(2/9)、008(2/9)、009(5/9)、010(5/9)、011(7/9)、012(1/9)、013(2 基础/9)、014(2/9)、015(1/9)。

## 2. 覆盖矩阵

| CORE ID | Master 原始要求（摘要） | 初始/完整阶段 | 代码/子 PRD | 当前自动化结果 | 独立复审 | 工程证据 | 本批实际覆盖 | 未测/延期/缺口 | 预计阶段 | 所有者裁决 | 状态 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CORE-001 中央任务账本 | 任务/审批/证据同一逻辑状态源，版本化、持久化；断网/重试/重启后事实一致 | 1/9 | `control_plane/service.py`、`models.py`、`migrations/001_initial.sql`、`003_worker_leases_v02.sql`；[子 PRD 07](../stage1/07-sub-prd-worker-lease-gui-v02.md) | `stage1_checks` TEST-01~09；`unittest` 25；六跑 92 passed / exit 0；服务/租约回归 | Grok 第 5 轮代码只读通过；第六次 CI 后独立终审核对工程门槛 | 独立进程/重启/审计证据见报告；当前同机 SQLite | 部分覆盖 | 审批链/全量证据视图未完成 | 阶段 1 继续，阶段 9 全量 | 阶段退出由有权人员确认 | 部分实现 |
| CORE-002 自然语言下旨 | 区分讨论/查询/命令，合法登记与反馈任务 | 2/9 | `control_plane/intent.py`（新）、`api.py`、`schemas.py`、`tests/stage2/`；[首切片子 PRD](../plans/stage2-mvp-first-slice-sub-prd.md) | `tests/stage2` 26/26 passed（Grok）；`tests/stage1`+`tests/stage2` 39/39 passed（哈基米）；`stage1_checks`/`unittest` 25/`verify_stage0`/`git diff --check` EXIT=0 | Grok S1-07 工程复核通过；只读工程证据，不计产品刑部 | 本地提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`（6 files, 1438 insertions）；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 含本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执） | 首切片入口分类/查询/命令创建；不接真实模型 | `tests/stage1_worker` 27 项 `[待验证]`；产品刑部/阶段 2 全 MVP 未完成；幂等恢复非阻断后续项 | 阶段 2 | 产品范围后续裁决 | 开发中 |
| CORE-003 多用户/项目权限 | 五人协作、唯一主责、项目授权、受限测试员；越权拒绝留痕 | 1/9 | `control_plane/api.py`、`service.py`；[API 契约](../stage1/08-worker-lease-api-contract.md) | 六跑 92 passed；服务/HTTP 负向、跨项目 403、项目 Worker 可见性测试 | Grok 代码复审通过 | 审计留痕、租约 owner/项目隔离证据 | 部分覆盖 | 受限测试员全量场景未验证；阶段 2 多人协作未验；ST6-S1 已随 PR #24 合入 `main` | 阶段 1 续，阶段 2 全量 | 阶段 1 退出裁决 | 部分实现 |
| CORE-004 Agent 组织与部门 | 内阁、军机处、六部及监督机构按职责运作；身份/实例分离 | 2/9 | `control_plane/admission.py`（S3）；`migrations/005_admission_dispatch.sql`；S3 子 PRD/任务计划（已随 PR #10 `ebbdb8c` 合入 `main`） | `tests/stage2_admission` 10/10 passed（Grok，5.67s）；哈基米含阶段 1 合计 55/55 passed；`stage1_checks`/`verify_stage0`/`unittest` 25/`git diff --check` EXIT=0 | Grok S3-07 第 2 轮工程复核通过；只读工程证据，不计产品刑部 | 本地分支 `feat/stage2-s3-admission-dispatch`，Commit `e2aaa07f4ea065c3a8641bfa086f78e8f3982971`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执）；阶段 6 ST6-S1 `b03bc70`（012 六表/4 触发器/2 partial unique index、`org_governance.py` 1320 行、13 动作键至 87、16 路由）已通过 Grok 工程终审并随 PR #24 合入 `main`（`[文档依据·未实测]`，见 [阶段 6 S1 检查点台账](../reports/stage6-s1-org-governance-checkpoint.md)） | 户部/准入/调度最小控制面；部门协同仍为账本侧门禁 | `tests/stage1_worker` 27 项 `[待验证]`；完整部门职责/自治/监督机构未实现；ST6-S1 已随 PR #24 合入 `main`；真实端到端与产品刑部未验收 | 阶段 2 | 组织设计与阶段 2 全量后续裁决 | 开发中 |
| CORE-005 分布式 Worker | 开机授权入池、按需启动、离线排队与恢复；资源上限、不冲击控制面 | 2/9 | `control_plane/worker/`、实例/租约 API；[子 PRD 07](../stage1/07-sub-prd-worker-lease-gui-v02.md) | W-01/02/03~08 服务、HTTP、进程证据；六跑 W-10 GUI 两视口通过 | Grok 第 5 轮进程/代码复核通过；阶段 3 ST3-S1/ST3-S2/ST3-S3 工程复核通过 | 独立进程、心跳、离线扫描、撤租、重启证据；阶段 3 ST3-S1 `a6782b5`（`fencing_token`、不可变 `lease_handoffs`）、ST3-S2 `3fd48ed`（Worker 客户端/守护进程自停、双 Daemon 安全接力）与 ST3-S3 `1560f2a`（`migrations/008_worker_pool_queue.sql`、容量视图、`claim-next`、断线自动重入队）已随 PR #21 整批合入 `main`（`[文档依据·未实测]`，详见 [阶段 3 S1–S2 检查点台账](../reports/stage3-s1-s2-worker-checkpoint.md) 与 [阶段 3 S3 队列检查点台账](../reports/stage3-s3-worker-pool-queue-checkpoint.md)） | 部分覆盖 | 无跨物理机验收；ST3-S3 已随 PR #21 合入 `main`；ST4-S1/S2 经 PR #22、ST5-S1/S2 经 PR #23 合入 `main`；均未产品验收 | 阶段 1 工程续，阶段 2 全量，阶段 3 续 | W-10 GUI 已工程闭环；阶段退出所有者确认 | 部分实现 |
| CORE-006 执行器与模型调度 | CLI 优先/API 补充、D1–D4 模型档位与授权准入 | 2/9 | `control_plane/admission.py`（S3）；`migrations/005_admission_dispatch.sql`；S3 子 PRD/任务计划 | `tests/stage2_admission` 10/10 passed（Grok，5.67s）；哈基米含阶段 1 合计 55/55 passed；基础检查 EXIT=0 | Grok S3-07 第 2 轮工程复核通过；只读工程证据 | 本地分支 `feat/stage2-s3-admission-dispatch`，Commit `e2aaa07f4ea065c3a8641bfa086f78e8f3982971`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执）；阶段 6 ST6-S1 `b03bc70`（012 六表/4 触发器、账号池/额度策略与 `evaluate-dispatch`、13 动作键至 87、16 路由）已通过 Grok 工程终审并随 PR #24 合入 `main`（`[文档依据·未实测]`，见 [阶段 6 S1 检查点台账](../reports/stage6-s1-org-governance-checkpoint.md)） | 渠道/额度台账与 D1–D4 准入、子 PRD、调度门禁；不接真实模型 | 真实 CLI/API 执行、供应商额度探测、付费调用未验；完整调度未实现；ST6-S1 已随 PR #24 合入 `main` | 阶段 2 | 额度与模型授权待所有者 | 开发中 |
| CORE-007 Git 隔离与受控合并 | 独立 Worktree、基线 SHA、PR、M1–M3 保护合并 | 2/9 | `control_plane/cabinet.py`（S4）；`migrations/006_git_merge_cabinet.sql`；S4 子 PRD/任务计划 | `tests/stage2_cabinet` 5/5 passed（Grok，2.63s）；哈基米含阶段 1 合计 50/50 passed；基础检查 EXIT=0 | Grok S4-07 首轮工程复核通过；只读工程证据 | 本地分支 `feat/stage2-s4-git-merge-cabinet`，Commit `1d63cdfcd6d4bdf5dc051b9c7d5d2f0eb8dc9940`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执）；阶段 4 ST4-S1 `3ac7f178ea6747745a13d9332b27081cca722cae`（009 五表、多层审查、M1–M3 门禁）已通过 Grok 工程复核并随 PR #22 合入 `main`（`[文档依据·未实测]`，见 [阶段 4 S1 检查点台账](../reports/stage4-s1-multimodule-ci-checkpoint.md)）；阶段 4 ST4-S2 `013dc60d7d1875814633405d2eacaf1e50ffe38f`（本地 Git/Worktree 适配器、宿主隔离与返工回归 E2E）已通过 Grok 工程复核并随 PR #22 合入 `main`（`[文档依据·未实测]`，见 [阶段 4 S2 本地多模块端到端检查点台账](../reports/stage4-s2-multimodule-e2e-checkpoint.md)） | 受控 git_deliveries/merge_records 与 M1–M3 账本证据；真实 Git/GitHub 未接线 | 本地 Git/Worktree 适配器与受控合并已随 PR #22 合入 `main`；旧 transition 绕过已由 PR #27 修复并验证；真实 GitHub 远端 PR/Actions/分支保护仍未开发；产品刑部与端到端未验收 | 阶段 2 | 合并策略后续裁决 | 开发中 |
| CORE-008 独立刑部验收 | 工部开发与刑部证据隔离；失败反馈、返工、回归 | 2/9 | `control_plane/xingbu.py`（S2）；`migrations/004_xingbu_acceptance.sql`；S2 子 PRD/任务计划 | `tests/stage2_xingbu` 11/11 passed（Grok，4.45s）；哈基米含阶段 1 合计 56/56 passed；基础检查 EXIT=0 | Grok S2-07 第 2 轮工程复核通过；只读工程证据，不计产品刑部自身验收 | 本地分支 `feat/stage2-s2-xingbu-acceptance`，Commit `bcd803079920415148c43c4629689c1bcdcbc671`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成 S4×S2 真实绑定与本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执）；阶段 4 ST4-S1 `3ac7f178ea6747745a13d9332b27081cca722cae`（层唯一键与当前 review 聚合、交付提交人扩展隔离、6 原因码统一）已通过 Grok 工程复核并随 PR #22 合入 `main`（`[文档依据·未实测]`，见 [阶段 4 S1 检查点台账](../reports/stage4-s1-multimodule-ci-checkpoint.md)）；阶段 4 ST4-S2 `013dc60d7d1875814633405d2eacaf1e50ffe38f`（执行适配器、`git-common-dir` 宿主隔离、11 条端到端/负向用例）已通过 Grok 工程复核并随 PR #22 合入 `main`（`[文档依据·未实测]`，见 [阶段 4 S2 本地多模块端到端检查点台账](../reports/stage4-s2-multimodule-e2e-checkpoint.md)） | 刑部验收/失败返工/不可变证据/merge-gate 账本最小闭环；不接真实 Git | 冷启动已按所有者方案 A 裁决并合入 `main`；真实端到端与产品刑部验收未完成；`tests/stage1_worker` 27 项 `[待验证]` | 阶段 2 | 阶段 2 全量/产品验收裁决 | 开发中 |
| CORE-009 Bug 自动闭环 | BugReport/Case/FixTask、去重、自动派单、复测结案 | 5/9 | `control_plane/bugs.py`、`api.py`、`models.py`、`schemas.py`、`service.py`；`migrations/010_bug_lifecycle_ledger.sql`；ST5-S1 子 PRD/任务计划 | `tests/stage5_bug_lifecycle` 13/13 passed（Grok R2，4.13s）；哈基米 13/13（4.41s）与既有 217/217 合计 230/230（`[文档依据·未实测]`） | Grok ST5-S1-08 R2 工程复核通过；只读工程证据，不计产品刑部 | 本地分支 `feat/stage5-s1-bug-lifecycle-ledger`，Commit `e523c34b8206ceb11a29f2a036e74f6938a923fc`；010 四表/6 触发器/活跃指纹 partial unique index、同事务 FixTask 派单、8 身份复测隔离、`merged` + `merge_sha` 关闭门禁；已随 PR #23 合入 `main`（`[文档依据·未实测]`，见 [阶段 5 S1 Bug 自动闭环检查点台账](../reports/stage5-s1-bug-lifecycle-checkpoint.md)） | `BugReport → BugCase 去重 → FixTask → 目标环境复测 → closed/reopen` 本地控制面闭环；不接真实外部通知与真机 | 本地控制面已随 PR #23 合入 `main`；真实外部通知/Android 真机/产品刑部验收未完成；CORE-010 构建发布已随 ST5-S2 经 PR #23 合入 | 阶段 5 | 阶段 5 后续裁决 | 未开始 |
| CORE-010 构建发布回滚 | R0–R3、构建版本、签名/哈希/环境、回滚 | 5/9 | `control_plane/release.py`、`api.py`、`models.py`、`schemas.py`、`service.py`；`migrations/011_release_rollback_ledger.sql`；ST5-S2 子 PRD/任务计划 | `tests/stage5_release_rollback` 20/20 passed（Grok R2，6.19s）；哈基米 20/20（6.75s）与既有 230/230 合计 250/250（`[文档依据·未实测]`） | Grok ST5-S2-08 R2 工程复核通过；只读工程证据，不计产品刑部 | 本地分支 `feat/stage5-s2-release-rollback-ledger`，Commit `c808b46622d48f5677aec5033b98d715838fd4bf`；011 六表/8 触发器/双指针 CAS、构建状态机 `created → verified/failed`、R0–R3 门禁与 R3 `supreme_governor` 绑定审批、12 端点；已随 PR #23 合入 `main`（`[文档依据·未实测]`，见 [阶段 5 S2 构建/发布/回滚检查点台账](../reports/stage5-s2-release-rollback-checkpoint.md)） | `R0–R3 构建/签名 → 环境生效指针 → 受控回滚` 本地控制面闭环；不接真实 CI/KMS/部署 | 本地控制面已随 PR #23 合入 `main`；真实 CI/CD 打包、KMS 签名、真实部署、Android 真机、产品刑部验收未完成 | 阶段 5 | 高风险发布由所有者批准 | 未开始 |
| CORE-011 知识记忆与 Skill | 四层上下文、标准交接、S1–S3 验证/发布/继承 | 7/9 | `control_plane/knowledge.py`、`api.py`、`models.py`、`schemas.py`、`service.py`；`migrations/013_knowledge_skill_ledger.sql`；ST7-S1 子 PRD/任务计划 | `tests/stage7_knowledge_skill` 31/31 passed（Grok R1，70.22s）；哈基米 31/31（55.01s）与既有 233/233 合计 264/264（`[文档依据·未实测]`） | Grok ST7-S1-08 R1 工程终审通过；只读工程证据，不计产品刑部 | 本地分支 `feat/stage7-s1-knowledge-skill-ledger`，Commit `0a1b1995921059ebee57a9852abde9045f680f16`；013 七表/10 触发器、`knowledge.py`、15 动作键至 102、17 路由至 142；已随 PR #25 合入 `main`（`[文档依据·未实测]`，见 [阶段 7 S1 检查点台账](../reports/stage7-s1-knowledge-skill-checkpoint.md)） | `知识条目与可复用 Skill 版本化账本（草稿/待审/正式/弃用与 Skill 激活/吊销状态机、多版本追加降回 pending、CAS、引用、不可变事件与凭据过滤）` 本地控制面闭环；不接真实外部模型与全量生态 | 本地控制面已随 PR #25 合入 `main`；四层上下文运行时注入、真实模型推理/自动提取、S1–S3 成长生态、产品刑部验收未完成；ST8-S1 待准入 | 阶段 7 | 知识/Skill 生态由所有者裁决 | 未开始 |
| CORE-012 统一 GUI 中台 | 个人工作台、任务节点链、Agent 详情/工程证据；跨页对象/权限一致 | 1/9 | `control_plane/web/index.html`、`app.js`、`styles.css`；[历史阻塞证据](../stage1/09-stage1-batch2-acceptance-plan.md#historical-blockers) | GUI 静态契约 1 passed；第 6 次 1440/390 两视口全绿（任务/权限/Worker/6.2）；整轮 92 passed / exit 0 | Grok 独立终审对照 GUI 测试覆盖与 CI 回执 | 三主视图/任务控制/Worker 页代码；第六跑两视口动态通过 | 部分覆盖 | 完整 GUI 跨页对象/复杂恢复未完成；W-11 Android 真机/主观体验延期；**所有者 V1.0 安排**阶段 5/8 集中体验 | 阶段 1 工程续，阶段 5/8 体验 | 所有者 V1.0 安排 W-09/W-11 集中体验；阶段关闭由 Grok/所有者确认 | 部分实现 |
| CORE-013 内阁群聊/通知 | 内部团队群聊；仅内阁以 AI 身份正式发言 | 2（基础）/9 | `control_plane/cabinet.py`（S4）；`migrations/006_git_merge_cabinet.sql`；S4 子 PRD/任务计划 | `tests/stage2_cabinet` 5/5 passed（Grok，2.63s）；哈基米含阶段 1 合计 50/50 passed；基础检查 EXIT=0 | Grok S4-07 首轮工程复核通过；只读工程证据 | 本地分支 `feat/stage2-s4-git-merge-cabinet`，Commit `1d63cdfcd6d4bdf5dc051b9c7d5d2f0eb8dc9940`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执） | 内阁唯一回奏身份/通知幂等/状态一致性账本；真实群聊未接线 | 真实群聊/通知发送未开发；越权发言与虚报状态已由账本门禁覆盖但端到端未验 | 阶段 2 | 产品范围后续裁决 | 开发中 |
| CORE-014 账号池与额度治理 | 订阅/API 分账、所有者授权、额度策略透明 | 2/9 | `control_plane/admission.py`（S3）；`migrations/005_admission_dispatch.sql`；S3 子 PRD/任务计划 | `tests/stage2_admission` 10/10 passed（Grok，5.67s）；哈基米含阶段 1 合计 55/55 passed；基础检查 EXIT=0 | Grok S3-07 第 2 轮工程复核通过；只读工程证据 | 本地分支 `feat/stage2-s3-admission-dispatch`，Commit `e2aaa07f4ea065c3a8641bfa086f78e8f3982971`；S5 整合 `e1569177472091dee91caa959ac142f1f39ce5e5` 完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`）；均随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执）；阶段 6 ST6-S1 `b03bc70`（`account_pool_entries` 审批、`quota_policies` 默认级/部门级、`quota_usage_ledger` append-only、额度软/硬熔断）已通过 Grok 工程终审并随 PR #24 合入 `main`（`[文档依据·未实测]`，见 [阶段 6 S1 检查点台账](../reports/stage6-s1-org-governance-checkpoint.md)） | 项目级渠道/额度台账；unknown/exhausted/未批准/禁用不可用；不接供应商 | 真实账号池、额度轮询、付费调用未开发；ST6-S1 已随 PR #24 合入 `main`；产品刑部/端到端未验收 | 阶段 2 | 费用/额度所有者裁决 | 开发中 |
| CORE-015 安全审计与应急 | 安全边界、审批审计、恢复、合法临时治理；执行点核权 | 1/9 | `control_plane/service.py` 审计/权限、租约安全；[API 契约](../stage1/08-worker-lease-api-contract.md) | 六跑 92 passed；审计/权限/租约/负向测试、`stage1_checks`、`verify_stage0` | Grok 第 5 轮代码复审 | 审计事件、拒绝审计、资源上限、重启证据 | 部分覆盖 | 人工治理覆盖、完整应急/恢复演练未开发；跨物理机未验 | 阶段 1 续，阶段 9 全量 | 高风险操作/阶段退出裁决 | 部分实现 |

## 3. 本批实际覆盖与延期

- **直接/部分覆盖**：CORE-001、003、005、012、015。
- **不覆盖**：CORE-002、004、006、007、008、009、010、011、013、014（仅指阶段 1 历史批次不覆盖；阶段 2 S1–S5 已实现并完成整合与本地 MVP-A/B/C E2E，且随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`（合后主线 108/108 回执），见上表 `开发中`）；真实端到端与产品刑部独立验收尚未完成，阶段 2 未关闭；CORE-008 的外部 Grok 代码审查只记为工程过程证据，不是刑部产品实现。
- **W-09/W-11 主观体验**：按**所有者 V1.0 安排**于阶段 5/8 集中体验，**不算通过**；工程 DOM 证据继续追踪，不要求用户手验手机。
- **W-10**：既有同机独立进程 HTTP 证据覆盖心跳和超时离线。第六次 CI 另行验证了两个视口的 Worker 暂停、恢复及离线呈现。
- **W-12**：完整 pytest 需正常审批；历史 exit 1、90 passed、2 errors（Playwright 缺失）只作为历史，不是当前通过。
- **37 文件快照**：只证明冻结基线一致；新增本矩阵/计划不在快照内。工程取证提交为 `b3bfb1339c8c1bc6a7d00037581051d0d2596b91`。

### 3.1 Master §12 原阶段 5/8 与所有者 V1.0 安排

- **Master §12 阶段 5 原退出**：Bug 自动派单、版本构建/发布、真实复测与回滚、三端兼容追踪；退出证据是“报告 Bug 到目标可测试环境复测，版本分发与结案不混淆”。CORE-009/CORE-010 仍为本任务矩阵中的未开始 CORE。
- **Master §12 阶段 8 原退出**：第 20 章纳入范围视图、治理/审计/健康、复杂恢复与可视化；退出证据是“全域可观测且不虚构状态，已有安全机制从早期持续完善”。本批未实现该阶段，不能以 GUI 静态契约替代。
- **所有者 V1.0 安排**：阶段 5 首次集中产品体验、阶段 8 完整 GUI 集中验收；这是体验裁决安排，不是 Master 原退出证据的改写，也不改变 CORE-009/010/015 等实现状态。

### 3.2 第六次运行与独立复核（2026-11-23）

- P1-A~P1-J 与 W-01~W-08 的工程证据见[出口台账](../reports/stage1-exit-evidence.md) §2/§3；P1-H/P1-I 的 HTTP 证据为 W12 运行聚合，未逐文件计数。
- W12 第 6 次：head `b3bfb13` / checkout `fec704f`，run `45044820832` / job `137276998697` / artifact `14763237910`，92 passed / 0 failed / 0 errors / 0 skipped / exit 0 / 64.16s；1440/390 两视口、原三目录、Worker/6.2 全通过。
- W-09/W-10 双视口工程通过；W-11 工程两视口通过，Android 真机/主观产品体验延期；6.2 两视口动态通过；Grok 已确认工程门槛，关闭记录见出口台账和 PR #4。
- W12 工程通过。Grok 独立终审确认工程门槛满足。按所有者事先授权，在 PR #4 正常合并并核验主分支同一文件树后关闭阶段 1。 CORE 本批切片的验证范围见各行。

### 3.3 责任、Android 与阶段风险

- **Android 真机/构建**：阶段 0 仅确认 `adb`；SDK、Gradle、AVD 与真实构建未验（`[待验证]`）。若阶段 2 选择 Android 作为真实项目，须补 SDK/Gradle/模拟器或真机与构建耗时验证；范围为所有者裁决，开发与证据由哦鲸鲸承担。
- **产品主观体验**：W-09/W-11 按所有者 V1.0 安排延期阶段 5/8 集中体验，不等于通过；不要求所有者手验手机。
- **后阶段 CORE 缺口**：CORE-002/004/006/007/008/013/014 已经 S1–S4 控制面切片与 S5 整合完成实现、通过 Grok 工程复核并完成本地 MVP-A/B/C E2E（108/108 回执，`[文档依据·未实测]`），且已随 PR #10 `ebbdb8c` 按所有者方案 A 冷启动合入 `main`；真实端到端与产品刑部验收未做，阶段 2 未关闭；CORE-009/010 阶段 5；CORE-011 阶段 7（ST7-S1 已通过 Grok 工程终审并随 PR #25 合入 `main`）。产品范围/额度/组织/合并/Skill 策略由所有者裁决，规划协调为大肥龙规划师，开发为哦鲸鲸，独立复核为 Grok。
- **阶段风险**：SQLite 单写者与多 Worker 高并发、同机隔离不等于跨物理机断电接力、artifact 保留 7 天且无归档截图、产品主观体验延期、阶段 2 控制面 S1 `b9246d0`/S2 `bcd8030`/S3 `e2aaa07`/S4 `1d63cdf`/S5 `e156917` 已随 PR #10 `ebbdb8c` 合入 `main`（合后主线 108/108 回执）、S2 冷启动与迁移排序已按方案 A 裁决、真实端到端与产品刑部验收未做、阶段 3 ST3-S1~S3、阶段 4 ST4-S1/S2、阶段 5 ST5-S1/S2、阶段 6 ST6-S1、阶段 7 ST7-S1 的指定工程切片已分别经 PR #21/#22/#23/#24/#25 合入 `main`，但均未完成正式阶段验收与产品刑部验收。上述风险在各 CORE 行与出口台账中保留，不因本轮文档更新关闭。
- **下一可续接**：阶段 8 首切片 ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012）保持 `[待准入]`。

## 4. 引用与验证

- 验收规范：[acceptance-collaboration.md](../standards/acceptance-collaboration.md)
- 阶段计划：[04-stage1-task-plan.md](../stage1/04-stage1-task-plan.md)
- 子 PRD/API：[07-sub-prd-worker-lease-gui-v02.md](../stage1/07-sub-prd-worker-lease-gui-v02.md)、[08-worker-lease-api-contract.md](../stage1/08-worker-lease-api-contract.md)
- 历史报告：[阶段 1 第二批报告](../reports/stage1-worker-gui-v02-report.md)、[历史阻塞证据（计划 §4.1）](../stage1/09-stage1-batch2-acceptance-plan.md#historical-blockers)
- 当前出口台账：[阶段 1 出口证据与待核台账](../reports/stage1-exit-evidence.md)
- 冻结清单：`.runtime/takeover-freeze-docs-20261121-231606/manifest.json`
- 安全/历史命令：`python scripts/stage1_checks.py`、`python scripts/verify_stage0.py`、`python -m unittest discover -s tests -v`；完整 pytest 见本计划，未获授权不重试。
- 本矩阵逐项覆盖 Master CORE 001–015；状态不把延期、历史或静态检查写成已验证。阶段 1 工程证据已齐（W12 六跑全绿），但Grok 已确认工程门槛，关闭记录见出口台账和 PR #4；W-11 Android 真机/主观体验等缺口保持未完成。

## 5. 变更记录

| 版本 | 日期 | 修改人 | 变更说明 | 影响 |
|---|---|---|---|---|
| v1.0 | 2026-11-22 | 系统 | 初始 Master PRD 覆盖矩阵归档 | 建立基线 |
| v1.1 | 2026-11-24 | 哦鲸鲸 | 同步 ST6-S1 检查点（CORE-004/006/014 工程证据与缺口） | 纯文档同步 |
| v1.2 | 2026-11-25 | 千问大小姐 | 同步 ST7-S1 检查点（CORE-011 工程证据与缺口；15 个 CORE 状态列保持不变）与 PR #18 `0a99596` 通用控制面 CI 最新主线引用 | 纯文档 M1 同步 |
| v1.3 | 2026-11-26 | 独立审查（文档专项） | 同步阶段 2–7 工程切片已合并事实（PR #21–#26）与三项缺陷工程收口（PR #27–#29）；历史基线改为“截至当时”引用；15 个 CORE 状态列保持不变，不把代码合并写成“已验证” | 纯文档 M1 同步 |