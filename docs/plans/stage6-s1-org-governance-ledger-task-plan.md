# 阶段 6 S1 任务计划：组织/部门编制、Agent 认证与账号池/额度策略治理扩展

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 计划版本 | v0.2（按 Grok 4 项硬性意见返工；待二次准入） |
| 日期 | 2026-11-24 |
| 关联子 PRD | [ST6-S1 子 PRD](stage6-s1-org-governance-ledger-sub-prd.md) |
| CORE ID | CORE-004（主）；CORE-006 / CORE-014（主）；CORE-003（支撑） |
| 基线 | 本地 `feat/stage5-s2-release-rollback-ledger` `c808b46622d48f5677aec5033b98d715838fd4bf`（未合入 `main`）；分支 `feat/stage6-s1-org-governance-ledger` |
| 当前人类主责 | 哈基米（代理总管） |
| 执行 Agent | 哦鲸鲸（日常开发） |
| 状态 | 仅 ST6-S1-01 完成；ST6-S1-02～08 待契约准入 |

> **v0.2 返工说明**：与子 PRD v0.2 同步：① 迁移断言总账 **30 改 + 12 新增 = 42 行**（另 1 行函数名；`test_migrations.py:43` 保留 011 不计修改）；② `department_cap_exceeded` 仅在认证入岗写接口硬拦截 409，`evaluate-dispatch` 中只入 `warnings`；③ 路径级跨项目访问 → `404 not_found`，本项成员在评估请求体传他项 roster/account id → HTTP 200 + `allowed=false` + `*_missing`；④ 认证入岗对 `org_departments` 行执行 `version` CAS 并同时 CAS roster 行，并发严格互斥、绝不超编。

## 1. 目标

在既有控制面上新增可独立验证的组织与资源治理台账：项目级部门编制、吏部 Agent 岗位认证、理藩院账号池接入审批、户部额度策略与消耗账本，以及确定性调度前评估。保持零付费调用、零明文凭据、存量项目零新增拒绝。

## 2. 任务拆解

| 任务 | 范围 | 主要交付物 | 依赖 | 验收 |
|---|---|---|---|---|
| ST6-S1-01 | 契约起草（本批） | 本计划 + 子 PRD | 基线 `c808b46` | `verify_stage0` + `diff --check` 通过；Grok 评审 |
| ST6-S1-02 | 迁移与模型 | `migrations/012_org_governance_ledger.sql`；`models.py` 新增 6 模型；§4 迁移断言同步 | 01 | MIG-ORG-01/02/03 全绿；`001`–`011` 零改动 |
| ST6-S1-03 | 部门编制内核 | `control_plane/org_governance.py` 部门 CRUD/读取；CAS；审计 | 02 | ORG-01/02；NEG-ORG-01/10 |
| ST6-S1-04 | roster 与认证 | 登记、`pending→certified→suspended→revoked` 状态机、超编、事件表 | 03 | ORG-03/04/05；NEG-ORG-05/06 |
| ST6-S1-05 | 账号池与凭据安全 | 登记、`pending→approved/rejected/revoked`、句柄校验、敏感扫描、零回显 | 02 | ORG-06/07；NEG-ORG-07 |
| ST6-S1-06 | 额度策略与评估 | 策略 CRUD、`quota_usage_ledger`、日/月聚合、软/硬阈值、`evaluate-dispatch` | 04/05 | ORG-08～15；NEG-ORG-08/09 |
| ST6-S1-07 | 服务/schema/API 接线 | `schemas.py` 请求模型、`service.py` 委托、`api.py` 16 端点、13 动作键 | 03–06 | 端点可路由；403/404/422/409 顺序正确 |
| ST6-S1-08 | 测试、静态检查与复核准备 | `tests/stage6_org_governance/` 5 文件；全量静态检查；Grok 只读材料 | 07 | ORG/NEG/MIG/REG 全绿；既有 250 项零退化 |

## 3. 任务详情

### 3.1 ST6-S1-02 迁移与模型

- 唯一新增 `migrations/012_org_governance_ledger.sql`：`org_departments`、`org_agent_rosters`、`org_certification_events`、`account_pool_entries`、`quota_policies`、`quota_usage_ledger` 六表；两张 append-only 表各 2 个 `BEFORE UPDATE/DELETE` 触发器；`quota_policies` 两个 partial unique index。
- `migrations/001`–`011` 零改动；不 ALTER、不重建任何既有 append-only 表。
- `models.py` 新增 6 个 SQLAlchemy 模型，命名与列映射遵循既有 `Release*` 风格（`Mapped[...]` + `mapped_column` + `JSON` 文本列）。
- 同步 §4 迁移断言清单；新增 `tests/stage6_org_governance/test_migrations.py`。
- 交付前自检：`health["migrations"] == 12`、`schema_version == "012_org_governance_ledger"`、`001`–`011` checksum 零变化。

### 3.2 ST6-S1-03 部门编制

- 端点：`POST/GET /projects/{project_id}/org/departments`、`PATCH /projects/{project_id}/org/departments/{department_id}`。
- 创建参数校验：九键枚举、`max_active_agents >= 0`、`allowed_tiers` 为 `D1`–`D4` 非空数组。
- 更新：`expected_version` 必填，`department_key` 不可变；CAS 失败 `409 stale_version`。
- 读：项目成员可读，非成员 404；写：仅 `supreme_governor`。
- 审计：`org.department.created` / `org.department.updated`。

### 3.3 ST6-S1-04 roster 与认证

- 端点：`POST/GET /projects/{project_id}/org/rosters`、`POST .../rosters/{roster_id}/certify`、`GET .../certification-events`。
- 登记：初始 `pending`；`(project_id, department_id, agent_identity_id)` 唯一；`position_key` 2–64；`capability_tier` `T1`–`T4`；`instance_id` 可空。
- 认证：`outcome` ∈ `certify|suspend|revoke`；状态机见子 PRD §5.3；`revoked` 终态。
- 超编硬拦截（仅认证入岗写接口）：`COUNT(certified) >= max_active_agents` 时 `pending → certified` 或 `suspended → certified` → `409 department_cap_exceeded`，整笔不落库。
- 并发互斥：认证入岗事务在 `COUNT(certified)` 后对目标 `org_departments` 行执行 `version` CAS（`rowcount != 1` → `409 stale_version` 整笔回滚），同时 CAS `org_agent_rosters.version`；两个并发认证仅一个成功，`certified_count` 绝不突破 `max_active_agents`。
- 事件：每次转换同事务写 `org_certification_events` + `audit_events`（`org.certification.changed`），并 CAS `roster.version += 1`；`suspend`/`revoke` 不占编制、不要求部门行 CAS。
- 权限：登记 `{SUPREME, AGENT}`；认证仅 `SUPREME`；读全角色。

### 3.4 ST6-S1-05 账号池与凭据安全

- 端点：`POST/GET /projects/{project_id}/accounts`、`POST .../accounts/{entry_id}/decide`。
- 登记：`billing_mode` 为 `subscription|api`；`credential_ref` 必须匹配 `^vault://[A-Za-z0-9._/-]{1,200}$`；命中敏感模式 → 422 且不落库。
- 审批：仅 `supreme_governor`；`outcome` ∈ `approve|reject|revoke`；`reject/revoke` 的 `reason` ≥8；`approved → revoked` 允许吊销；其它已决再决 409。
- 响应只回显 `credential_ref` 句柄，不回显任何密钥材料；审计 `account.pool.created` / `account.pool.decided` / `account.pool.secret_rejected`。

### 3.5 ST6-S1-06 额度策略与评估

- 端点：`POST/GET /projects/{project_id}/quotas`、`PATCH .../quotas/{policy_id}`、`POST/GET .../governance/quota-usage`、`POST .../governance/evaluate-dispatch`。
- 策略：项目默认级 `department_key IS NULL` 与部门级并存；解析优先部门级；`daily/monthly_limit_units >= 0`；`warn_ratio_pct` 1–100；`allowed_tiers` 非空。
- 消耗：`units > 0`；`usage_date` `YYYY-MM-DD`；append-only；强制幂等键；日汇总按 `usage_date`、月汇总按 `substr(usage_date,1,7)`。
- 评估：13 条规则固定顺序；`reasons` 非空即 `allowed=false`；未配置维度仅产生 warning；`department_cap_exceeded` 仅入 `warnings`（已认证 roster 不因事后调低编制被阻断）；只读不消耗额度，仅写 `governance.evaluated` 审计。
- 跨项目口径（与子 PRD §5.6 / NEG-ORG-01 同句）：路径级跨项目访问 → `404 not_found`（`supreme_governor` 除外）；本项成员在评估请求体传他项 `agent_roster_id`/`account_entry_id` → HTTP `200` + `allowed=false` + `agent_roster_missing`/`account_entry_missing`，不返回 404。
- 权限：策略变更仅 `SUPREME`；评估全角色；消耗记录 `{SUPREME, AGENT}`。

### 3.6 ST6-S1-07 接线

- `schemas.py`：按 §5.8 新增请求模型，全部 `extra="forbid"`。
- `service.py`：新增 16 个委托方法（延后导入 `org_governance`，与 `release.py` 模式一致）。
- `api.py`：新增 16 条路由，前缀沿用 `APIRouter(prefix="/api/v1")`；`Idempotency-Key` 由既有 Header 依赖读取。
- `ACTION_ROLES`：仅追加 13 个新键，不改既有键值；不新增 `ACTOR_TYPES`。
- 写端顺序：`_require → _member_or_404 → _authorize → _idempotent → 业务 422 → 409`；持锁后不调用 `_deny`/`_record_rejection`。

### 3.7 ST6-S1-08 测试与复核准备

- 新增 `tests/stage6_org_governance/`：`__init__.py`、`conftest.py`、`helpers.py`（不以 `test*` 命名）、`test_org_governance.py`、`test_migrations.py`。
- 夹具复用 `tests.stage1.test_ledger.setup_team` 与 `tests.stage4_multimodule_ci.helpers.post`；临时 SQLite 用 `tempfile`，不写仓库。
- 覆盖子 PRD §7 全部 ORG/NEG-ORG/MIG-ORG/REG-ORG 用例。
- 静态检查（点名集）：`python -B -m py_compile`（全部改动/新增 `.py`）、`python -B -m ruff check --no-cache`（`control_plane`、`tests/stage6_org_governance`、§4 所列既有测试）、`python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B -m unittest discover -s tests -q`、`git --no-optional-locks diff --check`。
- 全量 pytest 由哈基米侧统一执行；本方不擅自加跑。

## 4. 迁移断言精确清单（基线 `c808b46`，`11 → 12`）

> 与子 PRD §6 同一口径；编码时逐行核对。行号以基线为准，插入后顺延。

| 文件 | 修改行 | 新增行 |
|---|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | :11 `==12`、:12 schema 012、:14 `stems[-1]` 012、:52 `==12` | :53 后 `assert "011_release_rollback_ledger" in text, path` |
| `tests/stage5_release_rollback/test_migrations.py` | :10 `==12`、:11 schema 012、:39 `[:11]`、:40 `==11`、:46 函数名、:60 `==12`、:67 `==12`（:43 原 011 断言保留，不计修改） | :43 后 012 checksums、:57 后 012 in text、:64 后 stage4 012 |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | :10 `==12`、:11 schema 012、:35 `[:11]`、:36 `==11`、:39 集合追加 012、:55 `==12`、:60 `==12` | :54 后 011 in text、:59 后 stage4 011 |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | :26 `==12`、:27 schema 012、:312 `==12` | :24 追加 012 |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | :30 `==12`、:31 schema 012 | :28 追加 012 |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | :430 `==12`、:431 schema 012 | :433 后 011 version 查询断言 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | :131 `==12`、:146 schema 012 | :144 追加 012 |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | :423 `==12`、:424 schema 012 | :421 追加 012 |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | :848 `==12`、:849 schema 012 | :846 追加 012 |

**合计**：30 行修改 + 12 行新增（42 行断言行）+ 1 行函数名。

**保留字面量**：9 个既有文件中的 `009_multimodule_ci_merge_tier`、`010_bug_lifecycle_ledger`、`011_release_rollback_ledger` 全部保留。

**动态文件（不改）**：`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`。

**连锁自检**：`test_migrations.py`/`test_bug_migrations.py` 中反向断言其他文件含 `== 11` 的行，必须同步改为 `== 12`，否则新 012 落地后自检失败。

## 5. 测试设计

| 编号 | 场景 | 断言要点 |
|---|---|---|
| ORG-01 | 部门创建/读取 | 九键枚举、唯一、项目隔离、`allowed_tiers` 校验 |
| ORG-02 | 部门更新 CAS | `expected_version` 递增；冲突 `stale_version`；键不可变 |
| ORG-03 | roster 登记 | 初始 `pending`；身份/实例分离；重复 `roster_exists` |
| ORG-04 | 认证通过 | `pending→certified`；占编制；事件与审计齐全 |
| ORG-05 | 状态机 | `suspend/certify/revoke`；非法转换 409；revoked 终态 |
| ORG-06 | 账号登记 | `subscription`/`api` 分账；句柄格式；零明文 |
| ORG-07 | 账号审批 | 仅 governor；approve/reject/revoke；非 pending 再决 409 |
| ORG-08 | 额度策略 | 默认级与部门级并存；解析优先部门级 |
| ORG-09 | 消耗账本 | 正数、日/月聚合、append-only |
| ORG-10 | 评估放行 | 全配置命中 `allowed=true`、空 warnings/reasons |
| ORG-11 | 软告警 | `quota_soft_limit_exceeded` warning 且 `allowed=true` |
| ORG-12 | 硬熔断 | `quota_hard_limit_exceeded` reason 且 `allowed=false` |
| ORG-13 | 存量兼容 | 无治理项目 `allowed=true` + 三条 `*_missing` warning |
| ORG-14 | 评估只读 | 前后 usage 计数不变；仅 `governance.evaluated` 审计 |
| ORG-15 | 评估超编预警 | 事后调低编制 → `allowed=true`，`department_cap_exceeded` 仅在 `warnings` |
| NEG-ORG-01 | 路径级跨项目 | 访问/提交他项 department/roster/account/quota/evaluate-dispatch 路径 → 404 `not_found`（governor 除外） |
| NEG-ORG-01B | 评估请求体跨项目 id | 本项成员传他项 roster/account id → HTTP 200 + `allowed=false` + `agent_roster_missing`/`account_entry_missing`，不 404 |
| NEG-ORG-02 | 越权 | developer/tester/worker 写治理 → 403 |
| NEG-ORG-03 | 403 顺序 | 同键回放仍先 403 |
| NEG-ORG-04 | 幂等 | 缺键 422；同键异体 409 |
| NEG-ORG-05 | 超编 | 409 `department_cap_exceeded`，整笔不落库 |
| NEG-ORG-06 | 终态 | revoked 再操作 409 |
| NEG-ORG-07 | 凭据 | 非句柄/疑似凭据 422；不落库、不回显 |
| NEG-ORG-08 | 档位 | `tier_not_allowed` |
| NEG-ORG-09 | append-only | UPDATE/DELETE 触发 ABORT |
| NEG-ORG-10 | 并发 CAS | 并发 CAS `stale_version`；两个 roster 并发认证仅一个成功（`org_departments` 行 CAS 互斥），不超编 |
| MIG-ORG-01 | 012 结构 | 6 表/2 触发器；`migrations=12`；schema 012 |
| MIG-ORG-02 | 既有迁移不变 | `001`–`011` checksum 零变化 |
| MIG-ORG-03 | 断言同步 | 42 行断言与 4 个动态文件；009/010/011 保留 |
| REG-ORG-01 | 零退化 | 既有 250 项全绿（哈基米侧全量） |

## 6. 证据与命令

编码阶段（ST6-S1-02 起）逐步记录：

```text
python -B -m py_compile <全部改动/新增 .py>
python -B -m ruff check --no-cache control_plane tests/stage6_org_governance
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git --no-optional-locks diff --check
```

- 每步回报退出码、关键输出与 `git status --short`。
- pytest 全量由哈基米侧统一执行；本方只在被点名时运行指定套件。
- 证据标签：转写回执 `[文档依据·未实测]`；真实供应商/付费/额度探测 `[需开发]`/`[待验证]`。

## 7. 依赖顺序与风险

- 顺序：01 → 02 →（03、05 可并行）→ 04 → 06 → 07 → 08。
- 风险：§4 断言连锁遗漏导致既有回归失败；评估未配置维度误阻断存量项目；凭据扫描遗漏导致明文落库。对应缓解见子 PRD §8。
- 准入前置：Grok 对子 PRD 与 §4 清单复核通过后才可进入 ST6-S1-02。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：ST6-S1-01～08 拆解、迁移断言清单、测试设计 ORG/NEG/MIG/REG、静态检查集 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 4 项硬性意见返工：① 迁移断言总账 30 改 + 12 新增 = 42 行（另 1 行函数名）；② `department_cap_exceeded` 仅认证写接口 409、评估仅 warning；③ 路径级跨项目 404 与评估请求体他项 id 的 200 + `*_missing` 统一；④ 认证入岗 `org_departments` 行 CAS + roster CAS | 待二次准入；不改变现有实现 |
