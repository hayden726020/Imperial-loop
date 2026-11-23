# 阶段 2 S2 子 PRD：产品内刑部独立验收、不可变证据链与合并前置门禁

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（S2-01 第 2 轮复审 3 项返工；待第 3 轮终审） |
| 状态 | `[待准入]`；本批只写契约，不写业务代码、不创建迁移文件 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-008（主）；CORE-001 / CORE-003 / CORE-007 / CORE-015（支撑） |
| 项目 ID | `<待账本创建>` |
| Task ID / TaskRevision | `<待账本创建>` |
| 当前人类主责 | 大肥龙规划师（无额度期间由副总管哈基米代理总管统筹；权限与边界不变） |
| 执行 Agent 身份 | 哦鲸鲸（S2-01 契约编写；本切片尚未编码） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `main` `7a089e1`（PR #6 合并后）；本轮远端实际状态未复核 |
| 创建 / 更新 | 2026-11-23 |

本子 PRD 只冻结 S2 的编码前契约；**不表示任何能力已实现或已通过**。S2 代码、迁移、接口与测试必须在 S2-01 经规划师/Grok 评审并取得准入后另行实施。

## 1. 目标与真实问题

- 用户问题：阶段 2 目前只有工程自测与外部 Grok 只读复核，没有产品内的刑部独立验收；无法证明“工部执行者”与“验收者”身份隔离，也无法阻止自批、口头摘要冒充证据、失败记录被覆盖、无限返工或未验收合并。
- 期望结果：在中央账本内建立最小可验证的产品刑部闭环——验收者身份取自真实 Token、工部/刑部执行点隔离、不可变结构化证据、失败反馈与返工预算、受控合并前置门禁；所有判定可由账本与审计复现。
- 为什么现在做：CORE-008 是阶段 2 所有工程代码 PR 合并的核心前置能力；没有它，S1 及后续代码只能本地自测，不能进入产品内独立验收。
- 本切片目标边界：只提供账本侧独立的合并前置门禁判定接口 `merge-gate-check`；**不修改**阶段 1 既有 `POST /api/v1/tasks/{id}/transition`（`test_passed` / `begin_merge` / `merge`）。既有 `transition` 端点仍可绕过 `merge-gate-check`；收紧旧转换与真实受控合并执行留待 CORE-007 切片。
- 不做的后果：继续以 Grok 或开发自述替代产品刑部，出现自批、假复验、证据覆盖、无限返工或未验收合并；阶段 2 工程代码 PR 无法合法合并。

## 2. 范围与非目标

### 2.1 本次范围

- 新增只追加（append-only）的 `acceptance_reviews` 表与模型，保存每次刑部验收的完整结构化证据。
- 新增提交验收、查询验收、合并前置门禁四类 API。
- 复用现有 `supreme_governor` / `tester` / `developer` / `worker_service` / `agent_service` 角色与项目成员策略；**不新增角色枚举**。
- 执行点校验：验收者身份、工部/刑部隔离、项目隔离、Revision/Attempt 归属、证据完整性、脱敏与凭据阻断、返工预算、防假复验。
- 与现有 `Task` 六维状态机同步：只推进 `lifecycle_status` 与 `test_status`，不触碰用户最终验收 `acceptance_status` 的后置语义。
- 账本侧合并前置门禁：检查当前 Revision、最新 `passed` 记录、`base_sha` / `head_sha`、执行者隔离与任务可合并状态。

### 2.2 明确非目标

