# 阶段 5 S1 子 PRD：Bug 自动闭环台账与服务契约

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-009（主）；CORE-001 / CORE-003 / CORE-008 / CORE-015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 基线 | 本地 `feat/stage4-s2-multimodule-e2e-regression` `013dc60d7d1875814633405d2eacaf1e50ffe38f`（ST4-S2 本地提交，未合入 `main`）；分支 `feat/stage5-s1-bug-lifecycle-ledger` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–4 的证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。阶段 4 契约见 [ST4-S1 子 PRD](stage4-s1-multimodule-ci-merge-tier-sub-prd.md) / [ST4-S2 子 PRD](stage4-s2-multimodule-e2e-regression-sub-prd.md)。

> **v0.2 返工说明**：按 Grok 4 项硬性意见，① 完整迁移列表断言必须保留 `009_multimodule_ci_merge_tier` 并在其后追加 `010_bug_lifecycle_ledger`，不得把 009 替换为 010；`test_multimodule_ci.py:51` 保留检查 009 字符串，`:52` 改查 `== 10`；② FixTask 派单只使用内部同事务 helper，在同一写锁/事务内原子写 Task、TaskRevision v1、`task.created` TaskEvent、审计、`bug_case_fix_tasks` 与 `bug_cases` 更新，对外只鉴权 `bug.fix.dispatch`（SUPREME/AGENT），不走公开任务创建入口、不触发 `task.create`，任一步失败整笔回滚；③ 统一轮次：`bug_retest_records.retest_round` 严格等于 `case.fix_round`（≥1），`bug_cases` 只保留 `retest_fail_count`；`duplicate_fix_task` 仅在 `fixing/retesting` 触发，`reopened` 允许派发下一轮；显式 reopen 前检查同项目同指纹活跃 case，冲突返回 409 `active_fingerprint_exists`；④ 明确 `merged` 链：`create_merge` 只追加 `merge_records`，必须再经既有 `begin_merge`（`test_passed → merge_pending`）与 `merge`（`merge_pending → merged`）才满足复测/关闭；仅 `create_merge` 时稳定命中 `fix_task_not_merged`。

> **v0.3 返工说明**：按 Grok 第 3 轮，仅修订 daemon 迁移断言：`tests/stage3_worker_daemon/test_daemon_fencing.py` 第 429 行改 `== 10`、第 430 行改 `010_bug_lifecycle_ledger`，并**新增第 431 行**断言已应用迁移列表仍包含字面量 `009_multimodule_ci_merge_tier`（否则 `test_multimodule_ci.py:51` 扫描 6 文件含 009 会失败）；`test_multimodule_ci.py:51` 继续保留 009 检查，仅 `:52` 改 `== 10`；同步行数由 23 更新为 **24（23 行修改 + 1 行新增）**。

## 1. 目标与真实问题

### 1.1 Master PRD 原文要点（只读提取，`Plan/` 未改）

- CORE-009「Bug 自动闭环」：`BugReport/Case/FixTask；去重、自动派单、复测结案`。
- §7.4 Bug 闭环原文要点：`BugReport 是原始报告，BugCase 是经去重/关联的主问题，FixTask 是受控修复任务。内阁自动立案，户部校验资源，兵部自动派单，工部独立修复，刑部测试；交付到目标版本并满足复测条件后，才按风险分级关闭或由人确认。重复上报不得造成无授权的多实例同时修改同一 Bug。`
- 阶段 5 退出条件：`Bug 自动派单、版本构建/发布、真实复测与回滚、三端兼容追踪`；`报告 Bug 到目标可测试环境复测，版本分发与结案不混淆`。
- 测试员边界原文：`测试员只访问获授权 Bug 和复测资料；不能因为加入群聊而获得研发、生产或跨项目权限。`

### 1.2 当前真实问题

- 现有控制面只有 Task/Revision/Attempt/交付/刑部审查/合并账本，没有原始 Bug 上报、确定性去重、BugCase 状态机、受控 FixTask 派发与目标环境复测记录。
- 没有 Bug 去重，重复上报可能触发多个无授权修复实例；没有“目标环境复测”账本，修复完成与 Bug 结案之间没有可审计证据。
- 租约重试（CORE-005）与构建发布（CORE-010）都不能替代 Bug 结案语义。

### 1.3 期望结果

- `BugReport → BugCase → FixTask → BugRetestRecord → closed / reopen` 全链在本地控制面闭环，所有状态与证据可审计、可幂等、可负向验证。
- 新能力以新增模块/迁移实现，`001`–`009` 零改动，既有 206 项回执不被重写。

## 2. 范围与非目标

### 2.1 本次范围

1. 新增 `migrations/010_bug_lifecycle_ledger.sql`：`bug_reports`、`bug_cases`、`bug_case_fix_tasks`、`bug_retest_records` 四表与 append-only 触发器。
2. 新增内核与服务/HTTP 契约（建议 `control_plane/bugs.py` 内核 + `service.py` 包装，或等价分层；以不破坏既有模块为限）。
3. 新增 11 个端点、6 个动作键与对应测试套件 `tests/stage5_bug_lifecycle/`。
4. 同步既有硬编码迁移断言：迁移数 `9 → 10`；完整列表断言保留 `009_multimodule_ci_merge_tier` 并在其后追加 `010_bug_lifecycle_ledger`；`test_multimodule_ci.py:51` 保留检查 009，`:52` 改查 `== 10`（精确行号见 §7）。
5. 覆盖 BUG-01~、NEG-BUG-01~、MIG-01~ 与既有回归。

### 2.2 明确非目标

- 不做 CORE-010 构建/发布/回滚（R0–R3）与版本分发；留给 ST5-S2。
- 不接真实外部通知/Webhook/GitHub Issues/邮件；不虚构“已通知”。
- 不做 Android 真机复测、GUI 页面、付费模型调用或主观体验验收。
- 不新增角色枚举、不改 `ACTOR_TYPES`/`PROJECT_ROLE_VALUES`（见 §3.3）。
- 不把 CORE-005 租约重试当 Bug 修复，也不把版本发布当结案。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/010_bug_lifecycle_ledger.sql` | 新增（唯一迁移） |
| `control_plane/models.py` | 新增 4 个模型 |
| `control_plane/schemas.py` | 新增请求模型 |
| `control_plane/service.py` | ACTION_ROLES + 服务包装/内核复用 |
| `control_plane/api.py` | 新增 11 个端点 |
| 建议新增 `control_plane/bugs.py` | 指纹/状态机/门禁内核（如采用） |
| `tests/stage5_bug_lifecycle/` | 新增测试包 |
| `migrations/001`–`009`、既有测试（除 §7 断言行） | **零改动** |

## 3. 继承约束与真实角色核对

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与隔离 | 执行点鉴权、跨项目 403/404、单对象统一 404 | 所有端点沿用 `_authorize`；概念角色映射见 §3.3 |
| 账本不可变 | `acceptance_reviews`/`git_deliveries`/`merge_records` append-only | 不 ALTER 既有表；`bug_reports`/`bug_retest_records`/`bug_case_fix_tasks` append-only |
| 任务内核 | `create_task` 写 Task + Revision v1 + TaskEvent + Audit；公开入口自带 `session.begin()` 且二次鉴权 `task.create`（仅 SUPREME/DEVELOPER） | FixTask 使用内部同事务 helper：与 bug 写操作共享同一写锁/事务，原子写 Task/Revision/Event/Audit/link/case；只鉴权 `bug.fix.dispatch`，不走公开任务创建入口 |
| 交付/合并语义 | 交付 head 不可变、merge_records append-only | 复测 `verified_head_sha` 绑定当前 FixTask 的 `merge_records.merge_sha` |
| 迁移纪律 | `001`–`009` 冻结、动态断言 | 仅新增 010；§7 精确同步 24 行（23 行修改 + 1 行新增） |
| 诚实证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]`；远端/通知/跨机标 `[需开发]`/`[待验证]` |

### 3.1 现有真实角色与状态（只读核对 `013dc60`）

- `service.py:61-66`：`SUPREME="supreme_governor"`、`DEVELOPER="developer"`、`TESTER="tester"`、`AGENT="agent_service"`、`WORKER="worker_service"`；`ACTOR_TYPES` 仅此 5 个。
- `PROJECT_ROLE_VALUES = {project_lead, developer, tester, agent_service, worker_service}`（`service.py:132-139`）。
- 任务状态：`draft/ready/running/awaiting_test/testing/test_passed/test_failed/failed/merge_pending/merged/build_pending/built/release_pending/released/acceptance_rejected/blocked/cancelled` 等；复测关闭只认 `FixTask.lifecycle_status == "merged"`。
- 既有阻断：`task.create` 仅 `{SUPREME, DEVELOPER}`（`service.py:97`），故 `agent_service` 不能走公开任务创建入口；`merge.record.create` 仅 `{SUPREME, AGENT}`；交付仅 `{SUPREME, DEVELOPER, AGENT}`；审查仅 `{SUPREME, TESTER}`。

### 3.2 迁移断言硬编码现状（基线实测）

见 §7 的 24 行清单（23 行修改 + 1 行新增；daemon 显式保留 009 字面量；完整列表断言保留 `009` 并在其后追加 `010`；`:51` 保留 009 检查、`:52` 改 `== 10`）；另有 4 个文件为动态 `glob` 读取（`stage1/test_migrations.py`、`stage1/test_restart.py`、`stage2_admission/test_admission_dispatch.py`、`stage1_worker/test_worker_service.py`），不得硬编码修改。

### 3.3 概念角色与真实枚举映射（写死，禁新增枚举）

| 契约术语 | 真实枚举 | 本切片处理 |
|---|---|---|
| `supreme_governor` | `supreme_governor` | 可上报/派单/复测/关闭/重开（治理例外仍审计） |
| `developer` | `developer` | 可上报、可读、不能派单/复测/关闭 |
| `tester` | `tester` | 可上报/复测/关闭/重开；仅获项目授权的 Bug |
| `restricted_tester` | **无独立枚举** | `[需开发]`：本切片以 `tester` + 项目成员 + 授权 Bug 范围承担；**不得新增枚举**，若产品要求独立角色须另立迁移/裁决 |
| `reviewer` | **无独立枚举** | 由 `tester` 承担（与 S1 多层审查一致） |
| `observer` | **无独立枚举** | `[需开发]`：只读由 `bug.read` 对现有 5 角色开放覆盖，不新增角色 |
| `worker_token` | `worker_service` | 无 Bug 写权限；仅 `bug.read`（若项目成员） |

动作键（新增 6 个）：

```text
bug.report.create   {SUPREME, DEVELOPER, TESTER, AGENT}
bug.report.read     {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
bug.fix.dispatch    {SUPREME, AGENT}
bug.retest.create   {SUPREME, TESTER}
bug.close           {SUPREME, TESTER}
bug.reopen          {SUPREME, TESTER}
```

`bug.read` 复用给 case/list/retest 读取；`worker_service` 仅读。`restricted_tester`/`observer` 未获枚举前，不得出现在 `ACTION_ROLES`。

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 公开 `create_task` 自带事务与 `task.create` 鉴权，不能由 agent 直接调用 | `[实测]`：`service.py:3358-3447`；`task.create` 仅 SUPREME/DEVELOPER | 抽内部 `create_fix_task_locked`，与 bug 写共享同一事务/锁，只鉴权 `bug.fix.dispatch` |
| `merge_records.merge_sha` 为 40 位且 append-only | `[实测]`：`006` DDL `CHECK` 与触发器 | 复测 head 绑定 `merge_sha`；缺失则 `fix_task_not_merged` |
| 交付/审查/合并语义可复用 | `[实测]`：`xingbu.py`、`cabinet.py` | 不新增交付/审查表，只读绑定 |
| SQLite 支持 partial unique index | `[实测]`：现有 SQLite 3.x（Python 3.14） | 若环境不支持，改为 `bug_cases` 触发器保证活跃指纹唯一 |
| 现有 206 项回执 | `[文档依据·未实测]`：ST4-S2 检查点台账 | 编码后重跑并如实记录 |

## 5. 功能设计

### 5.1 `migrations/010_bug_lifecycle_ledger.sql`

四表 + 触发器；`001`–`009` 零改动。

**`bug_cases`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 外键 |
| `fingerprint_sha256` | 64 位小写指纹 |
| `module_key` / `dedup_key` | 归一化模块键 / 调用方补充去重键 |
| `title` | 首报摘要 |
| `status` | `open` / `fixing` / `retesting` / `reopened` / `closed` |
| `report_count` / `fix_round` / `retest_fail_count` | 计数（`>=1` / `>=0` / `>=0`）；复测轮次严格使用 `fix_round`，`bug_cases` 不另存 `retest_round` |
| `current_fix_task_id` | 可空，`REFERENCES tasks(id)` |
| `reopened_from_case_id` | 可空，同表自引用 |
| `closed_at` | `status='closed'` 时非空，否则空 |
| `created_at` / `updated_at` / `version` | 时间与 CAS |

```text
CHECK (status IN ('open','fixing','retesting','reopened','closed'))
CHECK (length(fingerprint_sha256)=64 AND fingerprint_sha256=lower(fingerprint_sha256))
CHECK (report_count >= 1 AND fix_round >= 0 AND retest_fail_count >= 0)
CHECK ((status='closed' AND closed_at IS NOT NULL) OR (status!='closed' AND closed_at IS NULL))
CREATE UNIQUE INDEX uq_bug_cases_active_fingerprint
  ON bug_cases(project_id, fingerprint_sha256) WHERE status != 'closed';
```

**`bug_reports`**（append-only）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` / `task_id?` | 主键 / 项目 / 可选关联任务 |
| `module_key` / `symptom` / `error_signature` / `dedup_key` | 上报原文与去重输入 |
| `target_env` | 首报目标环境，非空 |
| `fingerprint_sha256` | 64 位 |
| `case_id` | 归并到的 `bug_cases.id`（同事务写入） |
| `reporter_actor_id` / `idempotency_key` / `created_at` | 上报人与幂等 |

```text
CHECK (length(fingerprint_sha256)=64 AND fingerprint_sha256=lower(fingerprint_sha256))
CHECK (length(trim(module_key)) BETWEEN 2 AND 64)
CHECK (length(trim(target_env)) > 0)
UNIQUE (project_id, reporter_actor_id, idempotency_key)
BEFORE UPDATE/DELETE → RAISE(ABORT, 'bug_reports is append-only')
```

**`bug_case_fix_tasks`**（append-only 派单历史）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` / `bug_case_id` | 主键 / 项目 / case |
| `fix_task_id` | `REFERENCES tasks(id)` |
| `fix_round` | 轮次（`>=1`） |
| `created_by` / `created_at` | 派发者与时间 |

```text
UNIQUE (bug_case_id, fix_round)
UNIQUE (fix_task_id)
BEFORE UPDATE/DELETE → RAISE(ABORT, 'bug_case_fix_tasks is append-only')
```

**`bug_retest_records`**（append-only）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` / `bug_case_id` / `fix_task_id` | 主键与外键 |
| `retest_round` | 与当前 `fix_round` 对齐 |
| `delivery_id?` / `verified_head_sha` | 可选交付 / 必填 40 位目标提交（必须等于 `merge_records.merge_sha`） |
| `target_env` / `verdict` | 环境 / `passed` / `failed` |
| `evidence_ref` / `evidence_sha256` | 证据引用（非空）与 64 位摘要 |
| `tester_actor_id` / `failure_reason` / `idempotency_key` / `created_at` | 复测人、失败原因、幂等 |

```text
CHECK (verdict IN ('passed','failed'))
CHECK (length(verified_head_sha)=40 AND verified_head_sha=lower(verified_head_sha))
CHECK (length(evidence_sha256)=64 AND evidence_sha256=lower(evidence_sha256))
CHECK (length(trim(target_env)) > 0 AND length(trim(evidence_ref)) > 0)
CHECK ((verdict='passed' AND failure_reason='') OR (verdict='failed' AND length(trim(failure_reason)) > 0))
UNIQUE (project_id, tester_actor_id, bug_case_id, idempotency_key)
UNIQUE (bug_case_id, retest_round, tester_actor_id)
BEFORE UPDATE/DELETE → RAISE(ABORT, 'bug_retest_records is append-only')
```

索引：`bug_cases(project_id,status)`、`bug_reports(case_id,created_at)`、`bug_reports(project_id,created_at)`、`bug_case_fix_tasks(case_id,fix_round)`、`bug_retest_records(case_id,retest_round)`。

### 5.2 确定性指纹与归并

```text
normalized_symptom = NFKC(symptom).strip().lower()
                     → 合并连续空白为单空格 → 去除首尾标点
normalized_signature = 同上(error_signature)
fingerprint_sha256 = SHA256(
  project_id + "\n" + module_key + "\n" + normalized_symptom + "\n" +
  normalized_signature + "\n" + dedup_key
)
```

- 新上报：
  - 存在 `status != 'closed'` 的同指纹 case → 追加 `bug_reports` 行（`case_id` 指向该 case），`bug_cases.report_count += 1` 且 `version += 1`（CAS；冲突 `stale_version` 重试一次后 409）；`bug_reports` 仍独立 append-only。
  - 无活跃 case → 新建 `bug_cases(status='open', report_count=1)` + 上报行（同事务）。
- **已关闭 case 再现**：不得覆盖已结案历史；新建 `bug_cases(status='open', reopened_from_case_id=<旧case>)` 与独立上报行；旧 case 保持 `closed`，旧 retest 记录不变。若旧 case 被显式 `reopen`，则走 §5.6 的显式重开。
- 指纹冲突（客户端显式 `dedup_key` 不同但原文相同）由服务端计算，不接受客户端直接传指纹。

### 5.3 BugCase 状态机

```text
open ──dispatch──▶ fixing ──retest(passed)──▶ retesting ──close──▶ closed
  ▲                    │                           │
  └────reopen──────────┴──retest(failed)───────────┘
