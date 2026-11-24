# 阶段 5 S1 Bug 自动闭环检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST5-S1 工程复核检查点；阶段 5 S1 纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `9285b4b4c428ab58c11f5e229f0bf9b54d9f67f4`（PR #15，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3` / PR #13 `51dab65` / PR #14 `c622228`）；远端未复核 |
| 范围 | 阶段 5 第一切片 ST5-S1（CORE-009 Bug 自动闭环：BugReport → BugCase 去重 → FixTask → 目标环境复测 → 关闭/返工）的分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **ST5-S1 已通过 Grok 工程复核并在本地隔离分支提交；未合入 `main`、未开工程 PR、未产品验收；阶段 5 未关闭；阶段 2/3/4 未关闭** |
| 下一可续接 | ST5-S2（CORE-010 构建/发布/回滚控制面 `R0–R3`）处于 `[待准入]` |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 4 S2 本地多模块端到端检查点台账](stage4-s2-multimodule-e2e-checkpoint.md)、[阶段 4 S1 多模块门禁检查点台账](stage4-s1-multimodule-ci-checkpoint.md)、[阶段 3 S3 队列检查点台账](stage3-s3-worker-pool-queue-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 5 完成。ST5-S1 的两份已准入 v0.3 契约、`migrations/010_bug_lifecycle_ledger.sql`、`control_plane/bugs.py` 与 `tests/stage5_bug_lifecycle/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. ST5-S1 隔离分支

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 | 状态 |
|---|---|---|---|---|---|---|
| ST5-S1 | `feat/stage5-s1-bug-lifecycle-ledger` | `013dc60d7d1875814633405d2eacaf1e50ffe38f`（ST4-S2） | `e523c34b8206ceb11a29f2a036e74f6938a923fc` | CORE-009（主）；CORE-001 / CORE-003 / CORE-008 / CORE-015（支撑） | Grok ST5-S1-08 第 2 轮通过 | 本地提交；未合入 `main` |

该切片为本地隔离分支提交：未推送、未开工程 PR、未合入 `main`；工程复核不等于产品刑部验收。

## 2. ST5-S1 详情

- 范围：`20 files changed, 2849 insertions(+), 19 deletions(-)`。
- 迁移：新增 `migrations/010_bug_lifecycle_ledger.sql`（116 行，SHA-256 `13e9c583bc44d28e4bcd84d207bc77901fb48a6b007517a554374f58f08540a9`）：`bug_cases` / `bug_reports` / `bug_case_fix_tasks` / `bug_retest_records` 四表、6 个 append-only 触发器、活跃指纹 partial unique index、`version` CAS；`migrations/001`–`009` 零改动。
- 代码：新增 `control_plane/bugs.py`（1033 行，SHA-256 `cfeac7eff5686664c52a1985d91d0bd26b29ee8efda595a558fa56bce5ef28e0`），并修改 `control_plane/api.py`、`models.py`、`schemas.py`、`service.py`（6 个动作键、11 个端点）。
- 契约：两份已准入 v0.3 冻结契约随分支提交——子 PRD（454 行，SHA-256 `f2960fdd8004219ea804800b63a29a5e79ce3b61ad1c1f95dfb2d511c380aa63`）与任务计划（202 行，SHA-256 `28bc265e4456ceffa9b1d5cf074e7479ca78de97a0ae39d77dbe1d6c4e023a74`）；`main` 尚无该文件。
- 断言同步：7 个既有测试文件共 24 行迁移断言（23 行修改 + 1 行新增）；daemon 新增查询 `schema_migrations.version` 保留 `009_multimodule_ci_merge_tier` 字面量，`test_multimodule_ci.py:51` 保留 009 检查、`:52` 改 `== 10`。
- 测试：新增 `tests/stage5_bug_lifecycle/` 5 文件 13 条用例（BUG-01~09、NEG-BUG-01~07、MIG-01~03、REG-BUG-01）。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok ST5-S1-08 R1 | 独立复跑 **230/230 passed（124.22s，EXIT=0）**；确认 010 四表/6 触发器、同事务派单、轮次与返工、`begin_merge → merge` 均对齐，指出唯一 1 处指纹原料不得归一化 `module_key`/`dedup_key` |
| Grok ST5-S1-08 R2 | **通过**：指纹原料严格按 v0.3 §5.2 拼接并补齐大小写区分断言，其余 18 文件字节不变；`tests/stage5_bug_lifecycle` **13/13 passed（4.13s，EXIT=0）** |
| 哈基米 R2 全量 | ST5-S1 **13/13 passed（4.41s）**；既有全回归 **217/217 passed**（53/53 `31.01s` + 61/61 `23.27s` + 60/60 `59.96s` + 43/43 非 TCP `10.83s`），合计 **230/230 passed**；`ruff`、`stage1_checks`、`verify_stage0`（139 份文本）、`unittest` 25/25（6.236s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白与 CRLF 检查；见 §7。
- 上述数字仅用于记录 ST5-S1 的工程复核范围；S1–S5、PR #10、阶段 3 S1–S3、ST4-S1/ST4-S2 的既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **确定性指纹**：仅归一化 `symptom` / `error_signature`；`module_key` 与 `dedup_key` 按原值参与 SHA-256——`project_id + "\n" + module_key + "\n" + normalized_symptom + "\n" + normalized_signature + "\n" + dedup_key`。
- **归并与回归**：活跃同指纹追加 `bug_reports` 并 `report_count += 1`；已关闭同指纹再现时新建 `BugCase` 并记录 `reopened_from_case_id`，不覆盖已结案历史。
- **FixTask 同事务派单**：内部 `_create_fix_task_locked` 在同一写锁/事务原子写 Task、TaskRevision v1、`task.created`、审计、`bug_case_fix_tasks` 与 `bug_cases`；对外仅鉴权 `bug.fix.dispatch`（`supreme_governor`/`agent_service`），不触发 `task.create`，任一步失败整笔回滚。
- **复测隔离与轮次**：复测/关闭 8 身份隔离（Task 创建/owner、Revision 创建者、Attempt、Lease、Worker、交付提交人、合并人），冲突 403 且整笔不落库；`bug_retest_records.retest_round == case.fix_round`，`bug_cases` 仅保留 `retest_fail_count`。
- **返工与重开**：复测 `failed` 推至 `reopened` 并允许派发下一轮；`duplicate_fix_task` 仅 `fixing/retesting` 触发；显式 reopen 撞同指纹活跃 case 返回 409 `active_fingerprint_exists`。
- **关闭硬门禁**：必须完成 `create_merge` + `begin_merge` + `merge` 达到 `merged` 与 `merge_sha`，当前轮至少一条 `passed` 且无 `failed`，环境匹配；不与 CORE-005 租约重试或 CORE-010 版本发布混淆。
- **角色边界**：`restricted_tester` / `reviewer` / `observer` 独立角色仍为 `[需开发]`；本切片复用 `tester` + 项目授权，不新增角色枚举。

## 5. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：未复跑（Playwright 缺失），`[待验证]`。
- 真实外部通知/Webhook/GitHub Issues、Android 真机复测：本切片只使用本地控制面与临时 SQLite，未接线，`[需开发]` / `[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：ST5-S1 仅本地隔离分支提交，未合入 `main`；Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3、4、5 均未关闭；阶段 5 主观体验由所有者保留。
- **下一可续接**：ST5-S2（CORE-010 构建/发布/回滚控制面 `R0–R3`）保持 `[待准入]`。

## 6. 结论

- ST5-S1（`e523c34`）已通过 Grok 独立工程复核并在隔离分支完成本地提交；`main` 尚未包含该工程提交。
- 覆盖矩阵中 CORE-009 仍记 `未开始`，不因本地控制面实现提前升级；其余 14 项 CORE 状态均不变。
- 阶段 5 的 Bug 自动闭环工程链已本地闭环，但构建/发布/回滚（ST5-S2）、真实外部通知/真机、产品刑部验收与阶段 5 产品级关闭均未完成。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白/CRLF 检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST5-S1 检查点、分支/Commit/CORE/回执、实现口径、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |