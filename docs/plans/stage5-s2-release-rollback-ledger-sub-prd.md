# 阶段 5 S2 子 PRD：构建/发布/回滚控制面 R0–R3 与三端兼容追踪

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-010（主）；CORE-007 / CORE-009 / CORE-015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 基线 | 本地 `feat/stage5-s1-bug-lifecycle-ledger` `e523c34b8206ceb11a29f2a036e74f6938a923fc`（ST5-S1 本地提交，未合入 `main`）；分支 `feat/stage5-s2-release-rollback-ledger` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–5 S1 的证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。S1 契约见 [ST5-S1 子 PRD](stage5-s1-bug-lifecycle-ledger-sub-prd.md)。

> **v0.2 返工说明**：按 Grok 3 项硬性意见，① `test_multimodule_ci.py` 改为 011 的同时新增 1 行显式断言保留 `010_bug_lifecycle_ledger` 字面量（`stage5_bug_lifecycle/test_bug_migrations.py:59` 继续成立）；`:51` 保留 009、`:52` 改 `== 11`，并在其后新增 1 行显式断言；同步总数 31 行（29 改 + 2 新增，另一新增为 daemon 433 的 010 断言）。② 所有审计写入统一为真实表 `audit_events`。③ 回滚同一 CAS 事务同时更新 `active_build_id` 与 `active_deployment_id`（后者取目标构建在该环境 `ORDER BY deployed_at DESC, id DESC LIMIT 1` 的既有 deployment）；R3 `403 r3_requires_governor` 属鉴权阶段，在幂等回放之前判定；审批 409 在幂等回放与 422 之后。

> **v0.3 返工说明**：唯一修正 S4 新增断言的写法——`test_mig03_existing_assertions_track_new_schema()` 是无夹具的纯源码扫描函数；新第 53 行必须在文件文本循环中写 `assert "010_bug_lifecycle_ledger" in text, path`（与保留 009 的断言同构），**不得查询数据库版本表、不得引入 `db_url` 或改函数签名**。该行既验证被扫描的 6 个既有文件均保留 010 字面量，也在 `test_multimodule_ci.py` 源码中自然保留 010 以满足 `test_bug_migrations.py:59`；daemon 第 433 行仍保留查询版本表（其函数本就有 `db_url`）。总行数仍为 31（29 改 + 2 新增）。

## 1. 目标与真实问题

### 1.1 Master PRD 原文要点（只读提取，`Plan/` 未改）

- CORE-010「构建发布回滚」：`R0-R3 分级，构建版本、签名/哈希/环境与回滚记录`、`未经授权不发布高风险/生产版本`。
- §7.3 R0–R3：`R0 本地开发构建/允许自动化执行`；`R1 内部测试 APK/测试环境/必要验收后自动`；`R2 预授权低风险正式补丁/独立审查与发布检查通过后可自动`；`R3 重大功能、核心架构、高风险正式发布/现任合法最高治理者审批`。
- 阶段 5 退出条件：`Bug 自动派单、版本构建/发布、真实复测与回滚、三端兼容追踪`；`报告 Bug 到目标可测试环境复测，版本分发与结案不混淆`。
- §7.5 证据链：`Task ID → TaskRevision → 执行实例与租约 → Git 基线 SHA → 变更 Commit/PR → 独立测试/CI → 合并结果 →（如适用）构建哈希/版本与分发环境 →（如适用）复测/关闭`。

### 1.2 当前真实问题

- 控制面已有 Task/Revision/Attempt/交付/审查/合并账本与 ST5-S1 Bug 闭环，但没有构建产物、签名/哈希、R0–R3 发布审批、目标环境生效指针与受控回滚账本。
- 版本分发与 Bug 结案没有强制分离：发布动作可能被误当作 Bug 修复完成，或 Bug 关闭被误当作版本已分发。
- 三端兼容状态没有独立账本，容易把“文档声明”误当“真机构建”。

### 1.3 期望结果

- `release_builds → verify/revoke → R0–R3 审批（R3）→ release_deployments → environment_active_releases → release_rollbacks` 全链在本地控制面闭环，可审计、可幂等、可负向验证。
- 版本分发只改变发布账本与目标环境指针，绝不自动关闭/改写 `bug_cases`；复测可通过只读接口核对目标环境当前生效版本。
- `migrations/001`–`010` 零改动，既有 230 项回执不被重写。

## 2. 范围与非目标

### 2.1 本次范围

1. 新增 `migrations/011_release_rollback_ledger.sql`（6 表与触发器）。
2. 新增构建/发布/回滚内核、服务与 12 个 HTTP 端点、7 个动作键。
3. 新增 `tests/stage5_release_rollback/` 覆盖 REL/NEG-REL/MIG-REL/REG-REL。
4. 同步既有迁移断言 `10 → 11` / 追加 `011_release_rollback_ledger`（精确清单见 §6）。

### 2.2 明确非目标

- 不接真实外部 CI/CD 构建机、真实 KMS 签名、真实服务器部署、真实通知/Webhook。
- 不做 Android 真机/SDK/Gradle/AVD 构建；`platform_compat_json` 只是账本声明与状态追踪，不伪造真机构建。
- 不做付费模型调用；阶段 5 所有者主观产品体验不在本切片。
- 不新增角色枚举（`ACTOR_TYPES` 仅 5 个真实值）；不改既有路由/动作键语义。
- 不通过发布/回滚写入 `bug_cases`、`bug_reports`、`bug_retest_records`。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/011_release_rollback_ledger.sql` | 新增（唯一迁移） |
| `control_plane/release.py`（建议新增） | 构建/发布/回滚内核 |
| `control_plane/models.py` / `schemas.py` / `service.py` / `api.py` | 新增模型/请求/动作键/端点 |
| `tests/stage5_release_rollback/` | 新增测试包 |
| `migrations/001`–`010`、既有测试（除 §6 断言行） | **零改动** |

## 3. 继承约束与真实角色核对

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限 | `ACTOR_TYPES = {supreme_governor, developer, tester, agent_service, worker_service}`；动作键 `ACTION_ROLES` | 新增 7 动作键，不新增角色枚举 |
| 账本不可变 | 既有 append-only 表禁止 ALTER/重建 | 只新增 011；审批/部署/回滚/构建事件 append-only |
| 合并语义 | `merge_records` 已有 `project_id/task_id/delivery_id/merge_sha/merged_by` | 构建可选 `merge_record_id`，必须同项目且存在 |
| Bug 闭环 | ST5-S1 `bug_cases`/`bug_retest_records`、`retest_round==fix_round` | 发布/回滚绝不写 Bug 表；只读 active release 供复测核对 |
| 迁移纪律 | 动态断言与硬编码断言行 | 仅新增 011；§6 精确同步 31 行（29 改 + 2 新增） |
| 诚实证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]` |

### 3.1 现状核对（基线 `e523c34` 实测）

- `service.py:61-66`：`SUPREME/DEVELOPER/TESTER/AGENT/WORKER` 与 `ACTOR_TYPES` 仅 5 个；`PROJECT_ROLE_VALUES` 由 `PROJECT_ROLE_CAP` 生成。
- `merge_records`（`006`）：append-only，含 `project_id/task_id/revision_id/delivery_id/merge_level/merge_sha/merged_by` 等；`merge_sha` 40 位小写。
- `bug_cases`（`010`）：可变 `version` CAS；`bug_reports`/`bug_retest_records` append-only。
- 既有迁移断言现状见 §6；新增 011 后不得替换 `009`/`010`，只能追加。

### 3.2 概念角色映射（禁新增枚举）

| 契约术语 | 真实枚举 | 处理 |
|---|---|---|
| `supreme_governor` | `supreme_governor` | R3 审批/发布/回滚唯一合法执行者；可执行全部 release 动作 |
| `agent_service` | `agent_service` | 构建登记/验证、R0–R2 发布与回滚（不得 R3） |
| `developer` / `tester` | 同名 | 只读 release；无构建/发布/回滚写权限 |
| `worker_service` | `worker_service` | 只读 release；无写权限 |
| `restricted_tester` / `reviewer` / `observer` | **无独立枚举** | `[需开发]`；本切片不新增，复用 tester/只读 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `merge_records` 可作构建关联 | `[实测]`：`006` 表结构与 append-only | 构建可选关联；提供时必须同项目 |
| SQLite partial unique / JSON 字段可用 | `[实测]`：ST5-S1 `010` 已使用 partial index | 011 沿用；JSON 由服务层校验 |
| 既有 230 项回执 | `[文档依据·未实测]`：ST5-S1 检查点 | 编码后全量复跑并如实记录 |
| 发布与 Bug 结案可分离 | 契约要求 | 测试断言部署/回滚前后 `bug_cases` 计数与版本不变 |
| R3 审批可绑定构建/哈希/环境 | 契约要求 | 审批 append-only，换任一字段即 stale/missing |

## 5. 功能设计

### 5.1 `migrations/011_release_rollback_ledger.sql`

**`release_builds`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `version_tag` | 项目内唯一 |
| `git_commit_sha` | 40 位小写 hex |
| `merge_record_id?` | 可空，`REFERENCES merge_records(id)` |
| `artifact_uri` / `artifact_sha256` | 产物引用 / 64 位小写 hex |
| `signature_ref` / `signature_status` | 签名引用 / `unverified`/`verified`/`revoked` |
| `platform_compat_json` | 三端兼容声明（`web`/`desktop`/`mobile`） |
| `status` | `created`/`verified`/`failed`/`revoked` |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, version_tag)
CHECK (length(git_commit_sha)=40 AND git_commit_sha=lower(git_commit_sha))
CHECK (length(artifact_sha256)=64 AND artifact_sha256=lower(artifact_sha256))
CHECK (signature_status IN ('unverified','verified','revoked'))
CHECK (status IN ('created','verified','failed','revoked'))
CHECK (length(trim(artifact_uri)) > 0)
```

**`release_build_events`**（append-only）：`id/project_id/build_id/event_type/from_status/to_status/actor_id/created_at`；记录 `created/verified/failed/revoked` 转换。

**`release_approvals`**（append-only，仅 R3）：

| 列 | 说明 |
|---|---|
| `id/project_id/build_id` | 主键与绑定 |
| `artifact_sha256/target_env/release_level` | 审批绑定（R3） |
| `approved_by/approval_ref/created_at` | 审批人（必须 governor）与引用 |

```text
UNIQUE (project_id, build_id, artifact_sha256, target_env, release_level)
CHECK (release_level = 'R3')
CHECK (length(artifact_sha256)=64 AND length(trim(approval_ref)) > 0)
```

**`release_deployments`**（append-only）：`id/project_id/build_id/target_env/release_level/artifact_sha256/previous_build_id?/deployed_by/deployment_ref/idempotency_key/deployed_at`；`UNIQUE(project_id, deployed_by, idempotency_key)`；回滚选择目标 deployment 时使用 `ORDER BY deployed_at DESC, id DESC LIMIT 1`。

**`release_rollbacks`**（append-only）：`id/project_id/target_env/from_build_id/target_build_id/rollback_reason/rolled_back_by/rollback_ref/idempotency_key/created_at`。

```text
CHECK (from_build_id != target_build_id)
CHECK (length(trim(rollback_reason)) > 0)
UNIQUE (project_id, rolled_back_by, idempotency_key)
```

**`environment_active_releases`**（可变指针）：`id/project_id/target_env/active_build_id/active_deployment_id/updated_at/version`。

```text
UNIQUE (project_id, target_env)
CHECK (length(trim(target_env)) > 0)
```

**双指针不变量**：`active_build_id` 与 `active_deployment_id` 必须始终指向同一次成功发布；发布与回滚的同一笔 CAS 事务同时更新两列，绝不允许只改 `active_build_id`。

**触发器**：`release_build_events`、`release_approvals`、`release_deployments`、`release_rollbacks` 均加 `BEFORE UPDATE/DELETE → RAISE(ABORT)`；`release_builds` 与 `environment_active_releases` 为可变表，不加 append-only 触发器。

### 5.2 构建与三端兼容

- `version_tag` 项目内唯一；`merge_record_id` 若提供必须属于同项目且存在（否则 `merge_record_mismatch`）。
- `platform_compat_json` 必须为对象，至少含 `web`/`desktop`/`mobile` 三键；每键 `{status: unknown|not_verified|verified|not_applicable, note?: string}`；非法 → `platform_compat_invalid` 422。该字段只记录声明/状态，不声称真实构建。
- 状态机：
  - create → `created`；
  - verify：`created → verified`（要求 `signature_status == verified`）或 `created → failed`；其他状态 → `build_status_invalid` 409；
  - revoke：`created/verified/failed → revoked`，同时 `signature_status='revoked'` 与 `status='revoked'`；`revoked` 为终态，再次 revoke → `build_revoked` 409；
  - 所有转换同事务写 `release_build_events` + `audit_events`，`release_builds.version += 1` CAS。
- **发布准入统一规则**：R0–R3 任一级别都必须 `status == "verified"` 且 `signature_status == "verified"`；`revoked`/`failed`/`created` 一律 `release_build_not_verified` 或 `signature_not_verified` 409。R0 不豁免签名验证。

### 5.3 R0–R3 分级与环境映射

| 级别 | `target_env` | 允许发布角色 | 额外审批 |
|---|---|---|---|
| R0 | `dev` | `supreme_governor` / `agent_service` | 无 |
| R1 | `staging` | `supreme_governor` / `agent_service` | 无 |
| R2 | `preprod` | `supreme_governor` / `agent_service` | 无（沿用独立审查/合并证据） |
| R3 | `production` | **仅 `supreme_governor`** | 必须存在匹配 `release_approvals` |

- 请求必须同时给出 `release_level` 与 `target_env`；映射不符 → `target_env_mismatch` 409。
- R3 审批匹配键：`project_id + build_id + artifact_sha256 + target_env + release_level='R3'`。
  - 无任何 R3 审批（项目+环境）→ `r3_approval_missing` 409；
  - 存在审批但 build/hash/env 不匹配 → `r3_approval_stale` 409；
  - 非 governor 执行 R3 发布或回滚 → `r3_requires_governor` 403；该判定属鉴权阶段，必须在幂等回放之前；审批 `missing/stale` 为业务 409，保留在幂等回放与缺键 422 之后。
- R3 审批只能由 `supreme_governor` 创建，且要求构建已 `verified` + `signature_status=verified`；重复元组 → `duplicate_r3_approval` 409。
- **版本分发与 Bug 结案分离**：部署/回滚只写 release 表、active 指针与审计；**绝不写 `bug_cases`/`bug_reports`/`bug_retest_records`**。提供只读 active release 查询，使 Bug 复测可核对目标环境当前 `build_id`/`version_tag`/`artifact_sha256`。

### 5.4 发布执行与生效指针

- 前置：项目存在；构建同项目、`verified` + `signature verified`、非 `revoked`；R3 审批匹配；执行人权限符合 §5.3。
- 同一写锁/事务：
  1. 读取当前 active 指针（`previous_build_id` 快照）；
  2. 写 append-only `release_deployments`；
  3. 无指针 → 插入 `environment_active_releases(active_build_id=build_id, active_deployment_id=deployment.id, version=1)`；有指针 → `UPDATE ... WHERE version=?` **同时设置 `active_build_id` 与 `active_deployment_id`**，`version += 1`，冲突 `stale_version` 409；
  4. 写 `audit_events`（`release.deployed`）。
- 任一步失败整笔回滚；不得出现“部署行已写但指针未切换”。
- 幂等：同键同体回放；同键异体 `idempotency_conflict` 409；缺键 422。

### 5.5 受控回滚与再次前滚

- 前置：
  1. 目标环境已有 active 指针，否则 `active_release_missing` 409；
  2. `target_build_id` 属同项目、`verified` + `signature verified`、非 `revoked`；
  3. `target_build_id != active_build_id`，否则 `rollback_same_build` 409；
  4. `target_build_id` **必须曾在该 `target_env` 成功发布过**（`release_deployments` 存在匹配行），否则 `rollback_target_invalid` 409；
  5. R3 回滚仅 `supreme_governor`（否则 `r3_requires_governor` 403，属鉴权阶段，在幂等回放前判定）；R0–R2 允许 `supreme_governor`/`agent_service`。
- 同一写锁/事务：写 `release_rollbacks`；查询目标构建在该环境最近一次成功 deployment（`ORDER BY deployed_at DESC, id DESC LIMIT 1`）；`UPDATE` active 指针**同时设置 `active_build_id=target_build_id` 与 `active_deployment_id=该 deployment.id`**，`version += 1` CAS；写 `audit_events`（`release.rolled_back`）；不修改旧 deployment/rollback 行。
- 回滚后可通过正常 deploy 再次前滚到原构建；每次均为新的 append-only 记录。

### 5.6 API 端点、动作键与写端纪律

| # | 方法/路径 | 动作键 | 幂等 |
|---|---|---|---|
| 1 | `POST /projects/{project_id}/release-builds` | `release.build.create` | 必须 |
| 2 | `GET /projects/{project_id}/release-builds` | `release.read` | 否 |
| 3 | `GET /release-builds/{build_id}` | `release.read` | 否 |
| 4 | `POST /release-builds/{build_id}/verify` | `release.build.verify` | 必须 |
| 5 | `POST /release-builds/{build_id}/revoke` | `release.build.revoke` | 必须 |
| 6 | `POST /projects/{project_id}/release-approvals` | `release.approval.create` | 必须 |
| 7 | `GET /release-builds/{build_id}/release-approvals` | `release.read` | 否 |
| 8 | `POST /projects/{project_id}/release-deployments` | `release.deploy` | 必须 |
| 9 | `GET /projects/{project_id}/release-deployments` | `release.read` | 否 |
| 10 | `GET /projects/{project_id}/environment-active-release` | `release.read` | 否 |
| 11 | `POST /projects/{project_id}/release-rollbacks` | `release.rollback` | 必须 |
| 12 | `GET /projects/{project_id}/release-rollbacks` | `release.read` | 否 |

动作键权限：

```text
release.build.create   {SUPREME, AGENT}
release.build.verify   {SUPREME, AGENT}
release.build.revoke   {SUPREME}
release.approval.create {SUPREME}
release.deploy         {SUPREME, AGENT}
release.rollback       {SUPREME, AGENT}
release.read           {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
```

- 写端顺序：`404 → 403（含 R3 非 governor 的 r3_requires_governor）→ 幂等回放 → 缺键 422 → 业务 409（含 R3 审批 missing/stale）`；写锁在鉴权之后；持锁后不调 `_deny`/`_record_rejection`；R3 治理者判定在幂等回放前完成，审批校验在 422 之后，失败整笔回滚。
- 请求模型（`extra="forbid"`）：
  - `ReleaseBuildCreate`：version_tag、git_commit_sha、merge_record_id?、artifact_uri、artifact_sha256、signature_ref、signature_status、platform_compat。
  - `BuildVerifyCreate`：outcome `verified|failed`、signature_ref?。
  - `BuildRevokeCreate`：reason（≥8）。
  - `ReleaseApprovalCreate`：build_id、artifact_sha256、target_env（固定 `production`）、approval_ref。
  - `ReleaseDeployCreate`：build_id、target_env、release_level、deployment_ref。
  - `ReleaseRollbackCreate`：target_build_id、target_env、rollback_reason（≥8）、rollback_ref。

### 5.7 新增错误码

| 错误码 | HTTP | 场景 |
|---|---|---|
| `release_build_not_verified` | 409 | 构建非 `verified` |
| `signature_not_verified` | 409 | 签名非 `verified` |
| `release_build_revoked` | 409 | 发布/回滚至 `revoked` 构建 |
| `build_status_invalid` | 409 | 非法状态转换/已 `revoked` 再撤销 |
| `version_tag_conflict` | 409 | 项目内版本标签重复 |
| `merge_record_mismatch` | 409 | merge_record 不属于同项目/不存在 |
| `platform_compat_invalid` | 422 | 三端声明结构非法 |
| `invalid_release_level` / `target_env_mismatch` | 422/409 | 级别非法/环境与级别不匹配 |
| `r3_approval_missing` / `r3_approval_stale` | 409 | 缺审批/审批不匹配 |
| `r3_requires_governor` | 403 | 非 governor 执行 R3 发布或回滚 |
| `duplicate_r3_approval` | 409 | 重复审批元组 |
| `active_release_missing` | 409 | 环境无生效发布 |
| `rollback_same_build` | 409 | 回滚到当前构建 |
| `rollback_target_invalid` | 409 | 目标构建未在该环境发布过 |
| `stale_version` | 409 | 指针/构建 CAS 失败 |
| `idempotency_conflict` / `validation_error` | 409/422 | 既有 |

## 6. 既有迁移断言逐行清单（基线 `e523c34` 实测，`10 → 11`）

**同步口径（31 行：29 行修改 + 2 行新增）**：完整列表必须保留 `001`–`010` 并在末尾追加 `011_release_rollback_ledger`；迁移数与 schema 改 11/011；`009`/`010` 字面量不得丢失；`test_multimodule_ci.py` 在 `:52` 之后新增 1 行纯源码扫描断言（`assert "010_bug_lifecycle_ledger" in text, path`），`:51` 保留 009、`:52` 改 `== 11`。

| 文件 | 行号与改法 |
|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | 11（`==11`）、12（011 schema）、14（`stems[-1]` 011）、51（保留 009）、52（`== 11`）、**新增 53**（在 `test_mig03` 文件文本循环中 `assert "010_bug_lifecycle_ledger" in text, path`；纯源码扫描，不改函数签名、不引入 `db_url`） |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | 10（`==11`）、11（011 schema）、35（`[:10]`）、36（`len==10`）、39（checksums 含 010 与 011）、55（`== 11`）、60（`== 11`）；53/59 保留 010 |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 23（010 后追加 011）、25（`==11`）、26（011 schema）、311（`==11`） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 27（010 后追加 011）、29（`==11`）、30（011 schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 430（`==11`）、431（011 schema）、**新增 433**（查询 `schema_migrations.version` 断言 010 仍在）；432 保留 009 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | 131（`==11`）、143（010 后追加 011）、145（011 schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 420（010 后追加 011）、422（`==11`）、423（011 schema） |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 845（010 后追加 011）、847（`==11`）、848（011 schema） |

**动态读取文件（不得硬编码修改）**：`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`。

**说明**：`test_multimodule_ci.py:33-37` 的 `[:8]` 与 009 checksum 断言在新增 011 后仍成立；`test_mig03` 不得因“把 010 替换成 011”而丢失 010 字面量。

## 7. 验收标准

### 7.1 正常链路

- [ ] REL-01：创建 `release_builds`（项目内版本唯一）；非法/缺失 merge_record → 409；三端 JSON 非法 → 422。
- [ ] REL-02：verify `created→verified`（签名 verified）；fail 路径；revoke 终态不可逆；事件/审计齐全。
- [ ] REL-03：R0 dev 发布成功，active 指针写入；`previous_build_id` 正确。
- [ ] REL-04：R1 staging 发布成功，**Bug 表计数/版本零变化**；active release 查询可核对版本与 artifact。
- [ ] REL-05：R2 preprod 发布成功；换构建再次发布时 `previous_build_id` 为旧构建。
- [ ] REL-06：R3 production 需 governor 审批 + governor 执行；成功后 active 指针与 deployment 一致。
- [ ] REL-07：R3 无审批 `missing`；换 build/hash/env `stale`；非 governor `r3_requires_governor`。
- [ ] REL-08：R1/R3 受控回滚成功（目标构建曾在该环境发布）；同构建 `rollback_same_build`；再前滚成功。
- [ ] REL-09：三端兼容追踪查询返回 web/desktop/mobile 状态；仅账本声明。
- [ ] REL-10：部署/回滚前后 `bug_cases`/`bug_retest_records` 行数与 version 完全一致。

### 7.2 负向与迁移

- [ ] NEG-REL-01：developer/tester/worker 构建/发布/回滚 → 403；agent 执行 R3 → 403。
- [ ] NEG-REL-02：`revoked`/`failed`/`created` 构建发布或回滚 → 409；revoke 后不可再发布。
- [ ] NEG-REL-03：同键异体 409 `idempotency_conflict`；缺键 422。
- [ ] NEG-REL-04：跨项目 build/deployment/active release → 404；越权 403。
- [ ] NEG-REL-05：并发指针 CAS → `stale_version`；append-only 表 UPDATE/DELETE 触发 `RAISE(ABORT)`。
- [ ] MIG-REL-01：011 在临时 SQLite 应用；6 表/触发器存在；`migrations=11`、schema 011。
- [ ] MIG-REL-02：`001`–`010` 文件 SHA 与 checksum 零变化。
- [ ] MIG-REL-03：§6 的 31 行（29 改 + 2 新增）同步后全绿；009/010 字面量保留；动态文件不改。
- [ ] REG-REL-01：既有 230 项零退化。

## 8. 风险与未决

| 风险 / 未决 | 影响 | 责任方 | 处理 |
|---|---|---|---|
| R0 是否豁免签名 | 规则歧义 | 哦鲸鲸 | 写死 R0–R3 统一要求 verified+签名 verified |
| R3 审批换头/换哈希 | 绕过高风险审批 | 哦鲸鲸 | 审批绑定 build/hash/env；stale/missing 409 |
| 回滚目标未发布过 | 回滚到不可用构建 | 哦鲸鲸 | 要求目标构建曾在该环境成功发布 |
| 发布误关 Bug | 结案语义混淆 | 哦鲸鲸 | 发布/回滚零写 Bug 表 + 计数断言 |
| 真机构建/签名缺失 | 不能宣称真实产物 | 团队 | 只做账本，标 `[需开发]` |
| 迁移断言行漂移 | 既有回归失败 | 哦鲸鲸 | §6 逐行核对，编码后全量回执 |

## 9. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST5-S2-01）；代码/迁移/测试 ST5-S2-02 起 |
| 测试与结果 | 本批未跑 pytest；仅 `verify_stage0`/`diff --check` |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 011 迁移、内核、12 端点、测试套件、Grok 复核与产品刑部验收 |
| 阻塞原因 | 待 ST5-S2-01 契约准入 |

## 10. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：Master R0–R3 原文、011 六表、构建/签名/三端、R0–R3 审批与环境、受控回滚、12 端点、迁移断言清单与边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 3 项返工：S4 测试新增 010 字面量断言（总数 31：29 改+2 新增）；审计表统一为 audit_events；回滚同笔 CAS 双指针切换（active_deployment_id 取目标构建最近 deployment），R3 403 在幂等前判定 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：S4 第 53 行改为纯源码扫描 `assert "010_bug_lifecycle_ledger" in text, path`，不改 test_mig03 签名、不引入 db_url/查询；daemon 433 保留查 schema_migrations；总行数仍 31 | 待三次准入；不改变现有实现 |

## 11. 准入检查（编码前）

- [x] 能追溯到 CORE-010 与阶段 5 退出条件
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变、发布与 Bug 结案分离已确认
- [x] 非目标明确（不做真实 CI/KMS/部署/Android/通知/付费）
- [x] 正常、失败、回滚、负向与迁移兼容均有可执行验收
- [ ] Grok 对契约与 §6 行号复核确认

## 12. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST5-S2-01 评审 | — |
| 治理批准（如需要） | 所有者 | R3 审批权保留 governor | — |