reopened ──dispatch(下一轮)──▶ fixing
closed ──explicit reopen──▶ reopened
```

- `open`/`reopened` 才允许派单；`fixing` 允许提交复测；`retesting` 允许关闭或再次复测；`closed` 只读（除显式重开）。
- **统一轮次口径**：`bug_retest_records.retest_round` 严格等于当时 `case.fix_round`（≥1）；关闭门禁核对 `retest_round == case.fix_round`，不再与任何“初始为 0”的计数比较；`bug_cases.retest_fail_count` 仅累计失败数。
- 复测 `failed` → `status='reopened'`、`retest_fail_count += 1`（CAS），必须重新派单下一轮 FixTask（`fix_round += 1`）后才能再次复测。
- **merged 链**：`create_merge` 只追加 `merge_records`，不改 lifecycle；必须再执行既有 `begin_merge`（`test_passed → merge_pending`，仅 SUPREME/DEVELOPER）与 `merge`（`merge_pending → merged`）才满足复测/关闭前置。
- 任何状态变更写入审计；`bug_reports`/`bug_retest_records` 不因状态变更而修改。

### 5.4 FixTask 受控派单

- 端点只允许 `bug.fix.dispatch`（`{SUPREME, AGENT}`）；不接受 `developer` 自派。
- **禁止走公开任务创建入口**（`create_task` 自带 `session.begin()` 与 `task.create` 鉴权，仅 SUPREME/DEVELOPER）：会造成独立提交并让 `agent_service` 直接 403。
- 使用内部 `_create_fix_task_locked(session, actor, project_id, ...)`，在**同一写锁与同一数据库事务**内原子写入：`Task`、`TaskRevision v1`、`task.created` `TaskEvent`、审计记录、`bug_case_fix_tasks` 与 `bug_cases` 状态/轮次更新；对外**只鉴权 `bug.fix.dispatch`**，不触发 `task.create`；任一步失败整笔回滚，绝不出现“Task 已提交但 Case 未更新”。
- Task 字段：`title = "Fix: " + case.title`、`goal` 含指纹与复测条件、`priority`/`difficulty` 由请求覆写或默认 `P2/D2`、`lifecycle_status='draft'`、`owner_actor_id=actor`；`acceptance_criteria` 至少包含目标环境、复测通过条件与失败返工条件；`content_hash` 按既有字段计算。
- 写入 `bug_case_fix_tasks(case_id, fix_task_id, fix_round=case.fix_round+1)`；case：`status='fixing'`、`current_fix_task_id=fix_task_id`、`fix_round += 1`、`version += 1`（CAS）。
- 幂等/并发：`Idempotency-Key` 同键同体回放；同键异体 `409 idempotency_conflict`；`UNIQUE(case_id, fix_round)` + `UNIQUE(fix_task_id)` 防重放/并发重复。
- `duplicate_fix_task`（409）**仅在 `case.status in ("fixing", "retesting")` 时触发**；复测失败把 case 推进到 `reopened` 后，即使 `current_fix_task_id` 仍指向 `merged` 的旧 Task，也允许派发 `fix_round += 1` 的新 FixTask（保证 BUG-08 可执行）。
- 不把租约/Attempt 当 FixTask；FixTask 是正式 Task。

### 5.5 目标环境独立复测

- 端点只允许 `bug.retest.create`（`{SUPREME, TESTER}`）；`tester` 必须为项目成员且 case 属该项目。
- 前置门禁：
  1. case 存在且 `status in {fixing, retesting}`；
  2. `fix_task_id == case.current_fix_task_id`；
  3. FixTask `lifecycle_status == "merged"` 且当前 revision 有 `merge_records`。**仅调用 `create_merge` 不够**：必须再经 `begin_merge`（`test_passed → merge_pending`）与 `merge`（`merge_pending → merged`）；仅 `create_merge` 时稳定 `409 fix_task_not_merged`；
  4. `verified_head_sha == merge_records.merge_sha`；否则 `409 head_sha_mismatch`；
  5. `delivery_id` 若提供，必须属于该 FixTask 且其交付链可追溯到该 `merge_records`；否则 `409 delivery_mismatch`；
  6. `target_env` 非空，且与 case 首报环境/派单约束一致（若派单时固定了环境，必须相等；否则 409 `target_env_mismatch`）；
  7. `verdict='failed'` 必须有非空 `failure_reason`；`passed` 必须为空；
  8. 身份隔离（写死 8 身份，任一相等 → `403 self_retest_forbidden`，**整笔不落库**）：
     `fix_task.created_by`、`fix_task.owner_actor_id`、FixTask 当前 revision `created_by`、最新 Attempt `agent_id`、关联 Lease `created_by`、Worker `owner_actor_id`、最新 `git_deliveries.submitted_by`、`merge_records.merged_by`。
- 写入 `bug_retest_records`，`retest_round = case.fix_round`；`passed` → case `status='retesting'`；`failed` → case `status='reopened'` 且 `retest_fail_count += 1`。均 `version += 1` CAS。
- `restricted_tester` 无独立枚举时，由 `tester` 承担；不能读取其他项目/未授权 case（统一 404）。

### 5.6 关闭硬门禁与重开

- `POST /bug-cases/{id}/close`（`{SUPREME, TESTER}`）：
  - case `status == 'retesting'`；
  - FixTask `merged` 且存在当前 revision 的 `merge_records`；
  - 存在 `verdict='passed'`、`fix_task_id=current`、`verified_head_sha=merge_records.merge_sha`、`target_env` 匹配、`retest_round == case.fix_round` 的有效记录；
  - 同一 `retest_round` 下**无任何 `failed` 记录**（未解决失败即 409 `retest_failed_unresolved`）；
  - 关闭前同样要求 FixTask 已走完 `begin_merge → merge` 的 `merged` 链；
  - 关闭人身份同样不得命中 §5.5 的 8 身份集合（否则 `403 self_close_forbidden`）；
  - 通过后 `status='closed'`、`closed_at` 非空、`version += 1`；审计 `bug.case.closed`；不修改旧 retest。
- `POST /bug-cases/{id}/reopen`（`{SUPREME, TESTER}`）：
  - 仅 `status == 'closed'` 可用；必须提供非空 `reason`；
  - **先检查同项目同指纹是否已存在另一条活跃（`status != 'closed'`）case**；存在则 `409 active_fingerprint_exists`，不得抛未捕获 `IntegrityError`，也不得改写已关闭历史；
  - `status='reopened'`、`closed_at=NULL`、`version += 1`；`retest_fail_count` 与 `fix_round` 保持不变；审计 `bug.case.reopened`；
  - 不修改 `bug_retest_records`/旧 FixTask；重开后必须派单下一轮（`fix_round += 1`）与复测。
- 复测 `failed` 的返工路径是 `reopened → dispatch(下一轮 FixTask)`，不是直接改 closed 记录。

### 5.7 端点、权限、幂等与锁序

| # | 方法/路径 | 请求 | 响应 | 动作键 | 幂等 |
|---|---|---|---|---|---|
| 1 | `POST /projects/{project_id}/bug-reports` | `BugReportCreate` | `{"report":..., "case":...}` | `bug.report.create` | 必须 |
| 2 | `GET /projects/{project_id}/bug-reports` | `status?/limit/offset` | `{"items":[...]}` | `bug.report.read` | 否 |
| 3 | `GET /bug-reports/{report_id}` | — | `{"report":...}` | `bug.report.read` | 否 |
| 4 | `GET /projects/{project_id}/bug-cases` | `status?/module_key?/limit/offset` | `{"items":[...]}` | `bug.report.read` | 否 |
| 5 | `GET /bug-cases/{case_id}` | — | `{"case":..., "reports":[...], "fix_tasks":[...], "retests":[...]}` | `bug.report.read` | 否 |
| 6 | `POST /bug-cases/{case_id}/fix-tasks` | `FixTaskCreate` | `{"case":..., "fix_task":..., "link":...}` | `bug.fix.dispatch` | 必须 |
| 7 | `GET /bug-cases/{case_id}/fix-tasks` | — | `{"items":[...]}` | `bug.report.read` | 否 |
| 8 | `POST /bug-cases/{case_id}/retests` | `RetestCreate` | `{"retest":..., "case":...}` | `bug.retest.create` | 必须 |
| 9 | `GET /bug-cases/{case_id}/retests` | `retest_round?` | `{"items":[...]}` | `bug.report.read` | 否 |
| 10 | `POST /bug-cases/{case_id}/close` | `CloseCreate` | `{"case":...}` | `bug.close` | 必须 |
| 11 | `POST /bug-cases/{case_id}/reopen` | `ReopenCreate` | `{"case":...}` | `bug.reopen` | 必须 |

- 写端顺序（全部写端点）：`404 → 403 → 幂等回放 → 缺键 422 → 业务 409`。
- 写锁在鉴权之后；持锁后不得调用 `_deny`/`_record_rejection`（拒绝审计在锁外）。
- `Idempotency-Key`：同键同体回放；同键异体 `409 idempotency_conflict`；缺键 422。
- 所有 `case`/`fix_task` 跨项目访问统一 404，不泄露存在性。

请求模型（`extra="forbid"`）：

```text
BugReportCreate: module_key 2..64, symptom 8..4000, error_signature 0..4000,
  target_env 1..200, task_id?, dedup_key 0..200
