# 阶段 5 S2 构建/发布/回滚控制面检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST5-S2 工程复核检查点；阶段 5 S1–S2 纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `e81c15c084e9bf3f0aeab23bfe9a5d49bd05b0ed`（PR #16，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3` / PR #13 `51dab65` / PR #14 `c622228` / PR #15 `9285b4b`）；远端未复核 |
| 范围 | 阶段 5 第一切片 ST5-S1 与第二切片 ST5-S2（CORE-010 构建/发布/回滚控制面 R0–R3 与三端兼容追踪）的分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **ST5-S1 与 ST5-S2 均已通过 Grok 工程复核并在本地隔离分支提交；均未合入 `main`、未开工程 PR、未产品验收；阶段 5 未关闭；阶段 2/3/4 未关闭** |
| 下一可续接 | ST6-S1（组织/部门编制、认证与账号池/额度策略治理扩展：CORE-004/006/014）处于 `[待准入]` |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 5 S1 Bug 自动闭环检查点台账](stage5-s1-bug-lifecycle-checkpoint.md)、[阶段 4 S2 本地多模块端到端检查点台账](stage4-s2-multimodule-e2e-checkpoint.md)、[阶段 4 S1 多模块门禁检查点台账](stage4-s1-multimodule-ci-checkpoint.md)、[阶段 3 S3 队列检查点台账](stage3-s3-worker-pool-queue-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 5 完成。ST5-S2 的两份已准入 v0.3 契约、`migrations/011_release_rollback_ledger.sql`、`control_plane/release.py` 与 `tests/stage5_release_rollback/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 阶段 5 完整检查点总览

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 | 状态 |
|---|---|---|---|---|---|---|
| ST5-S1 | `feat/stage5-s1-bug-lifecycle-ledger` | `013dc60d7d1875814633405d2eacaf1e50ffe38f`（ST4-S2） | `e523c34b8206ceb11a29f2a036e74f6938a923fc` | CORE-009（主）；001/003/008/015（支撑） | Grok ST5-S1-08 第 2 轮通过 | 本地提交；未合入 `main` |
| ST5-S2 | `feat/stage5-s2-release-rollback-ledger` | `e523c34b8206ceb11a29f2a036e74f6938a923fc`（ST5-S1） | `c808b46622d48f5677aec5033b98d715838fd4bf` | CORE-010（主）；007/009/015（支撑） | Grok ST5-S2-08 第 2 轮通过 | 本地提交；未合入 `main` |

两切片均为本地隔离分支提交：未推送、未开工程 PR、未合入 `main`；工程复核不等于产品刑部验收。阶段 5 的工程链在此完成“Bug 自动闭环 → 构建/签名/三端账本 → R0–R3 发布 → 目标环境生效指针 → 受控回滚”的本地闭环，但阶段 5 尚未产品级关闭；阶段 5 首次集中产品体验仍由所有者保留。

## 2. ST5-S2 详情

- 范围：`21 files changed, 2655 insertions(+), 26 deletions(-)`。
- 迁移：新增 `migrations/011_release_rollback_ledger.sql`（141 行，SHA-256 `126cda86d815b5bdb0fa405f8e9c1fd7345ca60d29918f6830f941b7aa5ea418`）：`release_builds` / `release_build_events` / `release_approvals` / `release_deployments` / `release_rollbacks` / `environment_active_releases` 六表；4 个 append-only 表共 8 个触发器；构建与生效指针 `version` CAS、唯一约束；`migrations/001`–`010` 零改动。
- 代码：新增 `control_plane/release.py`（755 行，SHA-256 `bda703d86eadf1e55b4f9cd089f648ea82036760f6fa75af634087f64527d907`），并修改 `api.py`/`models.py`/`schemas.py`/`service.py`（7 动作键、12 端点）。
- 契约：两份已准入 v0.3 冻结契约随分支提交——子 PRD（372 行，SHA-256 `815a786e4595e68393e8321028c31c16c6e1ecef2ece5fc43211806874352267`）与任务计划（190 行，SHA-256 `18d8ddef7a660d7a74a9d3c34b233518f1fd3be967e1776511c0d66c578c5f0c`）；`main` 尚无该文件。
- 断言同步：8 个既有测试文件共 31 行迁移断言（29 改 + 2 新增：S4 `:53` 纯源码 `010_bug_lifecycle_ledger` 扫描 + daemon `:433` 查 `schema_migrations.version` 留存 010；其余列表保留 `001`–`010` 并追加 `011`）。
- 测试：新增 `tests/stage5_release_rollback/` 5 文件 20 条用例（REL-01~10、NEG-REL-01~05、MIG-REL-01~03、REG-REL-01）。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok ST5-S2-08 R1 | 独立复跑 **250/250 passed（135.12s，EXIT=0）**；确认 011 六表/8 触发器/双指针 CAS/R3 403 顺序/审计 `audit_events`/Bug 表零写入与 31 行断言对齐，指出唯一 1 处项目级读/写非成员须返回 `404 not_found` |
| Grok ST5-S2-08 R2 | **通过**：项目级读/写入口均在 `_require` 后、`_authorize` 前调用 `_member_or_404`；本项目内角色越权保持 403，其余 19 文件字节不变；`tests/stage5_release_rollback` **20/20 passed（6.19s，EXIT=0）** |
| 哈基米 R2 全量 | ST5-S2 **20/20 passed（6.75s）**；既有全回归 **230/230 passed**（66/66 `37.79s` + 61/61 `23.75s` + 103/103 `71.66s`），合计 **250/250 passed**；`ruff`、`stage1_checks`、`verify_stage0`、`unittest` 25/25（6.284s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白与 CRLF 检查；见 §7。
- 上述数字仅用于记录 ST5-S2 的工程复核范围；S1–S5、PR #10、阶段 3 S1–S3、ST4-S1/ST4-S2 与 ST5-S1 的既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **构建状态机**：`created → verified/failed`，`revoked` 为终态不可逆；R0–R3 统一要求 `status == verified` 且 `signature_status == verified`。
- **R0–R3 环境映射**：`R0/dev`、`R1/staging`、`R2/preprod`、`R3/production`；R3 审批绑定 `project_id + build_id + artifact_sha256 + target_env + release_level='R3'`，缺/换包触发 `r3_approval_missing`/`r3_approval_stale`。
- **R3 治理**：发布/回滚强制 `supreme_governor`，`403 r3_requires_governor` 在幂等回放前判定；审批 409 在幂等与缺键 422 之后。
- **跨项目隔离**：项目级读/写入口在 `_require` 后、`_authorize` 前调用 `_member_or_404`，非成员统一 `404 not_found`；本项目内角色越权仍 403。
- **双指针 CAS**：发布与回滚在同一笔事务同时更新 `active_build_id` 与 `active_deployment_id`；回滚取目标构建在该环境 `ORDER BY deployed_at DESC, id DESC LIMIT 1` 的既有 deployment。
- **审计与结案分离**：审计统一经既有 `_audit` 写真实表 `audit_events`；发布/回滚对 `bug_cases`/`bug_reports`/`bug_retest_records` 零写入，只读 active release 供复测核对。
- **三端兼容**：`platform_compat_json` 仅记录 `web`/`desktop`/`mobile` 声明与状态，不声称真实构建。

## 5. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：未复跑（Playwright 缺失），`[待验证]`。
- 真实 CI/CD 构建机、KMS 签名、服务器部署、Android 真机/Gradle/AVD、外部通知/Webhook：本切片只做本地账本与受控状态机，未接线，`[需开发]` / `[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：ST5-S1 与 ST5-S2 均仅本地隔离分支提交，未合入 `main`；Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3、4、5 均未关闭；**阶段 5 首次集中产品体验仍由所有者保留**。
- **下一可续接**：ST6-S1（组织/部门编制、认证与账号池/额度策略治理扩展：CORE-004/006/014）保持 `[待准入]`。

## 6. 结论

- ST5-S1（`e523c34`）与 ST5-S2（`c808b46`）均已通过 Grok 独立工程复核并在隔离分支完成本地提交；`main` 尚未包含这两个工程提交。
- 覆盖矩阵中 CORE-009 / CORE-010 仍记 `未开始`，其余 13 项状态均不变。
- 阶段 5 工程链已本地闭环，但产品刑部验收、阶段 5 产品级关闭、阶段 2/3/4 关闭与阶段 5 所有者主观体验均未完成。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白/CRLF 检查。
- 本工作树实测：`python -B scripts/verify_stage0.py` 结果 `PASS`（`document_content` 11 份文档、`secret_scan` 扫描 104 份文本、`relative_links` 全部可解析）；`git --no-optional-locks diff --check` EXIT=0；四份文档 CRLF=0、无行尾空白。文本计数随工作树不同而变化，故不写死为固定值。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST5-S2 检查点与阶段 5 S1–S2 总览、分支/Commit/CORE/回执、口径备注、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |