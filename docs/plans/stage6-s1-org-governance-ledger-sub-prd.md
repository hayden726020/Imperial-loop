# 阶段 6 S1 子 PRD：组织/部门编制、Agent 认证与账号池/额度策略治理扩展

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.2（按 Grok 4 项硬性意见返工；待二次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-004（主）；CORE-006 / CORE-014（主）；CORE-003（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 基线 | 本地 `feat/stage5-s2-release-rollback-ledger` `c808b46622d48f5677aec5033b98d715838fd4bf`（ST5-S2 本地提交，未合入 `main`）；分支 `feat/stage6-s1-org-governance-ledger` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–5 的证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **本批边界**：只新增本子 PRD 与配套任务计划两份规划文档。不写代码、SQL 迁移、测试；不改任何既有文件与 `Plan/` DOCX；不跑 pytest；不提交、不推送。所有源码行号为基线 `c808b46` 的只读核对结果。

> **v0.2 返工说明**：按 Grok 4 项硬性意见修订：① 迁移断言行数总账修正为 **30 处修改 + 12 处新增 = 42 行（另加 1 行函数名）**；`test_migrations.py:43` 保留 011 仍不计入修改。② `department_cap_exceeded` 的硬拦截仅发生在认证入岗写接口（`pending → certified` 与 `suspended → certified`，409）；在 `evaluate-dispatch` 中若事后调低编制导致 `certified_count > max_active_agents`，对已认证 roster 只进 `warnings`、**绝不进 `reasons`**，不得使已认证 roster 变为 `allowed=false`。③ 统一跨项目口径：路径级跨项目访问一律 `_member_or_404` → `404 not_found`（`supreme_governor` 除外）；本项成员在 `evaluate-dispatch` 请求体传入他项 `agent_roster_id`/`account_entry_id` 时返回 HTTP `200` + `allowed=false` + `agent_roster_missing`/`account_entry_missing`，不返回 404。④ 认证入岗事务在核验 `COUNT(certified) < max_active_agents` 后，必须在同一事务对目标 `org_departments` 行执行 `version` CAS，同时 CAS `org_agent_rosters.version`；`rowcount != 1` → `409 stale_version` 整笔回滚，确保并发认证在部门行严格互斥、绝不超编。

## 1. 目标与真实问题

### 1.1 Master PRD 原文要点（只读提取，`Plan/` 未改）

- CORE-004「Agent 组织与部门」：`内阁、军机处、六部及监督机构按职责运作`；`身份/实例分离，部门自治不越权限`。
- CORE-006「执行器与模型调度」：`CLI 优先/API 补充、D1-D4 模型档位与授权准入`；`资源上限生效，不因断电冲击控制面`。
- CORE-014「账号池与额度治理」：`订阅/API 分账、所有者授权、额度/策略透明`。
- §5.1：`Agent 岗位身份由吏部维护；执行器/模型/Worker 与执行实例另行记录；并发实例不共享未经授权的数据`。
- 部门职责表：吏部 `Agent 身份、岗位、T1-T4 能力、限额自治人事`；户部 `账号池、额度预算、难度档位准入`；兵部 `Worker、执行实例、租约、资源与恢复`，`仅从户部合法候选中调度`；理藩院 `授权外部工具、Computer Use 与凭据接入`，`不是无限制管理员；最小权限`。
- §6.2：`D（难度）与 P（优先级）、M（合并）、R（发布）、Bug 风险及吏部 T1–T4 能力等级相互独立`；`户部维护可用账号、档位与额度策略，兵部只能在候选交集中调度`。
- §12 阶段 6「组织/资源治理扩展」：`军机处、吏部、户部、兵部、理藩院的规划、编制/认证、账号与接入能力增强`；退出条件 `各部门对应 CORE 关键场景可验，授权与资源策略有效`。

### 1.2 当前真实问题

- 控制面已有 `execution_channels`（渠道/额度快照）与准入决策，但没有“项目级部门编制”“Agent 岗位认证”“账号池接入审批”“额度策略与消耗账本”四层治理台账。
- 现有 `execution_channels` 只记录项目级渠道与 `quota_status`，无法表达“某部门允许哪些模型档位”“某 Agent 是否通过认证”“某个订阅/API 账号是否经所有者批准”。
- 缺少确定性的调度前治理评估：调度器无法在不接真实供应商的前提下，原子回答“该部门 + 该 Agent + 该账号 + 该档位 + 该预估消耗是否允许”。

### 1.3 期望结果

- `org_departments → org_agent_rosters → org_certification_events` 与 `account_pool_entries → quota_policies → quota_usage_ledger` 两组链路在本地控制面可审计、可幂等、可负向验证。
- 提供只读确定性的 `evaluate-dispatch` 评估：输出 `allowed`、`warnings`、`reasons`，未配置阶段 6 策略的存量项目零新增拒绝。
- 全程零真实供应商调用、零明文密钥；`migrations/001`–`011` 零改动；既有 250 项回执不被重写。

## 2. 范围与非目标

### 2.1 本次范围

1. 新增 `migrations/012_org_governance_ledger.sql`（6 表、append-only 触发器、partial unique index、`version` CAS）。
2. 新增组织治理内核（建议 `control_plane/org_governance.py`）、模型、请求模型、动作键与 HTTP 端点。
3. 新增 `tests/stage6_org_governance/`，覆盖 `ORG` / `NEG-ORG` / `MIG-ORG` / `REG-ORG`。
4. 同步既有迁移断言 `11 → 12` / 追加 `012_org_governance_ledger`（精确清单见 §6）。

### 2.2 明确非目标

- 不接真实供应商账号、API/CLI、订阅登录态；不发起任何付费模型调用；不绕过服务许可。
- 不存储、不日志、不回显任何明文密钥、Token、Cookie 或密码；只存脱敏句柄。
- 不做真实额度探测、真实计费对账、真实账号池轮换；真实供应商能力标 `[需开发]`/`[待验证]`。
- 不新增角色枚举（`ACTOR_TYPES` 仅 5 个真实值）；不改既有动作键语义与既有路由。
- 不改 `execution_channels` 既有语义；本切片不替换 `admission_decisions`，只在调度前增加可选的治理评估。
- 不做阶段 5 主观产品体验、阶段 6 组织全量（军机处规划、编制自治人事全链）。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/012_org_governance_ledger.sql` | 新增（唯一迁移） |
| `control_plane/org_governance.py`（建议新增） | 部门/认证/账号池/额度内核 |
| `control_plane/models.py` / `schemas.py` / `service.py` / `api.py` | 新增模型/请求/动作键/端点 |
| `tests/stage6_org_governance/` | 新增测试包 |
| `migrations/001`–`011`、既有测试（除 §6 断言行） | **零改动** |

## 3. 继承约束与真实角色核对

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限 | `service.py:61-66`：`SUPREME=supreme_governor`、`DEVELOPER`、`TESTER`、`AGENT=agent_service`、`WORKER=worker_service`；`ACTOR_TYPES` 仅 5 值 | 新增 13 个别名动作键，不新增角色枚举 |
| 项目隔离 | 由 `project_memberships(project_id, actor_id, project_role)` 与 `PROJECT_ROLE_CAP` 推导 | 全部写/读端点走项目成员校验 |
| 账本不可变 | 既有 append-only 表禁止 ALTER/重建 | 只新增 012；认证事件与消耗账本 append-only |
| 审计 | 真实表为 `audit_events`（`001:109-120` + `002:22` 增加 `project_id`），统一经 `LedgerService._audit` | 所有治理动作写 `audit_events` |
| 幂等 | `service.py:962-989` `_idempotent`：缺键 422、同键异体 409 | 全部写端点强制幂等键 |
| 迁移纪律 | 动态断言 + 硬编码断言行 | 仅新增 012；§6 精确同步 |
| 证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]` |

### 3.1 现状核对（基线 `c808b46` 只读实测）

- `control_plane/service.py:61-66`：`ACTOR_TYPES` 仅 `{supreme_governor, developer, tester, agent_service, worker_service}`。
- `control_plane/service.py:68-143`：`ACTION_ROLES` 现有 74 个动作键，含 `release.*`、`bug.*`、`channel.*`、`admission.*`、`subprd.*`、`dispatch.gate.check`；本切片新增键不得与既有重名。
- `control_plane/service.py:997-1021`：`_audit(...)` 写入 `AuditEvent`（表 `audit_events`，字段 `audit_id/actor_type/actor_id/action/object_type/object_id/project_id/payload/created_at`）。
- `control_plane/service.py:1050-1073`：`_authorize` 先按 `ACTION_ROLES` 判角色，再按项目成员 `PROJECT_ROLE_CAP` 判项目角色；拒绝走 `_deny` 写 `auth.forbidden` 审计并抛 403。
- `control_plane/release.py:130-140`：`_member_or_404(service, session, actor, project_id)` 对非 `supreme_governor` 校验项目成员，缺失抛 `404 not_found`；`release.py:483-493` 证明写端顺序为 `_require → _member_or_404 → _authorize → R3 403 → _idempotent`。
- `control_plane/service.py:1793-1812`：`_record_rejection` 独立开事务写 `<action>.rejected` 审计；持写锁期间不得调用。
- `control_plane/db.py:43-81`：`/health` 的 `migrations` 与 `schema_version` 由 `schema_migrations` 自动推导，新增 012 后无需改 `db.py`。
- `migrations/005_admission_dispatch.sql:1-35`：`execution_channels` 已有项目级 `model_tier`、`license_mode`、`quota_status`、`remaining_units`、`version` CAS；本切片不修改该表。
- `migrations/002_ledger_v01.sql:6-13`：`project_memberships` 主键 `(project_id, actor_id)`，项目角色为自由文本 + `PROJECT_ROLE_CAP` 映射。

### 3.2 概念角色映射（禁新增枚举）

| 契约术语 | 真实枚举 | 处理 |
|---|---|---|
| 所有者 / 最高治理者 | `supreme_governor` | 编制、认证审批、账号批准/吊销、额度策略变更的唯一合法执行者 |
| 吏部 Agent 服务 | `agent_service` | 可登记部门/roster/账号待审条目、记录额度消耗；不得审批 |
| 开发/测试 | `developer` / `tester` | 只读治理台账与评估结果 |
| Worker 服务 | `worker_service` | 只读治理台账与评估结果 |
| `restricted_tester` / `reviewer` / `observer` / 部门管理员 | **无独立枚举** | `[需开发]`；本切片不新增，复用既有角色 + 项目授权 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| SQLite partial unique index / JSON 文本列可用 | `[实测]`：`010` 已用 partial unique index，`009`/`011` 用 JSON 文本列 | 012 沿用；JSON 由服务层校验 |
| `agent_identities` 可作 roster 主体 | `[实测]`：`001:11-20` + `002:1-4` | roster 外键引用 `agent_identities.id` |
| 既有 250 项回执 | `[文档依据·未实测]`：ST5-S2 检查点 | 编码后全量复跑并如实记录 |
| 未配置治理不阻断存量派单 | 契约要求 | 评估在“项目无任何治理行”时返回 `allowed=true` + warning |
| 凭据仅以句柄落库 | 契约要求 | 服务层正则 + 敏感模式扫描，命中即 422 且不落库 |

## 5. 功能设计

### 5.1 `migrations/012_org_governance_ledger.sql`

**部门键枚举**（项目级，中文↔键）：

| `department_key` | 部门 |
|---|---|
| `cabinet` | 内阁 |
| `grand_council` | 军机处 |
| `personnel` | 吏部 |
| `revenue` | 户部 |
| `war` | 兵部 |
| `works` | 工部 |
| `justice` | 刑部 |
| `foreign` | 理藩院 |
| `rites` | 礼部 |

**`org_departments`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `department_key` | 上述九键之一，项目内唯一 |
| `display_name` | 展示名（1–100 字符） |
| `max_active_agents` | 已认证（`certified`）Agent 上限，`>= 0` |
| `allowed_tiers_json` | 允许的**模型档位**数组，元素 `D1`–`D4`；与吏部 `T1`–`T4` 能力等级相互独立 |
| `status` | `active` / `disabled` |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, department_key)
CHECK (department_key IN ('cabinet','grand_council','personnel','revenue','war','works','justice','foreign','rites'))
CHECK (max_active_agents >= 0)
CHECK (status IN ('active','disabled'))
CHECK (version >= 1)
```

`allowed_tiers_json` 结构非法（非数组、空数组、含非 `D1`–`D4` 元素）→ 服务层 422 `invalid_allowed_tiers`。

**`org_agent_rosters`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `department_id` | `REFERENCES org_departments(id)`；服务层校验其 `project_id` 与请求一致 |
| `agent_identity_id` | `REFERENCES agent_identities(id)`，岗位身份主体 |
| `instance_id` | 可空，执行实例引用（文本），身份与实例分离 |
| `position_key` | 岗位键（2–64 字符） |
| `capability_tier` | 吏部能力等级 `T1`–`T4` |
| `certification_status` | `pending` / `certified` / `suspended` / `revoked` |
| `certified_by` / `certified_at` | 最近一次认证操作者与时间，可空 |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, department_id, agent_identity_id)
CHECK (capability_tier IN ('T1','T2','T3','T4'))
CHECK (certification_status IN ('pending','certified','suspended','revoked'))
CHECK ((certified_by IS NULL) = (certified_at IS NULL))
```

**`org_certification_events`**（append-only）：`id/project_id/roster_id/department_key/agent_identity_id/from_status/to_status/reason/actor_id/created_at`；`CHECK from_status != to_status`；触发器 `BEFORE UPDATE/DELETE → RAISE(ABORT)`。

**`account_pool_entries`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `account_key` | 项目内唯一账号标识（2–64 字符） |
| `provider` | 供应商/来源名称（1–100 字符） |
| `billing_mode` | `subscription` / `api`（明确分账） |
| `credential_ref` | **仅脱敏句柄**，匹配 `^vault://[A-Za-z0-9._/-]{1,200}$` |
| `allowed_tiers_json` | 该账号允许的模型档位数组，元素 `D1`–`D4` |
| `status` | `pending` / `approved` / `rejected` / `revoked` |
| `decided_by` / `decided_at` / `decision_reason` | 审批/驳回/吊销记录，`pending` 时为空 |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, account_key)
CHECK (billing_mode IN ('subscription','api'))
CHECK (status IN ('pending','approved','rejected','revoked'))
CHECK ((status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
    OR (status != 'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL))
```

**凭据安全不变量**：`credential_ref` 只允许 `vault://` 句柄格式；服务层对 `account_key`、`provider`、`credential_ref`、`decision_reason` 复用 `admission.SECRET_PATTERNS` 级别的扫描，命中任何疑似凭据 → `422 credential_material_detected`（统一错误码，不区分具体模式以防侧信道），并写 `account.pool.secret_rejected` 审计（只记字段名与计数，不记原文）。响应永不回显句柄以外的凭据内容。

**`quota_policies`**（可变，`version` CAS）：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `department_key` | 可空；`NULL` 表示项目默认级，否则九键之一 |
| `daily_limit_units` / `monthly_limit_units` | 日/月预算上限，`>= 0` |
| `warn_ratio_pct` | 软告警阈值，`1..100` |
| `allowed_tiers_json` | 允许的模型档位数组（`D1`–`D4`） |
| `status` | `active` / `disabled` |
| `created_by` / `created_at` / `updated_by` / `updated_at` / `version` | 创建与 CAS |

```text
CHECK (department_key IS NULL OR department_key IN (九键))
CHECK (daily_limit_units >= 0 AND monthly_limit_units >= 0)
CHECK (warn_ratio_pct BETWEEN 1 AND 100)
CHECK (status IN ('active','disabled'))
CREATE UNIQUE INDEX uq_quota_policies_dept
    ON quota_policies(project_id, department_key) WHERE department_key IS NOT NULL;
CREATE UNIQUE INDEX uq_quota_policies_default
    ON quota_policies(project_id) WHERE department_key IS NULL;
```

**`quota_usage_ledger`**（append-only）：`id/project_id/department_key/policy_id/agent_roster_id/account_entry_id/model_tier/units/usage_date/idempotency_key/recorded_by/created_at`。

```text
CHECK (model_tier IN ('D1','D2','D3','D4'))
CHECK (units > 0)
CHECK (length(usage_date) = 10)
UNIQUE (project_id, recorded_by, idempotency_key)
```

- `usage_date` 固定 `YYYY-MM-DD`；日汇总按 `usage_date`，月汇总按 `substr(usage_date,1,7)`。
- 触发器 `BEFORE UPDATE/DELETE → RAISE(ABORT)`，配合 `units > 0` 防负数与篡改。

**触发器清单**：`org_certification_events`、`quota_usage_ledger` 各 2 个（no_update / no_delete）；`org_departments`、`org_agent_rosters`、`account_pool_entries`、`quota_policies` 为可变治理表，不加 append-only 触发器。

### 5.2 部门编制

- 创建：`department_key` 项目内唯一；重复 → `409 department_exists`；非法键 → `422 department_key_invalid`；`max_active_agents < 0` → 422。
- 更新：必须携带 `expected_version`；不匹配 → `409 stale_version`；不得改 `department_key`（`422 department_key_immutable`）；`disabled` 部门不参与新评估的编制放行（`reason department_disabled`）。
- 读取：项目成员可读；跨项目非成员 `404 not_found`。
- 所有变更写 `audit_events`（`org.department.created` / `org.department.updated`）。

### 5.3 Agent 岗位登记与认证状态机

- 登记：roster 初始 `pending`；`(project_id, department_id, agent_identity_id)` 唯一，重复 → `409 roster_exists`；`pending` 登记不占用 `max_active_agents`。
- 认证状态机（`certified` 数为编制占用口径）：

```text
pending   --certify-->  certified     （需校验未超编）
pending   --revoke--->  revoked       （终态）
certified --suspend-->  suspended
suspended --certify-->  certified     （需再次校验未超编）
certified --revoke--->  revoked       （终态）
suspended --revoke--->  revoked       （终态）
revoked   --任何--->    409 roster_revoked
```

- 非法转换 → `409 certification_transition_invalid`。
- 超编硬拦截（仅认证入岗写接口）：`COUNT(roster.certification_status='certified') >= department.max_active_agents` 时执行 `pending → certified` 或 `suspended → certified` → `409 department_cap_exceeded`，整笔不落库。
- **并发互斥（部门行 CAS，强制）**：认证入岗事务在核验 `COUNT(certified) < max_active_agents` 后，必须在同一事务对目标 `org_departments` 行执行 `version` CAS（`UPDATE org_departments SET version = version + 1, updated_at = ... WHERE id = :dept_id AND version = :expected_dept_version`）；`rowcount != 1` → `409 stale_version` 并整笔回滚；**同时**对目标 `org_agent_rosters` 行执行 `version` CAS。两个不同 `pending`（或 `suspended`）roster 并发认证时，只 CAS 各自 roster 行不足以互斥，必须由部门行 CAS 串行化，确保 `certified_count` 绝不突破 `max_active_agents`。
- 每次状态变更同事务写 `org_certification_events` + `audit_events`（`org.certification.changed`），并 CAS `roster.version += 1`；其中 `pending`/`suspended → certified` 另需上述部门行 CAS；`suspend`/`revoke` 不占编制、不要求部门行 CAS。
- 评估中 `pending` / `suspended` / `revoked` 一律视为未认证（`reason agent_not_certified`）；`revoked` 另可细化 `roster_revoked`，但对外只返回统一 `agent_not_certified` 以防状态侧信道（内部审计保留精确码）。
- 身份/实例分离：`agent_identity_id` 表示岗位身份，`instance_id` 仅记录当前执行实例，二者不合并为同一主键。

### 5.4 账号池接入审批（理藩院 + 户部）

- 登记：`agent_service` / `supreme_governor` 可登记 `pending` 条目；`billing_mode` 必须显式 `subscription` 或 `api`；`credential_ref` 只接受 `vault://` 句柄；重复 `account_key` → `409 account_exists`。
- 审批：仅 `supreme_governor`；`pending → approved / rejected / revoked`；已决条目再决 → `409 account_not_pending`（除 `approved → revoked` 的吊销路径，允许 governor 吊销）。
- 吊销：`approved → revoked`，`decided_by/at` 更新为吊销者，`decision_reason` 必填（≥8 字符）；`revoked` 终态。
- 评估只承认 `approved`；`pending`/`rejected`/`revoked` → `reason account_not_approved`。
- 全程零明文凭据；任何疑似凭据命中 → 422 且不落库。

### 5.5 额度策略与消耗账本（户部）

- 策略粒度：`department_key` 非空为部门级，`NULL` 为项目默认级；同一项目同一粒度唯一。
- 解析顺序（评估时）：先取部门级 active 策略；若不存在，再取项目默认级 active 策略；都无 → `warning quota_policy_missing`（不阻断）。
- 日/月上限：`0` 表示该周期预算为零（任何正消耗即硬熔断）；负数非法（422）。
- 软告警：当 `used + estimated >= limit * warn_ratio_pct / 100` 且未超硬上限 → `warning quota_soft_limit_exceeded`。
- 硬熔断：当 `used + estimated > limit` → `reason quota_hard_limit_exceeded`。
- 消耗记录：`POST quota-usage` 追加 `quota_usage_ledger`，`units > 0`，强制幂等键；不修改策略行；写 `audit_events`（`governance.usage.recorded`）。
- 消耗账本 append-only，禁止 UPDATE/DELETE，禁止负数；预算汇总实时聚合。

### 5.6 确定性治理评估

`POST /api/v1/projects/{project_id}/governance/evaluate-dispatch`，动作键 `governance.evaluate`。

请求（`extra="forbid"`）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `department_key` | 可空，九键 | 不传则跳过部门维度 |
| `agent_roster_id` | 可空，字符串 | 指定 roster 时校验归属与认证 |
| `account_entry_id` | 可空，字符串 | 指定账号时校验审批与档位 |
| `model_tier` | `D1`–`D4` | 必填 |
| `estimated_units` | 整数 `>= 1` | 必填 |

响应：`allowed`（bool）、`warnings`、`reasons`（均为 `{code, message}` 数组）、`department_key`、`model_tier`、`estimated_units`、`daily_used_units`、`daily_remaining_units`、`monthly_used_units`、`monthly_remaining_units`、`evaluated_at`。

**确定性规则顺序**（全部计算，不短路；`reasons` 非空即 `allowed=false`）：

1. `department_governance_missing`（**warning**：项目无任何部门）
2. `department_not_configured`（**reason**：指定了 key 但无该部门，且项目已有部门）
3. `department_disabled`（**reason**）
4. `agent_roster_missing`（**reason**：指定 roster 但当前项目找不到，含他项 id）
5. `agent_not_certified`（**reason**）
6. `department_cap_exceeded`（**warning only**：事后调低编制导致 `certified_count > max_active_agents`；对已认证 roster 仅调度预警，绝不阻断）
7. `account_governance_missing`（**warning**：项目无任何账号条目）
8. `account_entry_missing`（**reason**：指定账号但当前项目找不到，含他项 id）
9. `account_not_approved`（**reason**）
10. `tier_not_allowed`（**reason**：部门或账号允许档位不含 `model_tier`）
11. `quota_policy_missing`（**warning**）
12. `quota_soft_limit_exceeded`（**warning**）
13. `quota_hard_limit_exceeded`（**reason**）

**分类不变量**：`warnings` 仅含 `{department_governance_missing, department_cap_exceeded, account_governance_missing, quota_policy_missing, quota_soft_limit_exceeded}`；其余均为 `reasons`。`department_cap_exceeded` 不是 `reasons`，因此绝不会使已认证 roster 的评估结果变为 `allowed=false`。

**存量兼容不变量**：仅当项目存在至少一条 `org_departments` 时才强制部门/认证校验；仅当存在至少一条 `account_pool_entries` 时才强制账号校验；仅当存在至少一条 `quota_policies` 时才强制额度校验。三者为空的项目，评估返回 `allowed=true` + 对应 `*_missing` warning，**零新增拒绝**。

**只读性**：评估不写 `quota_usage_ledger`、不修改任何治理行；仅写 `audit_events`（`governance.evaluated`）。

**跨项目口径（与 NEG-ORG-01 同句）**：路径级跨项目访问（非目标项目成员访问或提交他项 department/roster/account/quota/evaluate-dispatch 路径，`supreme_governor` 除外）一律走 `_member_or_404` → `404 not_found`；本项成员在 `evaluate-dispatch` 请求体传入他项 `agent_roster_id` 或 `account_entry_id` 时，按“当前项目内找不到该对象、不暴露他项存在性”处理，返回 HTTP `200` 且 `allowed=false` + 对应 `reasons`（`agent_roster_missing` / `account_entry_missing`），不返回 404。

### 5.7 API 端点与动作键

| # | 方法/路径 | 动作键 | 幂等 |
|---|---|---|---|
| 1 | `POST /projects/{project_id}/org/departments` | `org.department.manage` | 必须 |
| 2 | `GET /projects/{project_id}/org/departments` | `org.department.read` | 否 |
| 3 | `PATCH /projects/{project_id}/org/departments/{department_id}` | `org.department.manage` | 必须 |
| 4 | `POST /projects/{project_id}/org/rosters` | `org.roster.register` | 必须 |
| 5 | `GET /projects/{project_id}/org/rosters` | `org.roster.read` | 否 |
| 6 | `POST /projects/{project_id}/org/rosters/{roster_id}/certify` | `org.certification.manage` | 必须 |
| 7 | `GET /projects/{project_id}/org/rosters/{roster_id}/certification-events` | `org.roster.read` | 否 |
| 8 | `POST /projects/{project_id}/accounts` | `account.pool.create` | 必须 |
| 9 | `GET /projects/{project_id}/accounts` | `account.pool.read` | 否 |
| 10 | `POST /projects/{project_id}/accounts/{entry_id}/decide` | `account.pool.approve` | 必须 |
| 11 | `POST /projects/{project_id}/quotas` | `quota.policy.manage` | 必须 |
| 12 | `GET /projects/{project_id}/quotas` | `quota.policy.read` | 否 |
| 13 | `PATCH /projects/{project_id}/quotas/{policy_id}` | `quota.policy.manage` | 必须 |
| 14 | `POST /projects/{project_id}/governance/evaluate-dispatch` | `governance.evaluate` | 否（只读） |
| 15 | `POST /projects/{project_id}/governance/quota-usage` | `governance.usage.record` | 必须 |
| 16 | `GET /projects/{project_id}/governance/quota-usage` | `governance.read` | 否 |

动作键权限：

```text
org.department.manage    {SUPREME}
org.department.read      {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
org.roster.register      {SUPREME, AGENT}
org.roster.read          {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
org.certification.manage {SUPREME}
account.pool.create      {SUPREME, AGENT}
account.pool.read        {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
account.pool.approve     {SUPREME}
quota.policy.manage      {SUPREME}
quota.policy.read        {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
governance.evaluate      {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
governance.usage.record  {SUPREME, AGENT}
governance.read          {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
```

- 写端顺序：`404（项目/子资源/跨项目非成员）→ 403（角色或项目角色越权、supreme 独占）→ 幂等回放（缺键 422）→ 业务校验 422 → 业务冲突 409`。
- 写锁在鉴权之后；持锁后不调用 `_deny` / `_record_rejection`。`_member_or_404` 在 `_require` 后、`_authorize` 前调用（与 `release.py:483-493` 一致）。
- 计算型拒绝（超编、状态机非法、CAS）不调用 `_record_rejection`，与既有 `release.py` 一致。

### 5.8 请求模型

全部 `model_config = ConfigDict(extra="forbid")`：

- `OrgDepartmentCreate`：`department_key`（Literal 九键）、`display_name`（1–100）、`max_active_agents`（>=0）、`allowed_tiers`（`list[Literal["D1","D2","D3","D4"]]`）。
- `OrgDepartmentUpdate`：`display_name?`、`max_active_agents?`、`allowed_tiers?`、`status?`、`expected_version`（>=1）。
- `OrgRosterCreate`：`department_id`、`agent_identity_id`、`position_key`（2–64）、`capability_tier`（`T1`–`T4`）、`instance_id?`。
- `OrgCertifyRequest`：`outcome`（`certify|suspend|revoke`）、`reason`（>=8，`revoke` 必填）。
- `AccountPoolCreate`：`account_key`（2–64）、`provider`（1–100）、`billing_mode`（`subscription|api`）、`credential_ref`（`vault://` 句柄）、`allowed_tiers`。
- `AccountPoolDecide`：`outcome`（`approve|reject|revoke`）、`reason`（>=8，`reject/revoke` 必填）。
- `QuotaPolicyCreate`：`department_key?`、`daily_limit_units`（>=0）、`monthly_limit_units`（>=0）、`warn_ratio_pct`（1–100）、`allowed_tiers`。
- `QuotaPolicyUpdate`：可选字段 + `expected_version`。
- `GovernanceEvaluateRequest`：§5.6 五字段。
- `QuotaUsageCreate`：`department_key?`、`policy_id`、`agent_roster_id?`、`account_entry_id?`、`model_tier`、`units`（>=1）、`usage_date`（`YYYY-MM-DD`）。

### 5.9 新增错误码

| 错误码 | HTTP | 场景 |
|---|---|---|
| `department_key_invalid` | 422 | 非九键枚举 |
| `department_key_immutable` | 422 | 更新试图改键 |
| `invalid_allowed_tiers` | 422 | 档位数组非法/为空/含非 D1–D4 |
| `department_exists` | 409 | 项目内部门键重复 |
| `roster_exists` | 409 | 同部门同 Agent 重复登记 |
| `certification_transition_invalid` | 409 | 非法认证状态转换 |
| `roster_revoked` | 409 | 已吊销再操作 |
| `department_cap_exceeded` | 409 | 认证超编 |
| `account_exists` | 409 | 项目内账号键重复 |
| `account_not_pending` | 409 | 非 pending 条目重复决策 |
| `credential_material_detected` | 422 | 疑似明文凭据 |
| `credential_ref_invalid` | 422 | 非 `vault://` 句柄 |
| `quota_policy_exists` | 409 | 同粒度策略重复 |
| `quota_units_invalid` | 422 | units/limit 非法 |
| `stale_version` | 409 | 部门/roster/账号/策略 CAS 失败 |
| `idempotency_conflict` / `idempotency_key_required` | 409 / 422 | 既有语义 |
| `not_found` / `forbidden` | 404 / 403 | 既有语义 |

评估 reasons/warnings 不是 HTTP 错误码，按 §5.6 返回于 200 响应体内。

## 6. 既有迁移断言逐行清单（基线 `c808b46` 只读实测，`11 → 12`）

**同步口径**：完整列表保留 `001`–`011` 并在末尾追加 `012_org_governance_ledger`；`migrations == 12`；`schema_version == "012_org_governance_ledger"`；`009`/`010`/`011` 字面量全部保留。行号以基线为准；插入新行后同文件后续行号顺延。

| 文件 | 行号与改法 |
|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | :11 `== 11`→`== 12`；:12 schema→`012_org_governance_ledger`；:14 `stems[-1]`→012；:51 保留 `009`；:52 `== 11`→`== 12`；:53 保留 `010`；**新增**（:53 后）`assert "011_release_rollback_ledger" in text, path`（纯源码扫描） |
| `tests/stage5_release_rollback/test_migrations.py` | :10 `== 11`→12；:11 schema→012；:39 `[:10]`→`[:11]`；:40 `len(files) == 10`→`11`；:43 原 `assert "011..." in checksums` 保留并**新增** `assert "012_org_governance_ledger" in checksums`；:46 函数名 `...track_011_and_keep_009_010`→`...track_012_and_keep_009_010_011`；:57 保留 011；:58 保留 010；:59 保留 009；:60 `== 11`→12；**新增**（:57 后）`assert "012_org_governance_ledger" in text, path`；:64 保留 stage4 `011`；:65 保留 `010`；:66 保留 `009`；:67 `== 11`→12；**新增**（:64 后）`assert "012_org_governance_ledger" in stage4` |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | :10 `== 11`→12；:11 schema→012；:35 `[:10]`→`[:11]`；:36 `len(files) == 10`→`11`；:39 `{"010","011"}` 集合→追加 `"012_org_governance_ledger"`；:53 保留 `010`；:54 保留 `009`；:55 `== 11`→12；**新增**（:54 后）`assert "011_release_rollback_ledger" in text, path`；:59 保留 stage4 `010`；:60 `== 11`→12；**新增**（:59 后）`assert "011_release_rollback_ledger" in stage4` |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | :24 列表末尾**新增** `"012_org_governance_ledger"`；:26 `== 11`→12；:27 schema→012；:312 `== 11`→12 |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | :28 列表末尾**新增** 012；:30 `== 11`→12；:31 schema→012 |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | :430 `== 11`→12；:431 schema→012；:432 保留 `009`；:433 保留 `010`；**新增**（:433 后）`assert "011_release_rollback_ledger" in {row[0] for row in sqlite3.connect(...).execute("SELECT version FROM schema_migrations")}` |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | :131 `== 11`→12；:144 列表末尾**新增** 012；:146 schema→012 |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | :421 列表末尾**新增** 012；:423 `== 11`→12；:424 schema→012 |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | :846 列表末尾**新增** 012；:848 `== 11`→12；:849 schema→012 |
| `tests/stage6_org_governance/test_migrations.py`（**新增文件**） | 断言 012 六表与 2 个 append-only 触发器存在；`migrations == 12`；`schema_version == "012_org_governance_ledger"`；`001`–`011` checksum 与文件 SHA 零变化；与本表所列 9 个既有文件同步状态自检 |

**统计口径**：既有文件断言行 **30 行修改 + 12 行新增**（合计 42 行；`test_migrations.py:43` 原 011 断言保留、只新增 012 断言，故不计入修改），另 `test_migrations.py` 函数名 1 行修改；新增 `tests/stage6_org_governance/test_migrations.py` 不计入既有文件行数。

**动态读取、不得硬编码修改的 4 个文件**（`[实测]` 已核对）：

- `tests/stage1/test_migrations.py:45-55`：按目录动态比较 `[(path.stem,)]`。
- `tests/stage1/test_restart.py:60-62`：`health["migrations"] == len(migration_files)`。
- `tests/stage2_admission/test_admission_dispatch.py:495-497`：同上动态比较。
- `tests/stage1_worker/test_worker_service.py:386-389`：`schema_state()` 动态比较。

**关键连锁**：`tests/stage5_release_rollback/test_migrations.py:60/:67` 与 `tests/stage5_bug_lifecycle/test_bug_migrations.py:55/:60` 会反向断言其他文件文本含 `== 11`；全部改为 `== 12` 后，这些断言本身也必须同步改为 `== 12`，否则自检失败。

## 7. 验收标准

### 7.1 正常链路

- [ ] ORG-01：创建部门编制（九键枚举、项目内唯一）；读取与项目隔离；`allowed_tiers_json` 规范校验。
- [ ] ORG-02：更新部门 `max_active_agents` / `allowed_tiers` / `status`，`version` CAS 正常递增。
- [ ] ORG-03：登记 roster 初始 `pending`，身份与实例字段分离保存。
- [ ] ORG-04：`pending → certified`（未超编），占用编制；`org_certification_events` + `audit_events` 齐全。
- [ ] ORG-05：`certified → suspended → certified`、`→ revoked` 终态；非法转换 409。
- [ ] ORG-06：账号池登记 `pending`（`subscription` 与 `api` 两种分账模式）；`credential_ref` 仅句柄。
- [ ] ORG-07：`supreme_governor` 批准/驳回/吊销账号；`approved` 才可用于评估。
- [ ] ORG-08：额度策略项目默认级 + 部门级；解析优先部门级。
- [ ] ORG-09：记录正向额度消耗；日/月聚合正确；append-only 不可改删。
- [ ] ORG-10：`evaluate-dispatch` 全配置命中时 `allowed=true`、`warnings=[]`、`reasons=[]`。
- [ ] ORG-11：软告警阈值命中时 `allowed=true` + `quota_soft_limit_exceeded` warning。
- [ ] ORG-12：硬熔断命中时 `allowed=false` + `quota_hard_limit_exceeded` reason。
- [ ] ORG-13：未配置任何治理的存量项目 `allowed=true` + 三条 `*_missing` warning，零新增拒绝。
- [ ] ORG-14：评估只读：调用前后 `quota_usage_ledger` 计数不变，仅新增 `governance.evaluated` 审计。
- [ ] ORG-15：事后调低部门 `max_active_agents` 使 `certified_count > max_active_agents`，对已认证 roster 评估 → `allowed=true`，`department_cap_exceeded` **仅在 `warnings`**、不在 `reasons`。

### 7.2 负向与迁移

- [ ] NEG-ORG-01：路径级跨项目访问（非目标项目成员访问或提交他项 department/roster/account/quota/evaluate-dispatch 路径，`supreme_governor` 除外）→ `404 not_found`。
- [ ] NEG-ORG-01B：本项成员在 `evaluate-dispatch` 请求体传入他项 `agent_roster_id` / `account_entry_id` → HTTP `200` + `allowed=false` + `agent_roster_missing` / `account_entry_missing`，不返回 404（与 §5.6 同句）。
- [ ] NEG-ORG-02：`developer` / `tester` / `worker_service` 执行编制/认证/账号审批/额度策略写操作 → `403`。
- [ ] NEG-ORG-03：403 在幂等回放之前判定（同键异体也先 403）。
- [ ] NEG-ORG-04：写端点缺 `Idempotency-Key` → 422；同键异体 → 409 `idempotency_conflict`。
- [ ] NEG-ORG-05：认证超编 → 409 `department_cap_exceeded`，整笔不落库。
- [ ] NEG-ORG-06：`revoked` 再认证/再吊销 → 409。
- [ ] NEG-ORG-07：`credential_ref` 非 `vault://` 或文本含疑似凭据 → 422 `credential_ref_invalid` / `credential_material_detected`，不落库、不回显。
- [ ] NEG-ORG-08：账号档位与 `model_tier` 不匹配 → `tier_not_allowed`。
- [ ] NEG-ORG-09：`quota_usage_ledger` / `org_certification_events` 的 UPDATE/DELETE 触发 `RAISE(ABORT)`。
- [ ] NEG-ORG-10：部门/roster/账号/策略并发 CAS → `409 stale_version`；两个 `pending`（或 `suspended`）roster 并发认证时仅一个成功，另一个在 `org_departments` 行 CAS 失败 → `409 stale_version`，`certified_count` 不超过 `max_active_agents`。
- [ ] MIG-ORG-01：012 在临时 SQLite 应用；6 表与 2 个触发器存在；`migrations=12`、schema 012。
- [ ] MIG-ORG-02：`001`–`011` 文件 SHA 与 checksum 零变化。
- [ ] MIG-ORG-03：§6 的 30 改 + 12 新增（42 行断言行）+ 1 行函数名全部同步；`009`/`010`/`011` 字面量保留；4 个动态文件未改。
- [ ] REG-ORG-01：既有 250 项零退化。

## 8. 风险与未决

| 风险 / 未决 | 影响 | 责任方 | 处理 |
|---|---|---|---|
| 未配置治理是否阻断存量派单 | 可能破坏既有 250 项 | 哦鲸鲸 | 以“项目无治理行即零拒绝”为不变量，并用 ORG-13 覆盖 |
| 部门/账号档位与 D/T 语义混淆 | 错配能力等级 | 哦鲸鲸 | 明确 `allowed_tiers_json` 为模型档位 D1–D4，能力等级 T1–T4 独立 |
| 明文凭据误入 | 安全与合规事故 | 哦鲸鲸 | 仅 `vault://` 句柄 + 敏感模式扫描 + 零回显 |
| 超编并发 | 编制被突破 | 哦鲸鲸 | 认证事务在 `COUNT(certified)` 后对 `org_departments` 行执行 `version` CAS，并同时 CAS `org_agent_rosters.version`；NEG-ORG-10 覆盖 |
| 审计表名/顺序误用 | 既有测试失败 | 哦鲸鲸 | 统一 `_audit` 写 `audit_events`；§3.1/§6 行号只读核对 |
| 迁移断言连锁遗漏 | 既有回归失败 | 哦鲸鲸 | §6 逐行清单，编码后全量回执 |

## 9. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST6-S1-01）；代码/迁移/测试 ST6-S1-02 起 |
| 测试与结果 | 本批未跑 pytest；仅 `verify_stage0` / `diff --check` |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 012 迁移、内核、16 端点、测试套件、Grok 复核与产品刑部验收 |
| 阻塞原因 | 待 ST6-S1-01 契约准入 |

## 10. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：Master 阶段 6 / CORE-004/006/014 原文、012 六表与触发器、部门编制/认证状态机、账号池审批与凭据安全、额度策略与消耗账本、确定性评估、16 端点/13 动作键、迁移断言逐行清单与诚实边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 4 项硬性意见返工：① 迁移断言总账更正为 30 改 + 12 新增 = 42 行（另 1 行函数名）；② `department_cap_exceeded` 仅认证写接口硬拦截 409，评估中只入 `warnings`，不阻断已认证 roster；③ 路径级跨项目 404 与评估请求体他项 id 的 200 + `*_missing` 口径统一；④ 认证入岗对 `org_departments` 行执行 `version` CAS 并同时 CAS roster，杜绝并发超编 | 待二次准入；不改变现有实现 |

## 11. 准入检查（编码前）

- [x] 能追溯到 CORE-004 / CORE-006 / CORE-014 与阶段 6 退出条件
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变、凭据零明文已确认
- [x] 非目标明确（不做真实供应商/付费调用/明文凭据/角色枚举扩展）
- [x] 正常、失败、越权、跨项目、迁移兼容均有可执行验收
- [ ] Grok 对契约与 §6 行号复核确认

## 12. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 v0.2 二次评审 | — |
| 治理批准（如需要） | 所有者 | 编制/认证/额度策略审批权保留 `supreme_governor` | — |