FixTaskCreate: expected_version >=1, priority?, difficulty?, target_env 1..200,
  acceptance_criteria?, constraints?
RetestCreate: fix_task_id, delivery_id?, verified_head_sha 40, target_env 1..200,
  verdict Literal['passed','failed'], evidence_ref 1..500, evidence_sha256 64,
  failure_reason 0..4000
CloseCreate: expected_version >=1, fix_task_id, retest_id, target_env 1..200
ReopenCreate: expected_version >=1, reason 8..2000
```

### 5.8 新增错误码

| 错误码 | HTTP | 场景 |
|---|---|---|
| `stale_version` | 409 | BugCase CAS 失败 |
| `bug_case_not_active` | 409 | 非 open/reopened 派单 |
| `duplicate_fix_task` | 409 | `case.status in (fixing, retesting)` 且 `current_fix_task_id` 仍有效 |
| `fix_task_not_merged` | 409 | FixTask 未 merged/无 merge_records，或仅 `create_merge` 未走 `begin_merge → merge` |
| `head_sha_mismatch` | 409 | 复测头 ≠ merge_sha |
| `delivery_mismatch` | 409 | delivery 不属于 FixTask/无法追溯 |
| `target_env_mismatch` | 409 | 环境不一致 |
| `retest_required` | 409 | 关闭缺有效 passed |
| `retest_failed_unresolved` | 409 | 当前轮次存在 failed |
| `reopen_not_applicable` | 409 | 非 closed 重开 |
| `active_fingerprint_exists` | 409 | 显式 reopen 时同项目同指纹已有活跃 case |
| `self_retest_forbidden` | 403 | 复测人命中 8 身份 |
| `self_close_forbidden` | 403 | 关闭人命中 8 身份 |
| `idempotency_conflict` | 409 | 同键异体（既有） |
| `validation_error` / `evidence_insufficient` | 422 | 字段/证据不足（既有） |

### 5.9 不新增角色与边界

- 不新增 `restricted_tester`/`observer`/`reviewer` 枚举；概念映射见 §3.3。若产品要求独立受限测试员或观察者，需另立角色迁移与权限裁决，**本切片不实现**（`[需开发]`）。
- `worker_service` 无 Bug 写权限；不能借 Worker token 上报/复测/关闭。

## 6. 验收标准

### 6.1 正常链路

- [ ] BUG-01：上报生成 `bug_reports` 与 `bug_cases(open)`；指纹确定性，同文本不同空白/大小写归并。
- [ ] BUG-02：活跃 case 同指纹二次上报 → 同一 case，`report_count=2`，两条独立 `bug_reports`。
- [ ] BUG-03：已关闭 case 同指纹再现 → 新 case，`reopened_from_case_id` 指向旧 case，旧 case/旧 retest 不变。
- [ ] BUG-04：派单生成正式 Task + Revision v1 + task_events + audit；case → fixing，fix_round+1。
- [ ] BUG-05：同键派单回放，不重复 Task；并发唯一约束生效。
- [ ] BUG-06：独立 tester 对**经 `begin_merge → merge` 达到 `merged`**的 FixTask 的 `merge_sha` 提交 passed 复测；case → retesting。
- [ ] BUG-07：`create_merge` 落 `merge_records` 后须再 `begin_merge`→`merge`；满足 merged + merge_sha + 当前轮（`retest_round == fix_round`）passed 且无 failed + 环境匹配 → closed。
- [ ] BUG-08：failed 复测 → reopened、`retest_fail_count += 1`；`reopened` 下即使旧 FixTask 仍 merged 也允许派发 `fix_round += 1` 的新 FixTask，下一轮复测闭环。
- [ ] BUG-09：closed 显式 reopen（reason）→ reopened；同指纹已有活跃 case → 409 `active_fingerprint_exists`；旧 retest/FixTask 不变。

### 6.2 负向与零破坏

- [ ] NEG-BUG-01：FixTask 创建/开发/执行/交付/合并身份自复测 → 403，`bug_retest_records` 零新增。
- [ ] NEG-BUG-02：仅 `create_merge` 未 `begin_merge → merge`（仍 `test_passed/merge_pending`）或未落 merge_records → 409 `fix_task_not_merged`。
- [ ] NEG-BUG-03：无 passed / 有 failed 关闭 → 409。
- [ ] NEG-BUG-04：跨项目 case/report → 404；越权角色（developer 派单/复测/关闭、worker 写）→ 403。
- [ ] NEG-BUG-05：`fixing/retesting` 重复派单 → `duplicate_fix_task`；`reopened` 下派下一轮不被误拦；并发同轮派单/复测 → 唯一约束与 `stale_version`。
- [ ] NEG-BUG-06：同键异体 → 409 `idempotency_conflict`；缺键 → 422。
- [ ] NEG-BUG-07：closed 显式 reopen 但同指纹已有活跃 case → 409 `active_fingerprint_exists`（非未捕获 IntegrityError）。
- [ ] MIG-01：010 在临时 SQLite 应用，4 表/索引/触发器存在；`schema_version` 为 010。
- [ ] MIG-02：`001`–`009` 文件 SHA 与 checksum 零变化。
- [ ] MIG-03：§7 的 24 行同步后全绿（23 行修改 + 1 行新增；列表断言保留 009 并追加 010；daemon 430 改 010 且 431 显式断言 009 仍存在；`:52` 改 `== 10`）；4 个动态文件不改。
- [ ] REG-BUG-01：既有 206 项零退化。

## 7. 既有迁移断言逐行清单（基线实测）

**同步口径（24 行：23 行修改 + 1 行新增）**：完整迁移列表断言保留 `009_multimodule_ci_merge_tier` 并在其后追加 `010_bug_lifecycle_ledger`；迁移数与 schema 改为 10/010；`test_multimodule_ci.py:51` 保留 009 字符串检查，`:52` 改查 `== 10`。**不得把 009 替换为 010**。

| 文件 | 行号与改法 |
|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | 11（`==10`）、12（`010_bug_lifecycle_ledger`）、14（`stems[-1]` 010）、51（保留 009 检查）、52（`== 10`） |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 22（009 后追加 010）、24（`==10`）、25（010 schema）、310（`==10`） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 26（009 后追加 010）、28（`==10`）、29（010 schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 429（`==10`）、430（010 schema）、431（**新增**：已应用迁移列表含 `009_multimodule_ci_merge_tier` 字面量） |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | 131（`==10`）、142（009 后追加 010）、144（010 schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 419（009 后追加 010）、421（`==10`）、422（010 schema） |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 844（009 后追加 010）、846（`==10`）、847（010 schema） |

**动态读取文件（不得硬编码修改）**：

- `tests/stage1/test_migrations.py:50-51`
- `tests/stage1/test_restart.py:60-62`
- `tests/stage2_admission/test_admission_dispatch.py:495-497`
- `tests/stage1_worker/test_worker_service.py:386-389`

**daemon 特例**：该文件第 430 行是原 `009` 字面量所在；改为 010 schema 后必须**新增 431 行**保留 `009_multimodule_ci_merge_tier` 断言，否则 `test_multimodule_ci.py:51` 扫描 6 文件含 009 会失败；不得省略该新增断言。

**说明**：`tests/stage4_multimodule_ci/test_multimodule_ci.py:33-37` 的 `[:8]` 与 `009` checksum 断言在新增 010 后仍成立；37 可增补 010 检查，但不得改变其余语义。

## 8. 风险与未决

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| `restricted_tester`/`observer`/`reviewer` 无真实枚举 | 概念权限与 Master 原文有差距 | 产品/所有者 | 本切片以 tester 承担并标 `[需开发]`；不新增枚举 |
| partial unique index 环境差异 | 活跃指纹唯一性 | 哦鲸鲸 | MIG-01 覆盖；不支持时触发器兜底 |
| 8 身份隔离集合遗漏 | 自审自关风险 | 哦鲸鲸 | NEG-BUG-01/关闭门禁覆盖 |
| 复测与 CORE-010 边界混淆 | 结案语义错误 | 哦鲸鲸 | 仅 merged + merge_sha 可复测；构建发布留 ST5-S2 |
| 迁移断言行号漂移 | 既有回归失败 | 哦鲸鲸 | 编码前逐行复核 §7，编码后全量回执 |
| 并发去重竞态 | 重复 case | 哦鲸鲸 | partial unique + CAS + 重试一次 |

## 9. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST5-S1-01）；代码/迁移/测试 ST5-S1-02 起 |
| 测试与结果 | 本批未跑 pytest；仅 `verify_stage0`/`diff --check` |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 010 迁移、内核、端点、测试套件、Grok 复核与产品刑部验收 |
| 阻塞原因 | 待 ST5-S1-01 契约准入 |

## 10. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：Master 原文要点、四表 010、确定性指纹/归并、状态机、FixTask、8 身份复测、关闭硬门禁、11 端点、错误码、23 行迁移断言清单与边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 4 项返工：列表断言保留 009 追加 010（51 保留、52 → ==10）；派单改内部同事务 helper（只鉴权 bug.fix.dispatch）；统一 retest_round==fix_round 与 retest_fail_count、duplicate 仅 fixing/retesting、reopen 活跃指纹 409；写全 begin_merge→merge 的 merged 链 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：daemon 429 改 `==10`、430 改 010 schema，并新增 431 行显式断言迁移列表仍含 009 字面量（保 `test_multimodule_ci.py:51`）；51 保留 009、52 改 `==10`；同步行数 24（23 改 + 1 新增） | 待三次准入；不改变现有实现 |

## 11. 准入检查（编码前）

- [x] 能追溯到有效 CORE-009 与阶段 5 退出条件
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变与关闭门禁已确认
- [x] 非目标明确（不做 CORE-010/外部通知/Android/付费）
- [x] 正常、去重、派单、复测、返工、关闭、负向与迁移兼容均有可执行验收
- [ ] Grok 对契约与 §7 行号复核确认

## 12. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST5-S1-01 评审 | — |
| 治理批准（如需要） | 所有者 | 不涉及新角色/权限枚举 | — |