- 不新增 `actor_type` / `project_role` 枚举；不改写既有五角色 RBAC；不把 Grok 计为产品刑部。
- 不修改 `migrations/001_initial.sql`、`002_ledger_v01.sql`、`003_worker_leases_v02.sql`；只新增 `migrations/004_xingbu_acceptance.sql`。
- 不修改 `TaskRevision.content_hash`、既有 Revision 字段或 `TaskEvent` / `AuditEvent` 表结构。
- 不改变阶段 1 既有 `POST /api/v1/tasks/{id}`、`PATCH /tasks/{id}`、`POST /tasks/{id}/revisions`、`POST /tasks/{id}/transitions`、Attempt/Lease 契约与既有测试。
- 不执行真实 Git 写、真实 `main` 合并、远程 PR/CI、模型调用、Worker 启动或 GUI 改动；合并门禁只做账本侧判定，真实受控合并仍属 CORE-007 后续实现。
- 不修改/不收紧既有 `transition` 的 `test_passed` / `begin_merge` / `merge`；既有 `transition` 仍可绕过 `merge-gate-check`，旧转换收紧与真实合并执行留待 CORE-007 切片。
- 不保存原始测试日志文件；本切片证据以结构化 JSON 入库，文件归档另立切片。
- 不实现验收记录的更新、撤销、删除或“重开同一记录”；历史失败与通过记录永久保留。
- 不把 `begin_acceptance` / `user_accepted`（发布后的所有者/用户验收）与产品刑部工程验收混为一谈。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/models.py`：新增 `AcceptanceReview` 模型；不改既有模型字段。
- `migrations/004_xingbu_acceptance.sql`：新增表、唯一键、索引与不可变触发器；不改 001–003。
- `control_plane/service.py`：新增验收服务方法与执行点校验；复用现有 `_authorize`、`_idempotent`、`_audit`、`_task_event` 模式。
- `control_plane/api.py`：注册四类新路由；既有路由不改。
- `control_plane/schemas.py`：新增验收请求/门禁请求模型；`extra="forbid"`。
- `tests/stage2_xingbu/`：新增 S2 独立测试目录，避免与未合入的 S1 `tests/stage2/` 在合并时冲突；S1/S2 均合入后再统一整理。

### 2.4 已知缺口（不在本切片闭合）

- 既有 `POST /api/v1/tasks/{id}/transition` 的 `test_passed` / `begin_merge` / `merge` 仍可绕过 `merge-gate-check`；S2 只提供账本侧独立判定，不提供强制合并保护。
- 真实 Git/远程 `main`/CI 与受控合并执行未实现，留待 CORE-007 后续切片。
- 证据文件归档未实现；本切片仅将结构化 JSON 与哈希写入账本，原始日志文件归档另立切片。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、测试员受限 | 新增 `acceptance.create` / `acceptance.read` / `merge.gate.check` 动作；`acceptance.create` 仅允许 `supreme_governor` 与项目内 `tester`；拒绝 `developer` / `worker_service` / `agent_service` / `project_lead` / 跨项目成员，403 并写 `auth.forbidden` |
| 账本与状态语义 | 唯一事实源、TaskRevision 当前版本、六维状态 | `revision_id` 必须等于 `task.current_revision_id`；`revision_no` 必须等于 `task.current_revision_no`；只更新 `lifecycle_status` / `test_status` / `version` / `updated_at`；不写 `TaskRevision` |
| Git 与合并 | 独立 Worktree/分支、基线 SHA、M 分级 | 验收记录保存 `branch_name` / `base_sha` / `head_sha`；门禁只核对账本与 SHA；不执行远程 Git 或真实合并；保持既有 `transition` 兼容 |
| 独立验收 | 工部不得自批，刑部独立证据 | 验收者 `reviewer_actor_id` 只从 Token 取得；与 `attempt.agent_id`、`revision.created_by`、`lease.created_by`、`task.owner_actor_id`、`task.created_by`、`worker.owner_actor_id` 比对，命中即 403 `self_acceptance_forbidden` |
| 模型与额度 | D1–D4 准入、账号授权、未知额度不当无限 | 本切片不调用模型、不派单、不消耗额度；只处理验收证据 |
| GUI / 视觉 | 御金×石墨黑、状态语义独立于品牌色 | 本切片不改 GUI；后续 GUI 只能读取账本状态，不得伪造“已验收” |
| 安全与隐私 | 不记录长期密钥、最小权限、审计 | 对 `command` / `output_summary` / `failure_reason` / `env_summary` 做敏感模式扫描；命中 422 `secret_detected`，不落原文，只写字段名/模式类别/次数的脱敏审计 |
| 资源硬限 | CPU/RAM/磁盘/并发上限、可暂停共享 | 本切片不启动 Worker、不执行命令；只做账本读写与静态校验 |
| 数据与迁移 | 迁移可追踪、旧数据兼容 | 只追加 `004`；`schema_migrations` 校验现有 001–003 不变；新表外键 `ON DELETE RESTRICT`，禁止覆盖历史证据 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 现有五角色与项目成员策略可复用 | `[实测]` `service.py`：`SUPREME=supreme_governor`、`DEVELOPER=developer`、`TESTER=tester`、`AGENT=agent_service`、`WORKER=worker_service`；`PROJECT_ROLE_CAP` 映射 tester→tester、developer/project_lead→developer | 若必须新增角色，升 M3 并另立任务；本切片不自行改 RBAC |
| 任务六维状态机与转换表可精确复用 | `[实测]` `TASK_TRANSITIONS`、`ATTEMPT_TRANSITIONS`；`Task` 六维字段见 §5.8 | 若状态语义不足，先提交正式 TaskRevision；不得在 S2 私自扩展枚举 |
| Attempt 只能经租约创建 | `[实测]` `create_attempt` 当前固定返回 409 `lease_required`；`acquire_lease` 创建 `ExecutionAttempt` 与 `ExecutionLease` | 验收输入 `attempt_id` 必须来自既有租约流程；不新增 Attempt 创建入口 |
| `ExecutionAttempt` 无 `base_sha` / `head_sha` 字段 | `[实测]` `models.py`；Attempt 仅有 `evidence` JSON | 本切片由请求体提供 SHA，并以 `attempt_id` / `task_id` / `revision_id` 绑定；若后续证据 JSON 含 SHA，可选做一致性校验，不改变表结构 |
| 审计与 TaskEvent 可在同一事务写入 | `[实测]` `_audit` / `_task_event`；`AuditEvent.payload` / `TaskEvent.payload` 为 JSON | 验收写入、状态更新、事件、审计、幂等键同一事务；失败整体回滚 |
| 仓库存在可复用的敏感模式集合 | `[实测]` `scripts/verify_stage0.py`：`SECRET_PATTERNS` 覆盖 GitHub、AWS、OpenAI 风格、Slack、私钥与 Bearer；另有私钥块与凭据模式 | 实现时抽为共享校验模块或等价实现；不把测试脚本反向依赖进业务层 |
| 产品刑部能力在 S2 合入前不存在 | `[实测]` `main 7a089e1`；S1 `b9246d0` 与 S2 代码均未合入 `main` | S2 自身代码 PR 的合并门禁存在自指问题，见 §7；需所有者/M3 特别裁决，不得自行豁免 |
| S1 代码不在 S2 基线 | `[实测]` S2 工作树从 `main 7a089e1` 创建；`control_plane/intent.py` 不在该基线 | S2 契约与测试独立于 S1；S1/S2 合并顺序与集成回归另立任务，不在本切片假设已完成 |

## 5. 功能与流程

### 5.1 角色、项目授权与执行点隔离

#### 5.1.1 动作授权

| 动作 | 允许的 actor_type | 项目成员要求 | 说明 |
|---|---|---|---|
| `acceptance.create` | `supreme_governor`、`tester` | 非 supreme 必须是项目成员且 `project_role=tester` | 提交刑部验收；不接受 `developer` / `worker_service` / `agent_service` / `project_lead` |
| `acceptance.read` | `supreme_governor`、`developer`、`tester`、`agent_service`、`worker_service` | 非 supreme 必须是项目成员 | 列表/详情；只读 |
| `merge.gate.check` | `supreme_governor`、`developer`、`tester` | 非 supreme 必须是项目成员 | 账本侧合并前置检查；不改变任务状态 |

- 拒绝时统一 HTTP 403、`error.code=forbidden`，写 `AuditEvent(action="auth.forbidden", payload={attempted_action, reason})`；不写验收记录、不改任务、不写命令幂等键。
- 任务级接口（`POST/GET /tasks/{task_id}/acceptance-reviews`、`POST /tasks/{task_id}/merge-gate-check`）：任务不存在返回 404 `not_found`；任务存在但跨项目/无权限返回 403 `forbidden`，不返回项目/任务数据。
- 非任务级接口 `GET /acceptance-reviews/{review_id}`：review 不存在、跨项目或调用者非项目成员统一返回 404 `not_found`，不泄露对象存在性。

#### 5.1.2 验收者身份

- `reviewer_actor_id` 严格取自认证 Token 对应的 `ActorContext.actor_id`；请求体不得包含该字段（`extra="forbid"`，发送即 422 `validation_error`）。
- `developer_actor_id` 由 `revision.created_by` 派生；请求体不得覆盖。
- 以下字段逐一比对；`attempt.agent_id` 与 `revision.created_by` 模型非空，若异常为空返回 409 `invalid_state`，绝不跳过：
  1. `attempt.agent_id`（必查；非空；异常空值 409 `invalid_state`）
  2. `revision.created_by`（必查；非空；异常空值 409 `invalid_state`）
  3. `lease.created_by`（仅当 `attempt.lease_id` 非空时查；对应 lease 记录不存在 409 `invalid_state`；`created_by` 非空）
  4. `task.owner_actor_id`（可空；非空才比对）
  5. `task.created_by`（可空；非空才比对，作为补充防御）
  6. `worker.owner_actor_id`（worker 经 `attempt.worker_id` 查询；worker 不存在 409 `invalid_state`；仅跳过空的 `owner_actor_id`，非空才比对）
- 命中任一项返回 403 `self_acceptance_forbidden`；即使 reviewer 是 `supreme_governor` 也拒绝。
- 拒绝时写 `AuditEvent(action="acceptance.self_review_rejected", payload={matched_field, task_id, attempt_id})`，不写 review / 不改 task / 不写幂等键；payload 不含 Token 或原文。

### 5.2 提交流程与合法前置态

提交 `POST /api/v1/tasks/{task_id}/acceptance-reviews` 的固定顺序：

1. 认证 Token；失败 401 `unauthorized`。
2. 读取 Task；不存在 404。任务存在但跨项目/无权限 403 `forbidden`；随后执行 `acceptance.create` 项目授权（权限被撤销后的重放也必须 403）。
3. 解析并规范化请求体（`extra="forbid"`；缺失/额外字段 422），生成规范请求哈希。
4. 幂等检查：`Idempotency-Key` 缺失 422；已有同键同哈希 → 直接返回首次成功响应；同键异哈希 → 409 `idempotency_conflict`；无已有记录则继续。
5. 读取 `revision_id`，校验 `revision.task_id == task_id`、`revision.id == task.current_revision_id`、`revision.revision_no == task.current_revision_no == 请求 revision_no`；否则 409 `stale_revision`。
6. 读取 `attempt_id`，校验 `attempt.task_id == task_id` 且 `attempt.revision_id == revision.id`；否则 409 `attempt_mismatch`。要求 `attempt.status == "succeeded"`；否则 409 `attempt_not_ready`。
7. 校验前置态：`lifecycle_status == "testing"`、`execution_status == "succeeded"`、`test_status == "running"`；否则 409 `invalid_state`（`awaiting_test` 需先执行既有 `start_test`）。
8. 读取关联租约（若 `attempt.lease_id` 非空）；派生 developer 身份并执行 §5.1.2 隔离矩阵。
9. 返工预算检查：若 `prior_failures >= max_rework_rounds`，不写 review / IdempotencyKey；任务为 `testing` 时在同一事务内置回 `blocked`、写 `rework.budget_exhausted` TaskEvent/AuditEvent，并返回 409 `rework_budget_exhausted`。
10. 校验证据（SHA、branch、commands、时间、verdict、failure_reason）；失败 422；随后做敏感模式扫描，命中 422 `secret_detected`。
11. 防假复验检查；不满足 409 `stale_evidence`。
12. 在同一个 `session.begin()` 中写入 review、更新 Task、写 TaskEvent / AuditEvent / IdempotencyKey；提交后返回 200。

重放说明：步骤 4 命中同键同体时跳过步骤 5–11，返回首次响应原文；因此当前 Revision/任务状态已变化不导致重放失败，但 Token、Task 存在性与项目授权仍必须通过。客户端需要当前状态时应另行读取 Task。

前置状态（必须同时满足）：

| 字段 | 允许值 | 失败码 |
|---|---|---|
| `lifecycle_status` | `testing`（须先经既有 `start_test` 从 `awaiting_test` 进入） | 409 `invalid_state` |
| `execution_status` | `succeeded` | 409 `invalid_state` |
| `test_status` | `running` | 409 `invalid_state` |
| `merge_status` | 不得为 `merged` | 409 `already_merged` |
| `lifecycle_status` | 不得为 `blocked` / `failed` / `test_failed` / `test_passed` / `cancelled` | 409 `invalid_state` |

状态同步：

| verdict | 原状态 | 同步后 | 说明 |
|---|---|---|---|
| `passed` | `testing` + `test_status=running` | `lifecycle_status=test_passed`、`test_status=passed` | 应用既有 `test_passed` 语义 |
| `failed` | `testing` + `test_status=running` | `lifecycle_status=test_failed`、`test_status=failed` | 应用既有 `test_failed` 语义；不自动重开、不自动派单 |
| `failed` 且达到返工上限 | `testing` + `test_status=running` | `lifecycle_status=blocked`、`test_status=failed` | 保留失败证据，写 `rework.budget_exhausted` 事件与审计；本次提交仍成功落盘 |

`start_test` 必须由 `supreme_governor`、`developer`、`tester`、`agent_service` 四类身份按现有 `TRANSITION_ROLES["start_test"]` 先通过既有 `POST /tasks/{id}/transitions` 执行（`awaiting_test` → `testing`）；S2 验收 API **不自动调用、不替代、不收窄** 该端点。`awaiting_test` 直接提交返回 409 `invalid_state`，message 提示先执行 `start_test`。

- `acceptance_status` 保持 `pending`；它属于发布后的用户验收，不在 S2 推进。
- `merge_status` 保持 `not_applicable`；合并准备仍由既有 `begin_merge` 完成。
- `build_status` / `release_status` 不变。
- `Task.version` 在同一事务内 +1，`updated_at` 更新；使用 `WHERE id=? AND version=?` CAS，rowcount 非 1 返回 409 `version_conflict` 并整体回滚。
- TaskEvent 写两条：`acceptance.reviewed`（review 摘要）与 `task.transition`（`transition=test_passed|test_failed`，`from=testing`，`to` 为最终 lifecycle，`via=acceptance_review`）。AuditEvent 对应写 `acceptance.reviewed` 与 `task.transition`。
- 既有 `POST /tasks/{id}/transitions` 不修改；S2 不使用 `begin_acceptance`。

### 5.3 返工、预算与防假复验

#### 5.3.1 计数与上限

- 默认 `max_rework_rounds = 3`，由服务端常量写入每条 review 的 `max_rework_rounds`；请求体不得覆盖。
- 统计范围：**同一 `task_id` 的全部历史 `failed` review**，跨 Revision 累计；新 Revision 不重置预算。
- 提交前 `prior_failures = count(acceptance_reviews where task_id=? and verdict='failed')`。
- `verdict=failed`：`rework_round = prior_failures + 1`；`remaining = max(0, max_rework_rounds - rework_round)`。
- `verdict=passed`：`rework_round = prior_failures`（首次通过为 0；第 1 次返工后通过为 1）；`remaining = max(0, max_rework_rounds - prior_failures)`。
- 若 `task.lifecycle_status != "testing"`（含已 `blocked`）：一律返回 409 `invalid_state`，不写 review、不写事件、不写幂等键。
- 仅当 `task.lifecycle_status == "testing"` 且累计失败次数 `prior_failures >= max_rework_rounds` 时：不写 review 与幂等键，在同一事务内将 `lifecycle_status` 置回 `blocked`，写 `rework.budget_exhausted` TaskEvent/AuditEvent，返回 409 `rework_budget_exhausted`，确保任务不滞留在 `testing`。
- 第 `max_rework_rounds` 次失败（默认第 3 次）仍落盘该失败 review，随后将 Task 置 `blocked`，写 TaskEvent / AuditEvent `rework.budget_exhausted`；响应 200 并带 `rework.exhausted=true`。后续提交 409。
- 预算耗尽后 `reopen` 不重置计数；只有所有者/M3 正式变更策略或另立任务才可调整上限。

#### 5.3.2 返工流程

1. `failed` review 落盘；任务 `test_failed`；失败证据可读、不可改。
2. 工部基于证据修复，按既有 `reopen`（允许自 `test_failed`）回到 `ready`；既有转换表不改。
3. 工部通过既有租约流程取得新 Attempt；新执行成功后回到 `awaiting_test`。
4. 再次提交验收时必须绑定新 `attempt_id`；`rework_round` 继续累计。
5. 达到上限后任务 `blocked`；不得自动重试、降级或绕过验收。

#### 5.3.3 防假复验（确定性规则）

对同一 `task_id + revision_id`：

- 若存在历史 `failed` review，后续 `passed` review 必须同时满足：
  1. `attempt_id` 不等于该 task/revision 下**任一** failed review 的 `attempt_id`；
  2. 新 Attempt 的 `created_at` 晚于该 task/revision 下最新 failed review 的 `created_at`；
  3. `head_sha` 不等于最新 failed review 的 `head_sha`。
- 任一不满足返回 409 `stale_evidence`，不写 review、不改任务。
- 本切片采用严格规则：**同 head_sha 的纯复跑不能直接翻为 passed**；必须产生新的代码提交/head 或新的验收任务版本。若产品后续允许同 SHA 环境复跑，需另立 TaskRevision 与证据字段，不在 S2 自行放宽。

### 5.4 不可变结构化证据

#### 5.4.1 请求证据字段

`commands` 必须为非空数组（1–50 条），每条包含：

| 字段 | 约束 |
|---|---|
| `command` | 非空字符串，长度 1–2000；须通过 §5.4.1 口头摘要规则（NFKC + 去首尾/折叠空白后 ≥8，且非空泛词表）；否则 422 `evidence_insufficient` |
| `working_dir` | 非空字符串，长度 1–500；必须是仓库相对路径，拒绝绝对路径、盘符、`..` 越界；失败 422 `invalid_working_dir` |
| `exit_code` | 整数 0–255 |
| `output_summary` | 非空字符串，长度 1–4000；须通过 §5.4.1 口头摘要规则；脱敏后的关键输出摘要 |
| `env_summary` | 非空字符串，长度 1–1000；运行时/版本/环境摘要，不含密钥 |
| `started_at` | ISO 8601 时间，含时区 |
| `finished_at` | ISO 8601 时间，含时区；不得早于 `started_at`；否则 422 `invalid_time_range` |

`verdict` 规则：

- `passed`：所有 `commands[].exit_code == 0`；`failure_reason` 必须为空字符串；否则 422 `evidence_insufficient`。
- `failed`：至少 1 条 `exit_code != 0`；`failure_reason` 非空且长度 1–4000；否则 422 `evidence_insufficient`。
- 空 commands、仅口头摘要、缺少退出码、缺少时间或缺少环境摘要均 422 `evidence_insufficient`。
- `command` 与 `output_summary` 均须归一化（NFKC、去首尾、折叠连续空白）后长度 `>= 8`，且不得整串（不区分大小写）等于固定空泛词表：`ok`、`pass`、`passed`、`done`、`fixed`、`lgtm`、`success`、`通过`、`已通过`、`已测试`、`已修复`、`没问题`、`应该通过`、`看起来正确`；否则 422 `evidence_insufficient`。

#### 5.4.2 SHA、分支与归属

- `base_sha` / `head_sha`：必须为小写全长 40 位十六进制 SHA，正则 `^[0-9a-f]{40}$`；不接受 7–39 位短 SHA 或大写；否则 422 `invalid_sha`。
- `branch_name`：1–200 字符，允许字母、数字、`.`、`_`、`/`、`-`；不得以 `-` 开头、不得含 `..`、不得以 `/` 开头或结尾；否则 422 `validation_error`。
- `revision_no` 必须等于当前 Revision 的编号；见 §5.2。
- `attempt_id` 必须归属同 task + revision 且状态 `succeeded`；见 §5.2。
- `developer_actor_id` 取 `revision.created_by`；reviewer 不得等于任何 §5.1.2 列出的工部身份。

#### 5.4.3 脱敏与凭据阻断

- 扫描范围：`command`、`output_summary`、`failure_reason`、`env_summary` 的全部字符串值。
- 模式：复用仓库 `scripts/verify_stage0.py` 的敏感模式集合（GitHub 凭据、云访问键、OpenAI 风格密钥、Slack 凭据、私钥头/块、Bearer 凭据等），扩展 Cookie/会话/密码赋值模式时须在实现任务中列明。
- 命中任一模式：422 `secret_detected`；不写 acceptance review、不改 task、不写命令幂等键；写 `AuditEvent(action="acceptance.secret_rejected")`，payload 只含 `field`、`pattern`、`count`，**不写命中原文**。
- 未命中也不得把原始命令输出写入应用日志；仅数据库 `commands_json` 保存已扫描的摘要。

#### 5.4.4 `evidence_sha256`

对以下字段计算规范化 SHA-256（UTF-8、`sort_keys=True`、`separators=(",",":")`）：

```text
project_id, task_id, revision_id, attempt_id, base_sha, head_sha,
branch_name, reviewer_actor_id, verdict, commands, failure_reason
```

不含 `id`、`created_at`、`idempotency_key`、`evidence_sha256` 自身，也不含服务端计算的 `rework_round` / `max_rework_rounds`、派生 `developer_actor_id` 与 `revision_no`，保证同证据确定性哈希一致。

#### 5.4.5 不可变性

- 无更新/删除 API；服务层不得对 `AcceptanceReview` 执行 `UPDATE` / `DELETE`。
- `migrations/004_xingbu_acceptance.sql` 创建 `BEFORE UPDATE` / `BEFORE DELETE` 触发器，直接 `RAISE(ABORT)`。
- 外键均 `ON DELETE RESTRICT`；`task_id` / `revision_id` / `attempt_id` 不被级联删除。
- 历史 `failed` 与 `passed` 记录同时保留；合并门禁读取顺序化列表，不覆盖旧记录。

### 5.5 API 契约

#### 5.5.1 提交验收

`POST /api/v1/tasks/{task_id}/acceptance-reviews`

请求头：`Authorization: Bearer <redacted-token>`；`Idempotency-Key: <required>`。

请求体（禁止额外字段；不得含 `reviewer_actor_id` / `developer_actor_id` / `rework_round` / `max_rework_rounds` / `evidence_sha256` / `id` / `created_at`）：

```json
{
  "revision_id": "REV-...",
  "revision_no": 1,
  "attempt_id": "ATT-...",
  "base_sha": "0123456789abcdef0123456789abcdef01234567",
  "head_sha": "89abcdef0123456789abcdef0123456789abcdef",
  "branch_name": "feat/stage2-s2-xingbu-acceptance",
  "verdict": "passed",
  "commands": [
    {
      "command": "python -B -m pytest tests/stage1 -q",
      "working_dir": ".",
      "exit_code": 0,
      "output_summary": "<redacted-summary>",
      "env_summary": "Python 3.14 / SQLite / temp workspace",
      "started_at": "2026-11-23T00:00:00+00:00",
      "finished_at": "2026-11-23T00:05:00+00:00"
    }
  ],
  "failure_reason": ""
}
```

成功响应 200：

```json
{
  "review": {
    "review_id": "ACR-...",
    "project_id": "PRJ-...",
    "task_id": "TASK-...",
    "revision_id": "REV-...",
    "revision_no": 1,
    "attempt_id": "ATT-...",
    "base_sha": "0123456789abcdef0123456789abcdef01234567",
    "head_sha": "89abcdef0123456789abcdef0123456789abcdef",
    "branch_name": "feat/stage2-s2-xingbu-acceptance",
    "reviewer_actor_id": "ACT-...",
    "developer_actor_id": "ACT-...",
    "verdict": "passed",
    "commands": [
      {
        "command": "python -B -m pytest tests/stage1 -q",
        "working_dir": ".",
        "exit_code": 0,
        "output_summary": "<redacted-summary>",
        "env_summary": "Python 3.14 / SQLite / temp workspace",
        "started_at": "2026-11-23T00:00:00+00:00",
        "finished_at": "2026-11-23T00:05:00+00:00"
      }
    ],
    "failure_reason": "",
    "rework_round": 0,
    "max_rework_rounds": 3,
    "evidence_sha256": "<64-hex>",
    "created_at": "2026-11-23T00:05:01+00:00"
  },
  "task": {
    "id": "TASK-...",
    "lifecycle_status": "test_passed",
    "execution_status": "succeeded",
    "test_status": "passed",
    "merge_status": "not_applicable",
    "acceptance_status": "pending",
    "version": 5
  },
  "rework": {"round": 0, "max": 3, "remaining": 3, "exhausted": false},
  "dispatch": false
}
```

- 幂等回放返回首次成功响应；不重复写 review / 事件 / 审计。
- 同键异体 409 `idempotency_conflict`，零写入。
- HTTP 状态：401 / 403 / 404 / 409 / 422 见 §5.9。

#### 5.5.2 查询验收

`GET /api/v1/tasks/{task_id}/acceptance-reviews?limit=50&offset=0`

- 项目成员（`acceptance.read`）可读；非成员 403 `forbidden`。
- 任务不存在 404 `not_found`。
- 返回 `{"items":[...], "limit":50, "offset":0}`；按 `created_at DESC, id DESC` 排序；包含全部不可变字段与 commands；不返回 Token。

`GET /api/v1/acceptance-reviews/{review_id}`

- 若 review 不存在，或调用者不是该 review 所属项目的成员，返回 404 `not_found`（不泄露存在性）。
- 项目成员返回 `{"review": {...}}`；不返回 Token。
- 只读；不写审计（读操作沿用既有读语义）。

#### 5.5.3 合并前置门禁

`POST /api/v1/tasks/{task_id}/merge-gate-check`

请求体：

```json
{
  "expected_revision_no": 1,
  "base_sha": "0123456789abcdef0123456789abcdef01234567",
  "head_sha": "89abcdef0123456789abcdef0123456789abcdef"
}
```

判定顺序与条件：

**前置门禁（非 200）**：

1. 认证；失败 401 `unauthorized`。
2. Task 存在；不存在 404 `not_found`。
3. `merge.gate.check` 项目授权：任务存在但跨项目/无权限 403 `forbidden`，不返回项目/任务数据。
4. 请求体非法（`expected_revision_no < 1`、SHA 非小写 40 位）422 `validation_error` / `invalid_sha`。

**业务检查（一律 HTTP 200；按固定顺序逐项评估并收集全部适用拒绝码，不短路）**：

1. `stale_revision`：`expected_revision_no != task.current_revision_no`，或当前 Revision 不存在。继续评估后续项。
2. `task_blocked`：`task.lifecycle_status != "test_passed"`（至少包含 `blocked` / `cancelled` / `test_failed` / `failed`；`merge_pending` / `merged` 也不得再次放行）。继续评估。
3. 若当前 Revision **无任何刑部记录**：仅加入 `missing_xingbu_acceptance`，并停止后续依赖记录的评估（不再加入第 4–6 项）；与已收集的 `stale_revision` / `task_blocked` 一并返回。
4. 若存在记录：取该 task + revision 的最新 review（`created_at DESC, id DESC`）；最新 verdict 非 `passed` → 加入 `latest_review_not_passed`；此时不评估第 5–6 项（无最新 passed 记录）。
5. 若最新 review 为 `passed`：其 `base_sha` / `head_sha` 与请求不一致 → 加入 `sha_mismatch`；继续。
6. 若最新 review 为 `passed`：`review.reviewer_actor_id` 与当前 Task/Attempt/Revision/Lease/Worker 工部身份（`attempt.agent_id`、`revision.created_by`、`lease.created_by`、`task.owner_actor_id`、`task.created_by`、`worker.owner_actor_id`）冲突 → 加入 `self_acceptance_violation`。若隔离校验所需关联记录缺失或关键字段异常为空，视为隔离不可证明，加入 `self_acceptance_violation`，不引入额外 409。
7. 无任何拒绝码 → `allowed=true`；否则 `allowed=false`。两种结果均 HTTP 200。

响应 200（门禁拒绝不是异常路径，便于合并器收集全部原因）：

```json
{
  "allowed": false,
  "decision": "denied",
  "code": "merge_gate_denied",
  "task_id": "TASK-...",
  "revision_no": 1,
  "review_id": "ACR-...",
  "reasons": [
    {"code": "sha_mismatch", "message": "base_sha or head_sha does not match latest passed review"},
    {"code": "self_acceptance_violation", "message": "reviewer identity conflicts with developer-side identity"}
  ],
  "checked_at": "2026-11-23T00:10:00+00:00"
}
```

- `review_id` 在 `missing_xingbu_acceptance` 时为 `null`；其余为最新记录 ID。
- 允许时 `allowed=true`、`decision="allowed"`、`code="merge_gate_allowed"`、`reasons=[]`。
- 请求体非法（SHA 非小写 40 位、`revision_no < 1`）422 `validation_error` / `invalid_sha`。
- 门禁只写 `AuditEvent(action="merge_gate.checked", payload={allowed, reason_codes, task_id, revision_no, review_id})`；不改 Task/Review/幂等键。
- 门禁不检查远程 `main`、不执行 Git merge；真实受控合并仍由 CORE-007 后续任务负责。通过门禁后仍按既有 `begin_merge` → `merge` 流程执行；S2 不自动合并。
- **本接口是账本侧独立判定，不强制旧路径**：阶段 1 既有 `POST /api/v1/tasks/{id}/transition` 的 `test_passed` / `begin_merge` / `merge` 仍可绕过 `merge-gate-check`；收紧旧转换与真实受控合并执行留待 CORE-007 切片。

### 5.6 幂等、事务与并发

- 幂等 scope：`acceptance.review:<project_id>:<actor_id>:<task_id>`；`Idempotency-Key` 必填。
- 请求规范哈希覆盖：`task_id`、`revision_id`、`revision_no`、`attempt_id`、`base_sha`、`head_sha`、`branch_name`、`verdict`、`commands`、`failure_reason`、`actor_id`。
- 同键同哈希：返回首次成功响应；不重复写 review / TaskEvent / AuditEvent。
- 同键异哈希：409 `idempotency_conflict`；零写入。
- 重放顺序：认证 → Task 存在/项目授权 → 幂等查重 → 未命中才做 Revision/Attempt/证据/返工语义校验；已存在同体响应不因当前 Revision/任务状态变化而失效。
- 事务边界：review 写入、Task CAS、TaskEvent、AuditEvent、IdempotencyKey 在同一 `session.begin()` 内提交；任一步失败整体回滚。鉴权与幂等重放可在事务前完成。
- 并发提交：唯一约束 `(task_id, revision_id, attempt_id, reviewer_actor_id)` 阻止重复验收；捕获 `IntegrityError` 时，仅当 `isinstance(exc.orig, sqlite3.IntegrityError)` 且原生错误消息精确为 `UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key` 时进入恢复：
  1. 新会话重新执行 `acceptance.create` 项目授权；
  2. 按同一 scope `acceptance.review:<project_id>:<actor_id>:<task_id>` / 同一 key 读取已有幂等行；
  3. 哈希一致返回已存响应；不一致 409 `idempotency_conflict`；
  4. 若重查同一 scope 后无对应幂等行，原样重新抛出 `IntegrityError`，不得编造成功响应。
- 若 `isinstance(exc.orig, sqlite3.IntegrityError)` 且原生错误消息精确为 `UNIQUE constraint failed: acceptance_reviews.task_id, acceptance_reviews.revision_id, acceptance_reviews.attempt_id, acceptance_reviews.reviewer_actor_id`，且无对应幂等行，一律返回 409 `duplicate_acceptance_review`，**不回放任何响应**；若存在对应幂等行，按上一条幂等回放/冲突规则处理。
- 其他无关 `IntegrityError` 直接向上抛出，绝不回放；不得用字符串宽泛匹配掩盖其他约束错误。
- Task CAS 与 review 唯一约束双重保护；任一失败均不得留下部分 review 或部分状态。

### 5.7 计划迁移 `migrations/004_xingbu_acceptance.sql`

以下仅为契约 DDL，**本批不创建该文件**；实现任务另行落盘并跑迁移校验。

```sql
CREATE TABLE acceptance_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    attempt_id TEXT NOT NULL REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    reviewer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    developer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    verdict TEXT NOT NULL,
    commands_json TEXT NOT NULL,
    failure_reason TEXT NOT NULL DEFAULT '',
    rework_round INTEGER NOT NULL,
    max_rework_rounds INTEGER NOT NULL DEFAULT 3,
    evidence_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(base_sha) = 40),
    CHECK (base_sha = lower(base_sha)),
    CHECK (length(head_sha) = 40),
    CHECK (head_sha = lower(head_sha)),
    CHECK (length(evidence_sha256) = 64),
    CHECK (rework_round >= 0),
    CHECK (max_rework_rounds BETWEEN 1 AND 5),
    CHECK (rework_round <= max_rework_rounds),
    CHECK (
        (verdict = 'passed' AND failure_reason = '')
        OR (verdict = 'failed' AND length(trim(failure_reason)) > 0)
    ),
    UNIQUE (task_id, revision_id, attempt_id, reviewer_actor_id),
    UNIQUE (project_id, reviewer_actor_id, task_id, idempotency_key)
);

CREATE INDEX idx_acceptance_reviews_task
    ON acceptance_reviews(task_id, created_at);
CREATE INDEX idx_acceptance_reviews_revision
    ON acceptance_reviews(task_id, revision_id, created_at);
CREATE INDEX idx_acceptance_reviews_project
    ON acceptance_reviews(project_id, created_at);

CREATE TRIGGER trg_acceptance_reviews_no_update
BEFORE UPDATE ON acceptance_reviews
BEGIN
    SELECT RAISE(ABORT, 'acceptance_reviews is append-only');
END;

CREATE TRIGGER trg_acceptance_reviews_no_delete
BEFORE DELETE ON acceptance_reviews
BEGIN
    SELECT RAISE(ABORT, 'acceptance_reviews is append-only');
END;
```

- 字段语义：`id` 为 `ACR-` 前缀；`reviewer_actor_id` 来自 Token；`developer_actor_id` 来自当前 Revision 创建者；`commands_json` 为已校验、已扫描的 JSON 数组；`evidence_sha256` 见 §5.4.4。
- 唯一键 1 防止同一 Attempt 被同一 reviewer 重复验收；唯一键 2 防止跨项目/跨 actor/跨任务复用幂等键。
- 触发器保证数据库层不可更新/删除；服务层不提供对应入口。
- 不修改 001–003，不新增/修改 `Task`、`TaskRevision`、`AuditEvent` 表。

### 5.8 与现有状态机的精确对齐

当前代码事实（`[实测]` `control_plane/service.py` / `models.py`）：

| 维度 | 当前值 |
|---|---|
| `Task.lifecycle_status` | `draft`、`ready`、`running`、`awaiting_test`、`testing`、`test_passed`、`test_failed`、`merge_pending`、`merged`、`build_pending`、`built`、`build_failed`、`release_pending`、`released`、`awaiting_acceptance`、`accepted`、`acceptance_rejected`、`blocked`、`cancelled` |
| `Task.execution_status` | `pending`、`running`、`succeeded`、`failed` |
| `Task.test_status` | `pending`、`running`、`passed`、`failed` |
| `Task.acceptance_status` | `pending`、`in_review`、`accepted`、`rejected` |
| `Task.merge_status` | `not_applicable`、`pending`、`merged` |
| `Task.build_status` | `not_applicable`、`pending`、`succeeded`、`failed` |
| `Task.release_status` | `not_applicable`、`pending`、`released` |
| `ExecutionAttempt.status` | `pending`、`running`、`succeeded`、`failed`、`cancelled` |
| `TASK_TRANSITIONS` | `ready`、`start_execution`、`execution_succeeded`、`execution_failed`、`start_test`、`test_passed`、`test_failed`、`begin_merge`、`merge`、`begin_build`、`build_succeeded`、`build_failed`、`begin_release`、`release`、`begin_acceptance`、`user_accepted`、`user_rejected`、`reopen`、`block`、`cancel` |
| `ATTEMPT_TRANSITIONS` | `running`（pending→running）、`succeeded`（running→succeeded）、`failed`（running→failed）、`cancelled`（pending/running→cancelled） |

S2 只使用以下既有转换语义：

- 先由 `supreme_governor`、`developer`、`tester`、`agent_service` 按现有 `TRANSITION_ROLES["start_test"]` 通过既有 transition 执行 `start_test`（`awaiting_test` → `testing`）；S2 验收 API 只应用既有 `test_passed` / `test_failed`（`testing` → 终态），不自动调用、不替代、不收窄 `start_test`。
- 失败后 `reopen`（`test_failed` → `ready`）由工部按既有端点/权限执行；S2 不自动 `reopen`。
- 预算耗尽：`blocked`；既有 `block` / `reopen` 转换表不修改，但预算不会因 `reopen` 重置。
- `begin_acceptance` / `user_accepted` / `user_rejected` 属于发布后用户验收，S2 不调用、不写 `acceptance_status`。
- 既有 `POST /tasks/{id}/transitions` 的请求/响应/幂等/审计 100% 保持；S2 仅新增 API。

### 5.9 错误码与 HTTP 状态

| HTTP | code | 触发 |
|---|---|---|
| 401 | `unauthorized` | 无有效 Token |
| 403 | `forbidden` | 提交/门禁的角色或项目成员不满足；含任务级接口跨项目/无权限；写 `auth.forbidden` |
| 403 | `self_acceptance_forbidden` | 提交验收时 reviewer 命中工部身份矩阵；写专用审计 |
| 404 | `not_found` | Task/Revision/Attempt/Review 不存在；仅非任务级 `GET /acceptance-reviews/{review_id}` 的跨项目/不存在统一用此码（任务级跨项目为 403） |
| 409 | `stale_revision` | 提交验收时 Revision 不是当前 Revision 或 revision_no 不匹配 |
| 409 | `attempt_mismatch` | 提交验收时 Attempt 不属于该 task + revision |
| 409 | `attempt_not_ready` | 提交验收时 Attempt 状态不是 `succeeded` |
| 409 | `invalid_state` | 提交验收时任务 lifecycle 不为 `testing`（含已 `blocked`），或 test/merge 状态不允许，或隔离所需模型字段异常为空 |
| 409 | `already_merged` | 提交验收时 merge_status 已为 merged |
| 409 | `rework_budget_exhausted` | 仅当任务为 `testing` 且累计失败次数 `>= max_rework_rounds`；置回 blocked 后返回此码 |
| 409 | `stale_evidence` | 提交验收的假复验规则不满足 |
| 409 | `idempotency_conflict` | 同键异体 |
| 409 | `duplicate_acceptance_review` | 命中 `acceptance_reviews` 唯一约束且无对应幂等行；不回放 |
| 409 | `version_conflict` | Task CAS 失败 |
| 409 | `conflict` | 其他数据库完整性冲突；不回放 |
| 422 | `validation_error` | 请求体字段缺失/类型错误/额外字段 |
| 422 | `invalid_sha` | SHA 不是小写全长 40 位十六进制 |
| 422 | `invalid_working_dir` | 工作目录越界/绝对路径 |
| 422 | `invalid_time_range` | 时间顺序非法 |
| 422 | `evidence_insufficient` | 命令为空/口头摘要/空泛 output_summary/退出码与 verdict 不匹配/失败原因缺失 |
| 422 | `secret_detected` | 证据命中敏感模式；不落原文 |
| 500 | `internal_error` | 未预期数据库/服务错误 |

`merge-gate-check` 的业务拒绝码（全部 HTTP 200、`allowed=false`、`reasons=[...]`）：`stale_revision`、`task_blocked`、`missing_xingbu_acceptance`、`latest_review_not_passed`、`sha_mismatch`、`self_acceptance_violation`。该接口仅 401/403/404/422 使用非 200；`POST /acceptance-reviews` 的 409 保持不变。

## 6. 验收标准

### 6.1 功能验收

- [ ] `tester` / 项目内 `tester` 可提交验收；`supreme_governor` 可按既有策略提交；其他角色 403。
- [ ] 验收者身份只来自 Token；自批矩阵命中 403 `self_acceptance_forbidden`，零 review/零任务状态变更。
- [ ] `passed` 记录写入后 Task 为 `test_passed` / `test_status=passed`；`failed` 为 `test_failed` / `test_status=failed`。
- [ ] 失败记录可通过列表/详情读取；历史失败与通过均不可更新/删除。
- [ ] 同一 Evidence 的 `evidence_sha256` 可复现；同键同体回放不新增记录。
- [ ] 返工累计按 `task_id`；第 3 次失败置 `blocked`；`reopen` / `start_test` 后第 4 次提交不写新 review 行，将任务置回 `blocked` 并返回 409 `rework_budget_exhausted`。
- [ ] 同 task+revision 的 failed 后，passed 必须新 `attempt_id` 且新 `head_sha`；否则 409 `stale_evidence`。
- [ ] 合并门禁对当前 Revision、任务状态、最新记录、SHA、执行者隔离给出结构化 allowed/denied，并按固定顺序收集全部 reasons；既有 `transition` 仍可绕过，收紧留待 CORE-007。
- [ ] `base_sha` / `head_sha` 仅接受小写全长 40 位；短 SHA/大写 422 `invalid_sha`；重复验收约束无幂等行时 409 `duplicate_acceptance_review`。
- [ ] 既有 `POST /tasks`、`transition`、Attempt/Lease 契约与阶段 1 测试不退化。

### 6.2 负向验收

- [ ] NEG-01：`developer` / `worker_service` / `agent_service` / `project_lead` 提交验收 403 并留痕。
- [ ] NEG-02：任务级接口跨项目/无权限 403 `forbidden`，任务不存在 404；仅按 review ID 直查的跨项目/不存在统一 404，不泄露。
- [ ] NEG-05：旧 Revision / 旧 Attempt 提交 409，不写入。
- [ ] NEG-07：reviewer 等于任一工部身份字段 403；`attempt.agent_id` / `revision.created_by` 异常空值 409 `invalid_state`；`lease` 缺失 409；`worker.owner_actor_id` 空值跳过、非空必查。
- [ ] NEG-08：无 review、最新非 passed、SHA 不一致、任务 blocked/failed 等门禁拒绝均为 200 `allowed=false` + 对应 reasons；不改变状态。
- [ ] NEG-09：证据含敏感模式 422 `secret_detected`；不落原文，审计仅字段/模式/次数。
- [ ] NEG-10：空命令/口头摘要/`command` 或 `output_summary` 归一化后 <8/整串为空泛词表/缺退出码/缺时间 422 `evidence_insufficient`。
- [ ] 额外：同键异体 409、重复验收 409 `duplicate_acceptance_review`、并发同键只产生一条 review、无关 IntegrityError 不回放、短/大写 SHA 422、非法时间/工作目录 422、失败原因缺失 422。

### 6.3 工程证据标准

必须形成完整链路（本切片只定义，未执行）：

```text
Task ID → TaskRevision → ExecutionAttempt / 租约 → base_sha / head_sha
→ acceptance_reviews（reviewer / verdict / commands / evidence_sha256）
→ TaskEvent / AuditEvent → merge-gate-check → 既有 begin_merge/merge（后续）
```

- 测试命令（S2 实施后）：`python -B -m pytest tests/stage1 -v`、`python -B -m pytest tests/stage2_xingbu -v`、`python scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -m unittest discover -s tests -v`、`git diff --check`。
- 证据路径（计划）：`docs/reports/stage2-s2-xingbu/`；本批不创建、不写快照。
- 审查者：Grok 独立工程复核；产品刑部自身验收（后续）；外部 Grok 不计产品刑部。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| S2 代码 PR 的合并门禁存在自指：S2 未合入前，产品刑部能力不在 `main`，而阶段 2 工程代码 PR 又要求刑部通过 | S2 可能无法按常规门禁合并 | 所有者 / 治理者 | `[待裁决]`：是否以一次性 bootstrap 特批（S2 自验收 + Grok 工程复核 + 所有者批准）合并首个刑部能力；本契约不自行豁免 |
| S1 `b9246d0` 未合入 `main`，S2 基线不含 S1 代码与 `tests/stage2/` | S1/S2 合并顺序、测试目录与集成回归存在冲突 | 规划师/千巡 | `[待裁决]`：明确 S1、S2 合并顺序；S2 使用独立 `tests/stage2_xingbu/`，不假设 S1 已存在 |
| SQLite 单写者与并发验收 | 高并发下可能锁等待/冲突 | 开发/复核 | 使用事务、唯一键、CAS、`busy_timeout`；并发测试覆盖；跨物理机另阶段 |
| 敏感模式误报/漏报 | 误拒合法输出或漏掉新凭据格式 | 开发/安全复核 | 复用现有模式并在实现任务中列明扩展；误报需可审计的人工复核路径（后续） |
| 只做账本侧合并门禁，未接真实 Git/CI | 不能证明真实 `main` 未被绕过 | 规划/所有者 | `[需开发]` CORE-007 后续；本切片不宣称真实合并保护 |
| 既有 `transition` 可绕过 `merge-gate-check` | 门禁不是强制合并保护，旧路径仍可未过门禁直接 `test_passed` / `begin_merge` / `merge` | 规划/所有者 | `[需开发]` CORE-007 收紧旧转换与真实受控合并；S2 只提供账本侧独立判定 |
| 返工上限固定 3 次，产品策略可能不同 | 过早 blocked 或预算过宽 | 所有者/规划 | 默认 3；变更需正式 TaskRevision/M3 裁决，不由客户端覆盖 |
| `tester` 角色/项目成员是否足够表达刑部 | 可能出现 tester 同时是工部成员的组织冲突 | 组织/治理 | 沿用现有角色；若需新角色，升 M3；本切片不新增枚举 |
| 证据只入 JSON、不归档原始日志 | 审计追溯依赖摘要与哈希 | 开发/复核 | `[需开发]` 证据文件归档另立切片；本切片先保证结构化不可变 |
| HTTP/ASGI 测试可能被执行环境拒绝 | 契约无法在本会话完成 HTTP 实测 | 开发 | `[待验证]`；服务层/静态测试优先，报告如实标注未实测 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅 `docs/plans/stage2-s2-xingbu-acceptance-sub-prd.md` 与任务计划；无业务代码、无迁移文件 |
| 测试与结果 | 未编写、未执行 S2 测试；S2-01 仅契约 |
| 合并链接 / SHA | 无；未提交、未推送、未开 PR |
| 未完成项 | 迁移 004、模型、服务、API、测试、Grok 复核、产品刑部自身验收 |
| 阻塞原因 | S2-01 待准入；产品刑部 bootstrap 门禁 `[待裁决]` |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S2 编码前契约（CORE-008、证据不可变、隔离、返工、合并门禁） | `[待准入]`；不写代码/迁移 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按 S2-01 首轮复审 6+4 口径返工：旧转换边界、`start_test` 四身份、40 位 SHA、幂等/重复约束、门禁 200 全量 reasons、预算封口、空值/词表/哈希/准入拆分 | 待第 2 轮复审 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 按第 2 轮复审 3 项返工：任务级跨项目统一 403、`command`/`output_summary` 同口头摘要规则、`invalid_state`/`rework_budget_exhausted` 无斜杠唯一语义与幂等兜底 | 待第 3 轮终审 |

## 10. 准入检查（编码前）

- [ ] 能追溯到有效 CORE-008 与正式变更
- [ ] Master PRD 版本正确，未使用过期基线
- [ ] 权限、项目隔离、预算与资源边界已确认
- [ ] 非目标明确，未自行扩大产品范围
- [ ] 正常、失败、异常路径均有可执行验收
- [ ] 工程证据链可采集
- [ ] 与生效 Master PRD 无硬约束冲突；如有冲突已提交裁决

### 10.1 PR 合并前门禁（不阻塞本地编码准入）

- [ ] S2 自身代码 PR 的 bootstrap 合并门禁已由所有者/M3 裁决（该条不属于本地编码准入）。
- [ ] S1/S2 合并顺序与测试目录集成已裁决。

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S2-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | S2 bootstrap 合并门禁待裁决 | 2026-11-23 |