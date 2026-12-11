# Phase 6 治理与完整工程交付最小契约冻结（P6 首批 · FROZEN）

- **状态**：`FROZEN`（2026-12-11 经 `grok` 第 2 轮独立只读复审 PASS，`P0=0, P1=0, P2=0`，原审定稿 R3 SHA-256 `b7a6db166ec704349c261b031a5189197d54ddfc114e0f8757682dd13d118ec1`；总管仅执行状态切换为 `FROZEN` 并登记 `docs/governance/BASELINE_MANIFEST.json`，未改动任何技术契约条文）
- **基线**：C27 `b7ff6743096b1d0c48f65f848217ca4d2655c995`（`v2.2-migration`），Phase 5 本地工程退出门禁已关闭并获 grok 第 4 轮只读复审 PASS（P0=0/P1=0/P2=0）
- **范围**：CORE-007（Git/Merge Gate）、CORE-008（独立刑部验收）、CORE-009（Bug 闭环）、CORE-010（构建发布回滚 R0–R3）、CORE-011（礼部 Skill S1–S3）、CORE-014（完整账号池与额度策略）、CORE-015/CORE-020（理藩院工具/MCP 授权与权限负向）、E2E-G（交付治理）
- **生效前置**：本契约已完成独立冻结复审；`022` 迁移落盘与 P6-S1 编码须待 `grok` 核证 `TR-P6-MIGRATION-ASSERTIONS-001` 与本批治理登记通过后启动，在实现与独立验收通过前，Phase 6 全部能力维持 `[需开发]`。

---

## 0. 文档控制、权威依据与继承约束

### 0.1 权威顺序

本契约不替代 Master PRD；冲突时按仓库 `AGENTS.md` 权威顺序处理：

1. 合法治理者授权与已确认决议
2. 已批准的 Master PRD 当前版本
3. 经授权的项目策略与正式 TaskRevision
4. 子 PRD / 技术设计
5. Agent 的即时计划与聊天输出

### 0.2 权威依据

- `Plan/Imperial_Harness_Master_PRD_V2.2(1).docx` §3（动态任务与交付链、M/R 分级）、§7（授权、原子预算与执行点鉴权）、§9（GUI-012–018 治理与交付视图）、§10（CORE-001–020）、§13（Phase 6 里程碑）、§14（E2E-G 交付治理）。
- `Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx` Phase 6（逻辑部门、完整账号池与额度策略、M/R、GitHub 可信准入、Bug/构建发布回滚、Skill；退出证据为真实 PR/CI 证据与自动合并、目标版本复测、发布回滚、完整额度治理、S1–S3 和权限负向）与「关键阻断与处置」（外部保护未解决则阻断依赖真实保护的验收）。
- `docs/adr/ADR-08_FINAL.md` §1.4（D/M/R 正交保留）、§1.5（验收要求）、§5.2（五类外部适配边界与内部核心模块禁 `Protocol` / `ABC`，共享同一 SQLite 事务）、§5.3（安全不变量不可绕过）、§5.4（不引入动态插件微内核）。
- `docs/adr/ADR-09_FINAL.md` §1（Phase 6 承接真实外部分支保护 + Merge Gate 验收，未通过不得进入 Phase 7）、§2（`DEFERRED_TO_PHASE_6` 不写 PASS、不以 `[实测]` 冒充）。
- `docs/standards/v2.2-coverage-matrix.md` §2（CORE-007/008/009/010/011/014/015/020 现行缺口）、§3（E2E-G）、§8/§9（ADR-08/09 增量映射）。
- `evidence/phase0/git-protection.md`：私有个人仓库 `branches/main/protection` 与 `rulesets` 均为 HTTP 403，需 GitHub Pro 或改托管；Phase 6 前不得宣称外部保护已生效。
- 现行迁移：`migrations/004_xingbu_acceptance.sql`、`005_admission_dispatch.sql`、`006_git_merge_cabinet.sql`、`009_multimodule_ci_merge_tier.sql`、`010_bug_lifecycle_ledger.sql`、`011_release_rollback_ledger.sql`、`012_org_governance_ledger.sql`、`013_knowledge_skill_ledger.sql`、`014`–`021`。
- 现行实现：`control_plane/adapters/boundaries.py`、`kernel_guard.py`、`xingbu.py`、`git_adapter.py`、`bugs.py`、`release.py`、`knowledge.py`、`org_governance.py`、`admission.py`、`cabinet.py`、`service.py`、`api.py`。

### 0.3 继承约束（不可放宽）

- 沿用 `Deterministic First`、`Harness First`、`Memory as Infrastructure`、`Capability Integrity`、`Minimum Governance Overhead`。
- `D1–D4` / `M1–M3` / `R0–R3` 正交保留，不得合并；固定 `T1–T4` 不参与运行时准入。
- 身份认证、RBAC / Task Mandate、多维原子预算、Lease / Fencing、账本事务一致性、执行点鉴权、Merge Gate 与审计为强制边界；任何治理、发布、Skill 或工具授权不得绕过、禁用或拆散。
- 共享同一中央 SQLite 事务上下文；不引入独立消息数据库、独立图数据库、动态插件微内核或常驻审批 Agent。
- 内部核心模块（含 `Merge Gate`、`xingbu`、`git_adapter`、`bugs`、`release`、`org_governance`、`admission`、`cabinet`）保持标准 Python 包结构，**不得**新增 `Protocol` / `ABC` / `ABCMeta` 子类或伪接口转发层；仅 ADR-08 §5.2 明列的 5 类外部适配边界可定义 `Protocol`。
- `001`–`021` 迁移零改写；Phase 6 若确需新表/旁表，仅新增单份纯追加 `migrations/022_phase6_governance_delivery.sql`，且不得 `ALTER` / `DROP` 既有列、索引或触发器。
- 不恢复摄政，不强制部门串行；部门仅保留为逻辑职责与当前负载视图，保留礼部 Skill 与理藩院工具授权。

### 0.4 本轮「冻结」与「非冻结」边界

| 类别 | 本轮冻结 | 非本轮冻结（后续实测/技术设计） |
| --- | --- | --- |
| 迁移 | `022` 六张旁表的列/约束/索引/触发器蓝图；`TR-P6-MIGRATION-ASSERTIONS-001` 门禁 | 真实 SQLite 文件大小、WAL 调参 |
| Git/CI | 隔离 Worktree、HEAD SHA 强绑定、可信 CI 证据、M1–M3 分级、刑部独立验收、旧 SHA/自批/伪证据拒绝 | 真实 GitHub API 调用参数、限流与重试 |
| Bug/发布 | `BugReport → BugCase → FixTask → 目标版本复测 → 关闭/重开`；R0–R3 构建哈希/签名/环境/回滚 | 真实 CI 构建环境、KMS 签名服务、真实部署目标 |
| Skill/Tool | Skill 版本/S1–S3 审核/发布/回滚；Tools/MCP 注册与 Task Mandate 执行点鉴权 | 具体 MCP 服务器、Skill 生成模型与提示词 |
| 账号/额度 | 账号池/额度策略/统计与 `016` 原子预留协同；逻辑部门收敛 | 真实供应商额度读取、真实计费对账 |
| 外部保护 | 真实外部分支保护 + Merge Gate 为 Phase 6 退出强制前置 | 套餐升级金额、托管迁移方案、所有者裁决时点 |

### 0.5 五态证据标签（全文强制）

统一使用 `[实测]`、`[文档依据·未实测]`、`[需开发]`、`[暂不可行]`、`[待验证]`。本契约已冻结（`FROZEN`），除明确引用的既有代码事实标 `[文档依据·未实测]` 外，Phase 6 能力一律 `[需开发]`；不得把契约文字当作已实现，不得把本地确定性模拟写成真实远端验收。

---

## 1. 范围、CORE 映射与既有资产整合

### 1.1 CORE / E2E 映射（冻结）

| CORE / E2E | Phase 6 交付 | 既有资产（复用优先） | 本轮状态 |
| --- | --- | --- | --- |
| CORE-007 Git 与受控合并 | 隔离 Worktree、HEAD SHA 强绑定、M1–M3 Merge Gate、真实 PR/CI 证据入口、旧 SHA 拒绝 | `006` `git_deliveries` / `merge_records`；`009` 多模块规则、`ci_check_results`、`merge_approvals`；`cabinet.create_delivery` / `create_merge`；`git_adapter` | `[需开发]` |
| CORE-008 独立刑部验收 | 开发/验收主体隔离、失败返工、新证据复验、禁止自批 | `004` `acceptance_reviews`；`009` `review_layer_results`；`xingbu.submit_acceptance` / `evaluate_merge_gate` / `check_merge_gate` | `[需开发]` |
| CORE-009 Bug 自动闭环 | `BugReport → BugCase（去重）→ FixTask → 目标版本独立复测 → 关闭/重开` | `010` 四表；`bugs.create_report` / `dispatch_fix_task` / `submit_retest` / `close_case` / `reopen_case` | `[需开发]` |
| CORE-010 构建发布回滚 | R0–R3 构建哈希/签名、环境部署、回滚、R3 最高管理员审批 | `011` 五表；`release.create_build` / `verify_build` / `deploy` / `rollback` | `[需开发]` |
| CORE-011 知识记忆与 Skill | Skill 版本/引用、S1–S3 安全审核/发布/回滚 | `013` `skills` / `skill_versions` / `skill_review_events` / `knowledge_skill_refs`；`knowledge.*`；`adapters.boundaries.LedgerSkillProvider` | `[需开发]` |
| CORE-014 账号池与额度 | 完整账号池、额度策略、统计、撤销，与 `016` 原子预留协同 | `012` 四表；`016` 预算四表；`org_governance.*` | `[需开发]` |
| CORE-015 / CORE-020 | 工具/MCP 注册、受控凭据、Task Mandate 执行点鉴权、权限负向 | `014` `task_mandates`；`adapters.boundaries.GuardedToolMcpGateway`；`service.authorize_execution_point` | `[需开发]` |
| E2E-G 交付治理 | 真实 PR/CI、独立审查、M/R 负向、目标版本复测、测试环境发布与回滚 | 上述 CORE-007–010 全链 | `[需开发]`；真实远端部分 `[暂不可行]`/`[待验证]` |

### 1.2 既有部门资产整合（冻结）

Phase 6 将吏/户/兵部既有台账整合进 Runtime Registry / Scheduler / Atomic Budget / Mandate，不另建第二套：

| 既有部门资产 | 整合目标 | 保留边界 |
| --- | --- | --- |
| 吏部 `org_departments` / `org_agent_rosters` / `org_certification_events` / `capability_evidence_records` | Runtime Registry 的职责视图与认证证据；准入仍由 `agent_profiles` + `runtime_capability_admissions` 决定 | 不把部门画像当固定人员编制或常驻 LLM 名单；不恢复摄政 |
| 户部 `account_pool_entries` / `quota_policies` / `quota_usage_ledger` | Atomic Budget 的账号与额度策略源；硬约束仍由 `016` 原子预留执行 | 账号条目只存 `credential_ref`，不存明文凭据 |
| 兵部 `execution_channels` / `admission_decisions` / `sub_prd_admissions` | Scheduler 的候选通道与准入账本；调度仍由 `worker_pool_queue` + Lease/Fencing 执行 | 不把 `execution_channels` 当独立调度器 |
| 礼部 `skills` / `skill_versions` / `skill_review_events` | Skill Provider 的版本与审核治理 | 保留 S1–S3；Skill 不得扩大工具/数据权限 |
| 理藩院（工具/MCP） | `GuardedToolMcpGateway` + 新增工具注册/授权旁表 | 执行点鉴权必须叠加 Task Mandate，不新建权限模型 |
| 刑部 `acceptance_reviews` / `review_layer_results` | 独立验收与 Merge Gate 前置 | 开发/验收主体隔离，禁止自批 |
| 内阁 `cabinet_reports` | 交付/阻塞回奏 | 不建第二套通知系统 |

### 1.3 逻辑部门收敛与取消强制串行（冻结）

1. `org_departments` 仅表示逻辑职责、当前负载与认证边界，**不是**调度前置条件；未配置部门的项目允许正常调度，`evaluate_dispatch` 仅返回 `department_governance_missing` 警告，不阻断。
2. 仅当调用方显式传入 `department_key` 时，才校验部门存在、启用、`allowed_tiers` 与认证状态；`allowed_tiers` 为 `schemas.py` 的 `ModelTier = Literal["D1", "D2", "D3", "D4"]`（难度/预算层级，非已取消的 `T1–T4` 综合能力等级），显式越界返确定性 403/409。
3. 禁止恢复“摄政”或“所有任务必须按部门串行”的旧路径；低复杂任务不强制跨部门串行（PRD §3.2）。
4. 部门治理不得降低或绕过 `016` 原子预算、Lease/Fencing、Mandate 与 Merge Gate；任何部门调整不扩大工具、数据、预算或 M/R 审批权限。

### 1.4 不造第二套体系（冻结）

- Git 交付/合并、刑部验收、Bug、发布、Skill、账号、额度、工具授权全部复用既有主键与账本；新增旁表只承载当前无既有落点的“真实外部证据”、“工具授权状态”与“Bug 目标版本绑定（含 CAS 落点）”。
- `delivery_id` / `merge_id` / `bug_case_id` / `fix_task_id` / `build_id` / `skill_id` / `tool_registry_id` / `task_id` / `revision_id` / `mandate_id` 全部引用既有主键，不另造平行 ID。

---

## 2. 架构边界（ADR-08 §5.2）

### 2.1 五类显式可替换外部适配边界（冻结）

仅以下五类允许 `Protocol` / `ABC`，并与 `control_plane/adapters/boundaries.py` 的冻结注册表一一对应：

1. `Executor Adapters`（`ExecutorAdapterProtocol`）
2. `Tools / MCP`（`ToolMcpGatewayProtocol`）
3. `Skills`（`SkillProviderProtocol`）
4. `Git / CI Adapter`（`GitCiAdapterProtocol`）
5. `LLM / Model Client`（`ModelClientProtocol`）

替换适配实现不得绕过权限、预算、Merge Gate、Lease/Fencing、审计或数据库原子事务；`AdapterRegistry` 启动后不可变，缺失槽位或签名不兼容立即 `invalid_adapter_contract` / `mandatory_service_unavailable` 阻断。

### 2.2 内部核心模块（冻结）

`Ledger`、`RBAC / Mandate`、`Budget Engine`、`Lease / Fencing`、`Scheduler`、`Event Engine`、`Memory Engine`、`Watchdog`、`Merge Gate` 及 Phase 6 新增的 `remote_ci_evidence` / `branch_protection_evidence` / `skill_security_reviews` / `tool_registry` 服务均属内部核心：

- **严禁**新增 `Protocol` / `ABC` / `ABCMeta`、动态装配层或无意义接口转发层。
- 保持标准 Python 包结构（`control_plane/<domain>.py`），组合复用统一走 `_xxx_in_tx` 内部 helper，例如 `_target_release_for_case_in_tx`、`_reserve_budget_with_governance_in_tx`、`_trusted_ci_evidence_in_tx`。
- 内部 helper 只能在同一 SQLite 事务内被既有写入口调用，不得自行开启第二事务。

### 2.3 事务与并发（冻结）

- 所有写路径复用 `service.database.session()` / `service._immediate_write_session()`；文件型 SQLite **禁止**在持写锁事务内开第二连接写 `audit_events` 或 `_record_rejection`。
- **禁止嵌套自带 `begin()` 的写事务**：外层已进入写事务时，内层 helper 只接受 `session` 参数，不得调用 `session.begin()`。
- 所有状态推进使用 `version` CAS；`rowcount != 1` 返回 `stale_version` / `*_stale` 409，零脏写。
- 幂等统一复用 `service._idempotent`；同键同载荷回放 `deduped`，同键异载荷 `idempotency_conflict` 409。

### 2.4 `kernel_guard.py` 中 `event_engine` / `memory_engine` 归属策略（冻结）

- `DEFAULT_REQUIRED_COMPONENTS` 保持 Phase 5 既有九项（含 `watchdog`）；`DEFERRED_STAGE_COMPONENTS` 当前为 `{"event_engine", "memory_engine"}`，Phase 6 契约**不得静默漂移**。
- Phase 6 不将 `event_engine` / `memory_engine` 擅自移入强制组件；如确需挂载，须由正式 TaskRevision 单独批准，并保留既有 503 `mandatory_service_unavailable` 语义测试。
- 现有 `EventRuntimeService` / 记忆服务可被 Phase 6 业务路径调用，但“服务存在”不等于“kernel guard 强制组件已挂载”；不得以调用成功冒充内核强制项已完成。
- `Merge Gate` 已是强制组件（`merge_records` 表自检）；Phase 6 新增的远端 CI / 分支保护证据表只作为其证据源，不新增 kernel 组件名。

### 2.5 启动与失败策略（冻结）

- 迁移失败、适配器注册表不合规、核心组件缺失、绕过标志（`IMPERIAL_SKIP_MERGE_GATE` 等）任一成立即 Fail-Closed；不得为通过测试而关闭守卫。
- 真实外部分支保护不可用时，相关 Merge Gate 证据链返回明确“未核验”，不返回绿色；该阻断不阻止本地确定性控制面切片继续开发。

---

## 3. 数据库迁移蓝图（零改写 `001`–`021`）

### 3.1 落盘门禁（冻结）

1. `001`–`021` 原字节零改写；`022` 为**单份纯追加**迁移，仅由 P6-S1 引入。
2. `022` 落盘前须由总管签发 `TR-P6-MIGRATION-ASSERTIONS-001`，明确：新表清单、索引/触发器断言、旧表零变化断言、迁移升降级白名单。
3. **严禁** `ALTER TABLE ... ADD COLUMN`、`DROP COLUMN`、`DROP TABLE`、修改既有 CHECK、重命名既有索引或触发器；不得与 `001`–`021` 任何既有约束冲突。
4. 全部外键 `ON DELETE RESTRICT`；`PRAGMA foreign_keys=1` 由迁移框架统一。
5. 迁移断言至少包括：`integrity_check=ok`、`foreign_keys=1`、`schema_migrations` 含 `022`、`001`–`021` 校验和不变、新表/索引/触发器存在、重复应用幂等。

### 3.2 新增表清单与职责（冻结）

| 新增表 | 唯一职责 | 复用/不复制 |
| --- | --- | --- |
| `remote_ci_evidence` | 真实 PR/CI 运行证据（provider、run_id、head_sha、结论、证据哈希） | 不替代 `ci_check_results` 的本地检查；不复制 delivery/task 身份 |
| `branch_protection_evidence` | 真实外部分支保护核验记录（protected、必需检查、HTTP 状态、结论） | 不复制 GitHub 配置；不以本地 Git 钩子冒充 |
| `skill_security_reviews` | Skill S1–S3 安全审核证据 | 不替代 `skill_review_events` 状态迁移；不复制 Skill 版本正文 |
| `tool_registry_entries` | Tools/MCP 注册、风险级别、受控 `credential_ref`、允许范围 | 不存明文凭据；不复制 agent profile 权限 |
| `tool_authorization_grants` | Task Mandate 绑定的工具授权状态与撤销 | 不替代 `task_mandates`；不新建权限模型 |
| `bug_target_releases` | `BugCase` 修复轮次的目标版本绑定（`fix_task_id` / `fix_round` / `delivery_id` / 可选 `release_build_id` / `version_tag` / `verified_head_sha` / `target_env`），承载 `expected_version` CAS 落点 | 不替代 `bug_cases` 状态列；不复制 `release_builds` 正文；每轮每环境一次绑定，变更必须新轮次 |

**不新增**的表及理由：发布环境复用 `011`；账号/额度复用 `012`/`016`；刑部验收复用 `004`/`009`；Bug 报告/修复任务/复测记录复用 `010` 四表，仅目标版本绑定需 `bug_target_releases` 旁表承载 CAS 与查询。若冻结时确认某表可由既有表完全承载，总管可在 `TR-P6-MIGRATION-ASSERTIONS-001` 中裁减；但**不得新增本清单以外的 022 表**。

### 3.3 `022` 完整 DDL 蓝图（纯追加）

> 以下为契约级蓝图，本轮**不落盘 `.sql`**。所有时间字段沿用既有 ISO-8601 UTC 文本；所有 `*_json` 为严格 JSON 文本。

#### 3.3.1 `remote_ci_evidence`

```sql
CREATE TABLE remote_ci_evidence (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    head_sha TEXT NOT NULL,
    provider TEXT NOT NULL,
    run_id TEXT NOT NULL,
    check_name TEXT NOT NULL,
    conclusion TEXT NOT NULL,
    exit_code INTEGER,
    pr_number INTEGER,
    evidence_url TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)
           AND head_sha NOT GLOB '*[^0-9a-f]*'),
    CHECK (provider IN ('github_actions', 'gitea_actions', 'gitlab_ci', 'local_deterministic')),
    CHECK (conclusion IN ('success', 'failure', 'neutral', 'cancelled', 'skipped')),
    CHECK (length(trim(run_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(check_name)) BETWEEN 1 AND 200),
    CHECK (pr_number IS NULL OR pr_number > 0),
    CHECK (length(trim(evidence_url)) BETWEEN 1 AND 1000),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (conclusion != 'success' OR (exit_code IS NOT NULL AND exit_code = 0)),
    CHECK (conclusion NOT IN ('failure', 'cancelled')
           OR (exit_code IS NOT NULL AND exit_code != 0)),
    UNIQUE (project_id, delivery_id, check_name, head_sha, run_id)
);
CREATE INDEX idx_remote_ci_evidence_delivery
    ON remote_ci_evidence(delivery_id, head_sha, check_name);
CREATE INDEX idx_remote_ci_evidence_task
    ON remote_ci_evidence(task_id, created_at);
CREATE TRIGGER trg_remote_ci_evidence_no_update
BEFORE UPDATE ON remote_ci_evidence
BEGIN SELECT RAISE(ABORT, 'remote_ci_evidence is append-only'); END;
CREATE TRIGGER trg_remote_ci_evidence_no_delete
BEFORE DELETE ON remote_ci_evidence
BEGIN SELECT RAISE(ABORT, 'remote_ci_evidence is append-only'); END;
```

约束说明：`provider='local_deterministic'` 只证明本地确定性检查，**不得**当作真实远端 CI PASS；Phase 6 退出强制项要求 `provider IN ('github_actions','gitea_actions','gitlab_ci')` 且 `conclusion='success'`。

#### 3.3.2 `branch_protection_evidence`

```sql
CREATE TABLE branch_protection_evidence (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    provider TEXT NOT NULL,
    repo_ref TEXT NOT NULL,
    branch TEXT NOT NULL,
    protected INTEGER NOT NULL,
    required_checks_json TEXT NOT NULL DEFAULT '[]',
    ruleset_ref TEXT,
    http_status INTEGER,
    verdict TEXT NOT NULL,
    reason_code TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    verified_at TEXT NOT NULL,
    CHECK (provider IN ('github', 'gitea', 'gitlab')),
    CHECK (length(trim(repo_ref)) BETWEEN 1 AND 200),
    CHECK (length(trim(branch)) BETWEEN 1 AND 200),
    CHECK (protected IN (0, 1)),
    CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    CHECK (verdict IN ('protected', 'unprotected', 'unverifiable', 'blocked')),
    CHECK (verdict != 'protected' OR (protected = 1 AND http_status IS NOT NULL AND http_status = 200)),
    CHECK (verdict != 'unprotected' OR (protected = 0 AND http_status IS NOT NULL AND http_status = 200)),
    CHECK (verdict != 'unverifiable' OR (protected = 0 AND http_status IS NOT NULL AND http_status IN (401, 403, 404))),
    CHECK (verdict != 'blocked' OR (protected = 0 AND (http_status IS NULL
           OR http_status = 429 OR http_status BETWEEN 500 AND 599))),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(evidence_ref)) BETWEEN 1 AND 1000)
);
CREATE INDEX idx_branch_protection_evidence_project
    ON branch_protection_evidence(project_id, provider, branch, verified_at);
CREATE TRIGGER trg_branch_protection_evidence_no_update
BEFORE UPDATE ON branch_protection_evidence
BEGIN SELECT RAISE(ABORT, 'branch_protection_evidence is append-only'); END;
CREATE TRIGGER trg_branch_protection_evidence_no_delete
BEFORE DELETE ON branch_protection_evidence
BEGIN SELECT RAISE(ABORT, 'branch_protection_evidence is append-only'); END;
```

约束说明：非 200 状态码映射与服务层 1:1 严密，无死角：

- `200 + protected=1` → `protected`；`200 + protected=0` → `unprotected`。
- `401` / `403` / `404` → `unverifiable`（无权读取或不支持，事实未核验）。
- `429` / `5xx` → `blocked`（限流或服务端故障，暂时无法核验）；网络异常/超时无可用 HTTP 状态时 `http_status=NULL` 且落 `blocked`。
- 其余状态码（如 `3xx`、`200` 之外的 `2xx`、`4xx` 中非 401/403/404）一律 `validation_error`(422)，不落库。
- 任何非 `protected` 结论都不得被 Merge Gate 当作绿色；真实保护未验证时 Merge Gate 必须拒绝或明确挂起。

#### 3.3.3 `skill_security_reviews`

```sql
CREATE TABLE skill_security_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE RESTRICT,
    skill_version_no INTEGER NOT NULL,
    review_level TEXT NOT NULL,
    verdict TEXT NOT NULL,
    findings_json TEXT NOT NULL DEFAULT '[]',
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    reviewer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (skill_version_no >= 1),
    CHECK (review_level IN ('S1', 'S2', 'S3')),
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(evidence_ref)) BETWEEN 1 AND 1000),
    CHECK (verdict != 'failed' OR length(trim(findings_json)) > 2),
    FOREIGN KEY (skill_id, skill_version_no)
        REFERENCES skill_versions(skill_id, version_no) ON DELETE RESTRICT,
    UNIQUE (project_id, skill_id, skill_version_no, review_level)
);
CREATE INDEX idx_skill_security_reviews_skill
    ON skill_security_reviews(skill_id, skill_version_no, review_level);
CREATE TRIGGER trg_skill_security_reviews_no_update
BEFORE UPDATE ON skill_security_reviews
BEGIN SELECT RAISE(ABORT, 'skill_security_reviews is append-only'); END;
CREATE TRIGGER trg_skill_security_reviews_no_delete
BEFORE DELETE ON skill_security_reviews
BEGIN SELECT RAISE(ABORT, 'skill_security_reviews is append-only'); END;
```

约束说明：S1 为确定性自动校验，S2 为隔离环境安全验证，S3 为高风险人类授权；S3 的 `reviewer_actor_id` 必须为 `supreme_governor`（服务层强制，表级不复制角色模型）。审核证据通过组合外键 `(skill_id, skill_version_no)` 绑定既有 `013` `skill_versions(skill_id, version_no)` 的 `UNIQUE` 约束，只保证“审查的版本真实存在”，**不保证同版本同级别唯一**。同一 `(project_id, skill_id, skill_version_no, review_level)` 只能存在一条审核证据，由 `UNIQUE (project_id, skill_id, skill_version_no, review_level)` 与 append-only 触发器共同保证，杜绝另一审核人对同版本同级别补插 `passed`。`failed` 后返工**必须**通过既有 `knowledge.add_skill_version` 递增 `version_no` 生成新版本再审，严禁原地复用旧 `version_no` 覆盖或换人“补考”。

#### 3.3.4 `tool_registry_entries`

```sql
CREATE TABLE tool_registry_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    tool_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    tool_kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    scopes_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    status_reason TEXT,
    decided_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    decided_at TEXT,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(tool_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 200),
    CHECK (tool_kind IN ('tool', 'mcp')),
    CHECK (length(trim(provider)) BETWEEN 1 AND 100),
    CHECK (risk_level IN ('low', 'medium', 'high')),
    CHECK (length(trim(credential_ref)) BETWEEN 1 AND 200),
    CHECK (status IN ('pending', 'approved', 'disabled', 'revoked')),
    CHECK (status != 'revoked' OR (status_reason IS NOT NULL
           AND length(trim(status_reason)) >= 8)),
    CHECK (version >= 1),
    CHECK (
        (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (status = 'approved' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
        OR (status IN ('disabled', 'revoked'))
    ),
    UNIQUE (project_id, tool_key)
);
CREATE INDEX idx_tool_registry_entries_project
    ON tool_registry_entries(project_id, tool_kind, status);
CREATE TRIGGER trg_tool_registry_entries_immutable
BEFORE UPDATE ON tool_registry_entries
FOR EACH ROW
WHEN NEW.id IS NOT OLD.id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.tool_key IS NOT OLD.tool_key
  OR NEW.tool_kind IS NOT OLD.tool_kind
  OR NEW.provider IS NOT OLD.provider
  OR NEW.risk_level IS NOT OLD.risk_level
  OR NEW.credential_ref IS NOT OLD.credential_ref
  OR NEW.scopes_json IS NOT OLD.scopes_json
  OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.status IS NOT OLD.status AND NOT (
      (OLD.status = 'pending' AND NEW.status IN ('approved', 'disabled', 'revoked'))
      OR (OLD.status = 'approved' AND NEW.status IN ('disabled', 'revoked'))
      OR (OLD.status = 'disabled' AND NEW.status IN ('approved', 'revoked'))
  ))
  OR (OLD.decided_by IS NOT NULL AND (NEW.decided_by IS NULL OR NEW.decided_at IS NULL))
BEGIN SELECT RAISE(ABORT, 'tool_registry_entries transition is invalid'); END;
CREATE TRIGGER trg_tool_registry_entries_no_delete
BEFORE DELETE ON tool_registry_entries
BEGIN SELECT RAISE(ABORT, 'tool_registry_entries cannot be deleted'); END;
```

约束说明：`credential_ref` 只保存引用（如受控密钥库键名），不得保存明文；注册与启用分离，`pending → approved` 必须由 SUPREME 审批并写 `decided_by` / `decided_at`；状态字段统一采用 `decided_by` / `decided_at` 命名（对齐既有 `012` `account_pool_entries`），未审批的 `pending → disabled/revoked` 不要求审批人，避免 CHECK 与状态机互相矛盾。`revoked` 必须有 `status_reason` 且 `length(trim(status_reason)) >= 8`。`provider` / `risk_level` / `credential_ref` / `scopes_json` 为不可变列：变更允许范围或风险级别**必须**先撤销（`revoked`，写原因）再重新注册新行并走 SUPREME 审批，不得原地扩权。触发器额外保证 `disabled` / `revoked` 不得清空已存在的 `decided_by` / `decided_at`，保留审批溯源。

#### 3.3.5 `tool_authorization_grants`

```sql
CREATE TABLE tool_authorization_grants (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    tool_registry_id TEXT NOT NULL REFERENCES tool_registry_entries(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    action TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    granted_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    granted_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    revoked_at TEXT,
    revoke_reason TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(action)) BETWEEN 2 AND 64),
    CHECK (status IN ('active', 'revoked', 'expired')),
    CHECK (version >= 1),
    CHECK (
        (status = 'revoked'
         AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL
         AND length(trim(revoke_reason)) >= 8)
        OR (status != 'revoked'
            AND revoked_by IS NULL AND revoked_at IS NULL
            AND revoke_reason IS NULL)
    )
);
CREATE UNIQUE INDEX uq_active_tool_grant
    ON tool_authorization_grants(
        project_id, tool_registry_id, task_id, action,
        IFNULL(agent_instance_id, ''), IFNULL(session_id, ''))
    WHERE status = 'active';
CREATE INDEX idx_tool_authorization_grants_task
    ON tool_authorization_grants(task_id, status);
CREATE INDEX idx_tool_authorization_grants_mandate
    ON tool_authorization_grants(mandate_id, status);
CREATE TRIGGER trg_tool_authorization_grants_immutable
BEFORE UPDATE ON tool_authorization_grants
FOR EACH ROW
WHEN NEW.id IS NOT OLD.id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.tool_registry_id IS NOT OLD.tool_registry_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.mandate_id IS NOT OLD.mandate_id
  OR NEW.agent_instance_id IS NOT OLD.agent_instance_id
  OR NEW.session_id IS NOT OLD.session_id
  OR NEW.action IS NOT OLD.action
  OR NEW.scope_json IS NOT OLD.scope_json
  OR NEW.granted_by IS NOT OLD.granted_by
  OR NEW.granted_at IS NOT OLD.granted_at
  OR (NEW.status IS NOT OLD.status AND NOT (
      OLD.status = 'active' AND NEW.status IN ('revoked', 'expired')
  ))
BEGIN SELECT RAISE(ABORT, 'tool_authorization_grants transition is invalid'); END;
CREATE TRIGGER trg_tool_authorization_grants_no_delete
BEFORE DELETE ON tool_authorization_grants
BEGIN SELECT RAISE(ABORT, 'tool_authorization_grants cannot be deleted'); END;
```

约束说明：`mandate_id` 非空且必须为任务有效 Mandate；调用执行点时双重复核 `grant.mandate_id` 与当前 active Mandate；`expires_at` 到期由服务层置 `expired`（仅 `active → expired` 单向）。

#### 3.3.6 `bug_target_releases`

```sql
CREATE TABLE bug_target_releases (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    bug_case_id TEXT NOT NULL REFERENCES bug_cases(id) ON DELETE RESTRICT,
    fix_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    fix_round INTEGER NOT NULL,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    release_build_id TEXT REFERENCES release_builds(id) ON DELETE RESTRICT,
    version_tag TEXT NOT NULL,
    verified_head_sha TEXT NOT NULL,
    target_env TEXT NOT NULL,
    bound_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    bound_at TEXT NOT NULL,
    CHECK (fix_round >= 1),
    CHECK (length(trim(version_tag)) BETWEEN 1 AND 200),
    CHECK (length(trim(target_env)) BETWEEN 1 AND 200),
    CHECK (length(verified_head_sha) = 40 AND verified_head_sha = lower(verified_head_sha)
           AND verified_head_sha NOT GLOB '*[^0-9a-f]*'),
    UNIQUE (project_id, bug_case_id, fix_round, target_env)
);
CREATE INDEX idx_bug_target_releases_case
    ON bug_target_releases(bug_case_id, fix_round);
CREATE INDEX idx_bug_target_releases_delivery
    ON bug_target_releases(delivery_id, verified_head_sha);
CREATE TRIGGER trg_bug_target_releases_no_update
BEFORE UPDATE ON bug_target_releases
BEGIN SELECT RAISE(ABORT, 'bug_target_releases is append-only'); END;
CREATE TRIGGER trg_bug_target_releases_no_delete
BEFORE DELETE ON bug_target_releases
BEGIN SELECT RAISE(ABORT, 'bug_target_releases is append-only'); END;
```

约束说明：一行代表“某 `BugCase` 的某修复轮次在某目标环境的一次目标版本绑定”，`(project_id, bug_case_id, fix_round, target_env)` 唯一，**不可变**；变更目标版本必须进入新修复轮次（`fix_round+1`）重建，不得原地改写。`release_build_id` 可空：允许仅按 `version_tag` + `verified_head_sha` + `target_env` 绑定，一旦填写则服务层必须同事务校验 `release_builds.version_tag` 一致、`release_builds.git_commit_sha == verified_head_sha` 且 `release_builds.project_id` 同项目。绑定成功必须同事务对 `bug_cases` 做 `version` CAS 递增，`rowcount != 1` 返 `stale_version`(409)，零脏写。

### 3.4 与 `001`–`021` 冲突自检（冻结结论）

- 表名核对：现行 `001`–`021` 共 83 张表（含 `AUTOINCREMENT` 之外的全部 `CREATE TABLE`），均不含 `remote_ci_evidence` / `branch_protection_evidence` / `skill_security_reviews` / `tool_registry_entries` / `tool_authorization_grants` / `bug_target_releases`，**零重名**。
- 列名/索引名核对：新增索引与触发器一律使用 `idx_` / `uq_` / `trg_` 前缀且以新表名或 `remote_ci` / `branch_protection` / `skill_security` / `tool_` / `bug_target` 命名，**不覆盖既有对象**。
- 约束核对：新增表只引用既有主键（`projects` / `tasks` / `git_deliveries` / `release_builds` / `bug_cases` / `skills` / `skill_versions` / `agent_identities` / `task_mandates` / `agent_instances` / `agent_sessions`），不新增 `ALTER`，不改变 `004`–`021` 的 CHECK、外键、唯一索引或触发器；`bug_target_releases` 只增强 `bug_cases` 的 CAS 语义，不新增 `bug_cases` 列。
- `022` 之后 `023+` 仍保持“一份阶段一份迁移”；不得把 Phase 6 补丁拆成多份。

---

## 4. 四大子域精确接口契约

### 4.1 公共接口纪律（冻结）

- 所有新增 HTTP 路由挂在模块级 `router = APIRouter(prefix="/api/v1")`，**禁止**在 `create_app()` 内定义业务路由；`create_app()` 只负责 `app.include_router(router)` 与内核装配。
- 所有新增写服务入口签名统一为 `def <name>(service, actor, <scope...>, *, payload: dict, idempotency_key: str | None) -> dict`；读入口签名至少包含分页参数或查询条件（如 `limit` / `offset`），并允许各入口携带自身过滤参数（如 `branch` / `tool_kind` / `status` / `period`）。
- 所有新增 Schema 继承 `BaseModel` 并声明 `model_config = ConfigDict(extra="forbid")`；字符串长度、枚举、哈希格式在 Schema 与服务层双重校验。
- 固定校验顺序：**身份预检（403）→ 形式参数/空幂等键（422）→ 项目/对象存在性与归属（404，跨项目同 404）→ 写授权 `_authorize_write`（403）→ `_idempotent` 幂等回放（同键同载荷 `deduped`；同键异载荷 `idempotency_conflict` 409）→ 业务/策略/状态/预算/CAS（403/422/409）→ 写事务**。
- 拒绝审计（`*_rejected` / `watchdog.retry_exhausted` 等）在退出写锁后以独立连接写入，禁止持写锁开第二连接。
- 所有新增 `ACTION_ROLES` 键必须在 `service.ACTION_ROLES` 中登记；未登记动作默认拒绝（`forbidden` 403）。

### 4.2 子域 A：Git/CI 可信准入与 M1–M3 Merge Gate + 独立刑部验收（CORE-007 / CORE-008 / E2E-G）

#### 4.2.1 复用与新增

- 复用：`cabinet.create_delivery` / `create_merge` / `require_current_merge_record`；`xingbu.submit_acceptance` / `evaluate_merge_gate` / `check_merge_gate`；`git_adapter.inspect_delivery_diff` / `check_merge_clean` / `execute_controlled_merge` / `run_local_module_check`；`009` 多模块规则与 `merge_approvals`。
- 新增服务入口（`control_plane/git_trust.py`，内部核心模块，无 `Protocol`）：
  - `record_remote_ci_evidence(service, actor, delivery_id, *, payload, idempotency_key)`：校验 delivery/head_sha/provider/run_id，写 `remote_ci_evidence`；`local_deterministic` 不得满足真实远端退出项。
  - `list_remote_ci_evidence(service, actor, delivery_id, *, limit, offset)`。
  - `record_branch_protection_evidence(service, actor, project_id, *, payload, idempotency_key)`：只允许 `SUPREME`；`401/403/404` 落 `unverifiable`，`429/5xx` 或网络异常（无 HTTP 状态）落 `blocked`，`200 + protected=1` 才落 `protected`；其余状态码 `validation_error`(422) 不落库（与 §3.3.2 CHECK 1:1）。
  - `list_branch_protection_evidence(service, actor, project_id, *, branch, limit, offset)`。
  - `check_trusted_merge_gate(service, actor, task_id, *, expected_revision_no, base_sha, head_sha, require_remote_ci, require_branch_protection)`：**严格只读判定**（不写审计事件、不加锁写事务、不调 `_idempotent`、无 `idempotency_key`），在既有 Merge Gate 判定结果上叠加 `remote_ci_evidence` 与 `branch_protection_evidence` 复核；真实前置未满足时 `allowed=false`，不返回绿色。若未来需要“写审计的可信门禁”入口，须另立命名（如 `evaluate_and_record_trusted_gate`）并同时冻结幂等键与审计签名，不得让本只读入口半写半读。
- 现行行为澄清（冻结）：既有 `xingbu.check_merge_gate` **不是只读入口**——`xingbu.py:891` 仍以 `with service.database.session() as session, session.begin():` 开启写事务，并在 `xingbu.py:921–936` 写入 `merge_gate.checked` 审计事件。其签名、写审计行为、错误码完全保持不动，**不改成只读**；新增的 `check_trusted_merge_gate` 是独立严格只读入口，二者语义不同，不得互相替代。
- 向后兼容（冻结）：既有 `cabinet.create_merge` 与 `xingbu.check_merge_gate` 的签名、状态机、写审计行为与错误码**不得改动**，既有 527 条回归零破坏；严格远端 CI / 分支保护校验收敛在 `check_trusted_merge_gate`，并通过显式严格开关（如 `create_merge` 的可选 `require_remote_evidence=True`，默认 `False`）在需要时强制调用，避免默认路径突变。
- 内部 helper（同一事务、无嵌套 `begin()`）：`_trusted_ci_evidence_in_tx`、`_branch_protection_ok_in_tx`、`_target_release_for_case_in_tx`（供子域 B 复用）。

#### 4.2.2 HTTP 路由（`create_app()` 前）

| 方法 | 路径 | 服务入口 |
| --- | --- | --- |
| POST | `/api/v1/git-deliveries/{delivery_id}/remote-ci-evidence` | `record_remote_ci_evidence` |
| GET | `/api/v1/git-deliveries/{delivery_id}/remote-ci-evidence` | `list_remote_ci_evidence` |
| POST | `/api/v1/projects/{project_id}/branch-protection-evidence` | `record_branch_protection_evidence` |
| GET | `/api/v1/projects/{project_id}/branch-protection-evidence` | `list_branch_protection_evidence` |
| POST | `/api/v1/tasks/{task_id}/trusted-merge-gate-check` | `check_trusted_merge_gate` |

保留既有 `POST /api/v1/tasks/{task_id}/merge-gate-check`、`/git-deliveries`、`/merge-records`、`/acceptance-reviews`、`/acceptance-reviews/{review_id}/layers` 不变。

#### 4.2.3 `ACTION_ROLES` 增量（冻结）

| 动作 | 允许 `actor_type` | 入口 |
| --- | --- | --- |
| `ci.remote.record` | SUPREME / DEVELOPER / AGENT | `record_remote_ci_evidence` |
| `ci.remote.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_remote_ci_evidence` |
| `branch.protection.record` | SUPREME | `record_branch_protection_evidence` |
| `branch.protection.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_branch_protection_evidence` |
| `merge.trusted.check` | SUPREME / DEVELOPER / TESTER | `check_trusted_merge_gate` |

约束：仍叠加项目成员、Task Mandate、可见性与对象归属；`WORKER` 不得记录证据或执行可信 Merge Gate 检查；`restricted_test` 对 `WORKER` 一律 404。

#### 4.2.4 Schema（全部 `extra="forbid"`）

| Schema | 关键字段 |
| --- | --- |
| `RemoteCiEvidenceCreate` | `head_sha` 40 位小写 hex；`provider` ∈ `github_actions/gitea_actions/gitlab_ci/local_deterministic`；`run_id` 1–200；`check_name` 1–200；`conclusion` 枚举；`exit_code` 0–255 可空；`pr_number` 可空正数；`evidence_url` 1–1000；`evidence_sha256` 64 位小写 hex；`idempotency_key` 非空 |
| `BranchProtectionEvidenceCreate` | `provider` ∈ `github/gitea/gitlab`；`repo_ref` / `branch` 1–200；`protected` 布尔；`required_checks` 列表；`ruleset_ref` 可空；`http_status` 100–599 **可空**（网络/超时故障无状态时为空，落 `blocked`）；`verdict` ∈ `protected/unprotected/unverifiable/blocked`；`evidence_ref` / `evidence_sha256` 非空且哈希合规；`idempotency_key` 非空 |
| `TrustedMergeGateRequest` | `expected_revision_no` ≥1；`base_sha` / `head_sha` 40 位小写 hex；`require_remote_ci` 布尔默认 `true`；`require_branch_protection` 布尔默认 `true`；**无 `idempotency_key`**（只读判定） |

`TrustedMergeGateRequest` 为只读请求体，路由与 `xingbu.check_merge_gate` 一致不接受 `Idempotency-Key`；`RemoteCiEvidenceCreate` / `BranchProtectionEvidenceCreate` 为写入口，必须携带非空 `Idempotency-Key` 并走 `_idempotent`。

#### 4.2.5 状态与判定（冻结）

- 交付链逻辑状态：`delivery_created → ci_evidence_recorded → merge_gate_allowed → merged`；不新增 delivery 状态列，状态由证据表与 `merge_records` 派生。
- Merge Gate 判定顺序：`stale_revision` → `task_blocked` → `missing_xingbu_acceptance` / `latest_review_not_passed` → `sha_mismatch` → `self_acceptance_violation` → 多模块 `min_merge_tier` → M3 审批 → 远端 CI 证据 → 外部分支保护。
- M1：规定自动检查通过、刑部 `passed`、非自批、HEAD SHA 与验收/交付一致即可合并；不得跳过刑部。
- M2：在 M1 基础上要求 `review_layer_results` 的功能/安全/架构/回归层按项目规则通过。
- M3：`merge_level='M3'` 或有效 `min_merge_tier='M3'` 时必须 `actor.actor_type='supreme_governor'` 且存在与 `task_id + delivery_id + head_sha + revision_no` 精确匹配的 `merge_approvals`；缺失 `m3_approval_missing` 409，旧审批 `m3_approval_stale` 409。
- 最高管理员离线：M3 合法挂起，返回 `m3_approval_missing`（409），任务保持待审批；**禁止**超时放行、代审批、代理审批或以绿色 CI 冒充审批。
- 旧 SHA：账本层统一使用现行 `base_sha_mismatch`(409)（`cabinet.py:635`、`service.py:4961`）、`head_sha_mismatch`(409)、`acceptance_sha_mismatch`(409)、`delivery_mismatch`(409)，零写入。`git_adapter.py:401` 的 `base_sha_drift` 是 `GitAdapterError`（非 `DomainError` 409），仅用于本地适配层；调用方按需映射为账本 409，**不**改既有错误码。
- 伪造 CI：`remote_ci_evidence` 必须绑定 `delivery.head_sha` 与 `run_id`；`local_deterministic` 不得用于真实远端退出项。冲突分两条互斥路径：
  1. **同 `idempotency_key`**：严格走 `service._idempotent`，同载回放 `deduped`，异载返 `idempotency_conflict`(409)。
  2. **不同 `idempotency_key` 撞唯一键** `(project_id, delivery_id, check_name, head_sha, run_id)`：捕获唯一约束冲突，返 `ci_evidence_conflict`(409)，零落库；不得复用 `idempotency_conflict` 混淆语义。
- 隔离 Worktree：`worktree_ref` 必须位于隔离根且不等于主仓工作区，禁止 `Plan/` 与用户目录；服务层复用 `git_adapter._validate_repo` / `_forbidden_roots`，违规 `invalid_worktree_ref` 422。
- 独立刑部：`acceptance_reviews.reviewer_actor_id` 不得等于 attempt/revision/lease/task owner/task creator/worker owner/delivery submitter 任一；自批 `self_acceptance_forbidden` 403 并审计 `acceptance.self_review_rejected`。失败返工必须新证据复验，旧 `failed` 不得被同 attempt 覆盖。

#### 4.2.6 错误码（增量）

`remote_ci_evidence_required`(409)、`ci_evidence_conflict`(409)、`ci_evidence_head_mismatch`(409)、`ci_evidence_forged`(403)、`branch_protection_unverified`(409)、`branch_protection_unprotected`(409)、`invalid_worktree_ref`(422)、`self_acceptance_forbidden`(403)、`m3_requires_governor`(403)、`m3_approval_missing`(409)、`m3_approval_stale`(409)、`merge_required`(409)、`base_sha_mismatch`(409)、`head_sha_mismatch`(409)、`acceptance_sha_mismatch`(409)、`delivery_mismatch`(409)。`base_sha_drift` 不属本表增量 `DomainError`，它是 `git_adapter.GitAdapterError`，由调用方自行映射。

### 4.3 子域 B：Bug 自动闭环与构建发布回滚 R0–R3（CORE-009 / CORE-010 / E2E-G）

#### 4.3.1 复用与新增

- 复用：`bugs.create_report`（指纹去重）/ `dispatch_fix_task` / `submit_retest` / `close_case` / `reopen_case`；`release.create_build` / `verify_build` / `revoke_build` / `create_approval` / `deploy` / `rollback` / `get_active_release`。
- 新增服务入口（`control_plane/bugs.py` 与 `control_plane/release.py` 内部扩展，不新增插件层）：
  - `bind_bug_target_release(service, actor, case_id, *, payload, idempotency_key)`：将 `BugCase` 当前修复轮次绑定到目标版本，写 `022` 新表 `bug_target_releases`（`fix_task_id` / `fix_round` / `delivery_id` / 可选 `release_build_id` / `version_tag` / `verified_head_sha` / `target_env`）。`fix_round` 由服务端按会话读到的当前 `bug_cases.fix_round` 推导并落库（沿用 `bugs.dispatch_fix_task` 的 `case.fix_round + 1` 派单递增语义，见 `bugs.py:605–617`），**不接受客户端提交**；`fix_task_id` 必须对应当前 `current_fix_task_id` 且 `fix_round` 等于该 case 当前轮次。同事务对 `bug_cases.version` 做 CAS 递增（`rowcount != 1` → `stale_version`(409) 零脏写），写审计 `bug.case.target_release_bound`。`expected_version` 与会话读到的 `bug_cases.version` 一致；`fix_task_id` 的 `lifecycle_status='merged'`；`delivery_id.head_sha == verified_head_sha`；若填 `release_build_id` 必须同项目且 `release_builds.git_commit_sha == verified_head_sha`、`version_tag` 一致；同一 `(bug_case_id, fix_round, target_env)` 重复绑定返 `target_release_conflict`(409)。
  - `list_bug_target_releases(service, actor, case_id, *, limit, offset)`：只读查询该 `BugCase` 全部目标版本绑定（按 `fix_round`、`bound_at` 排序），跨项目/不存在一律 404，`WORKER` 命中 `restricted_test` 一律 404。
  - `close_case` 增强：`failed` 复测未解决、`retest.verified_head_sha != merge.merge_sha`、目标版本不一致时 409；仍要求独立测试员与 `fix_task.lifecycle_status='merged'`。
  - `verify_release_signature`（内部 helper）：`release_builds.signature_status='verified'` 与 `artifact_sha256` 匹配；未验证不得部署。
- 内部 helper：`_target_release_for_case_in_tx`、`_require_r3_approval_in_tx`、`_require_deployable_in_tx`。

#### 4.3.2 HTTP 路由（`create_app()` 前）

| 方法 | 路径 | 服务入口 |
| --- | --- | --- |
| POST | `/api/v1/bug-cases/{case_id}/target-release` | `bind_bug_target_release` |
| GET | `/api/v1/bug-cases/{case_id}/target-releases` | `list_bug_target_releases` |

保留既有 `/bug-reports`、`/bug-cases`、`/fix-tasks`、`/retests`、`/close`、`/reopen`、`/release-builds`、`/release-approvals`、`/release-deployments`、`/release-rollbacks`、`/environment-active-release` 不变。

#### 4.3.3 `ACTION_ROLES` 增量（冻结）

| 动作 | 允许 `actor_type` | 入口 |
| --- | --- | --- |
| `bug.target.bind` | SUPREME / TESTER | `bind_bug_target_release` |
| `bug.target.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_bug_target_releases` |

`bug.close` / `bug.reopen` / `bug.retest.create` 保持既有 `SUPREME / TESTER`；`release.*` 保持既有映射（R3 仅 SUPREME）。

#### 4.3.4 Schema（全部 `extra="forbid"`）

| Schema | 关键字段 |
| --- | --- |
| `BugTargetReleaseCreate` | `expected_version` ≥1；`fix_task_id` / `delivery_id` / `version_tag` 非空；`release_build_id: str \| None = None` **可空**（填写则须同项目且与 `version_tag` / `verified_head_sha` 一致）；`verified_head_sha` 40 位小写 hex；`target_env` 非空；`fix_round` **不由客户端提交**，由服务端按当前 `bug_cases.fix_round` 推导；`idempotency_key` 非空 |
| `BugRetestCreate` | 保持既有字段与 `delivery_id: str \| None = None` **可空**（兼容 Stage 5 既有 `tests/stage5_bug_lifecycle/helpers.py` 不传 `delivery_id`）；双口径见 §4.3.5，禁止改为无条件必填 |
| `ReleaseDeployCreate` / `ReleaseRollbackCreate` | 保持既有 `R0–R3` 与 `LEVEL_ENV` 映射；R3 目标环境必须 `production` |

#### 4.3.5 状态与判定（冻结）

- Bug 状态机：`open → fixing → retesting → closed`；`closed → reopened → fixing`；`retesting` 失败 → `fixing`（新修复轮次）。`reopened_from_case_id` 保留历史，不覆盖旧 case。
- 去重：`fingerprint(project_id, module_key, symptom, error_signature, dedup_key)` 相同且未关闭 → 合并到同一 `BugCase`，`report_count+1`，不重复派单。
- 目标版本复测（双口径，冻结）：
  1. **已绑定目标版本**：该 `BugCase` 存在当前 `fix_round` 的 `bug_target_releases` 行，或调用方显式传入 `delivery_id` → 强制校验 `delivery_id` 非空、`delivery.head_sha == verified_head_sha`，且 `delivery_id` / `version_tag` / `target_env` 与目标版本绑定一致。
  2. **未绑定且未传 `delivery_id`**：走既有 Stage 5 兼容逻辑，`delivery_id` 可空，仍校验 `verified_head_sha == merge.merge_sha` 与 `retest.retest_round == case.fix_round`，不改既有测试行为。
  两条口径下 `close_case` 均要求 `retest.verified_head_sha == merge.merge_sha`、`retest.retest_round == case.fix_round`、无同轮 `failed`、`target_env` 一致、测试员独立；已绑定目标版本时额外要求与 `bug_target_releases` 的 `version_tag` / `target_env` / `verified_head_sha` 一致。
- R0/R1：本地开发构建 / 内部测试版本，按规定验收后自动执行；R2：预授权低风险正式补丁，需独立审查与发布检查；R3：重大高风险正式发布，必须 `supreme_governor` + `release_approvals('R3','production')` 精确匹配 artifact 哈希；离线合法挂起，不超时放行。
- 构建：`release_builds.status='verified'` 且 `signature_status='verified'` 才可部署；`revoked` / `failed` / 签名未验证 → `release_build_not_verified` / `signature_not_verified` / `release_build_revoked` 409。
- 回滚：目标 build 必须 `deployable` 且此前在该环境部署过；不得回滚到当前 active build；R3 回滚同样要求最高管理员；`environment_active_releases` 以 `version` CAS 更新。

#### 4.3.6 错误码（增量）

`target_release_required`(409，已绑定却未提供目标版本)、`target_release_mismatch`(409)、`target_release_conflict`(409，同轮同环境重复绑定)、`stale_version`(409，`bug_cases.version` CAS 失败)、`retest_delivery_required`(422，仅“已绑定目标版本”口径下 `delivery_id` 为空)、`retest_required`(409)、`head_sha_mismatch`(409)、`target_env_mismatch`(409)、`self_close_forbidden`(403)、`self_retest_forbidden`(403)、`r3_requires_governor`(403)、`r3_approval_missing`(409)、`r3_approval_stale`(409)、`release_build_not_verified`(409)、`signature_not_verified`(409)、`release_build_revoked`(409)、`rollback_same_build`(409)、`active_release_missing`(409)。

### 4.4 子域 C：礼部 Skill S1–S3 与理藩院 Tools/MCP 授权（CORE-011 / CORE-015 / CORE-020）

#### 4.4.1 复用与新增

- 复用：`knowledge.create_skill` / `add_skill_version` / `submit_skill` / `review_skill` / `list_skill_events`；`adapters.boundaries.LedgerSkillProvider` / `GuardedToolMcpGateway`；`service.authorize_execution_point` / `verify_execution_token`；`013` 台账。
- 新增服务入口（`control_plane/knowledge.py` 与 `control_plane/tools.py`，内部核心模块）：
  - `submit_skill_security_review(service, actor, project_id, skill_id, *, payload, idempotency_key)`：写 `skill_security_reviews`；S1/S2 可由 TESTER/SUPREME，S3 仅 SUPREME。
  - `list_skill_security_reviews(service, actor, project_id, skill_id, *, limit, offset)`。
  - `register_tool(service, actor, project_id, *, payload, idempotency_key)`：写 `tool_registry_entries`，默认 `pending`。
  - `list_tools(service, actor, project_id, *, tool_kind, status, limit, offset)`：只读注册表，跨项目 404，`WORKER` 命中 `restricted_test` 404。
  - `approve_tool(service, actor, project_id, tool_id, *, payload, idempotency_key)`：仅 SUPREME，承接 `pending → approved` 与 `disabled → approved`（重新启用），写 `decided_by` / `decided_at`，可选 `status_reason`（重新启用原因），`version` CAS。
  - `update_tool_status(service, actor, project_id, tool_id, *, payload, idempotency_key)`：仅 SUPREME / DEVELOPER；**仅允许** `pending → disabled/revoked`、`approved → disabled/revoked`、`disabled → revoked`，**不得**执行 `disabled → approved`（重新启用只能走 `approve_tool`）；写 `status_reason`（`revoked` 必填 ≥8 字符），`version` CAS，非法转移 `tool_status_transition_invalid`(409)。
  - `grant_tool_authorization(service, actor, task_id, *, payload, idempotency_key)`：写 `tool_authorization_grants`，绑定任务有效 Mandate。
  - `list_tool_authorizations(service, actor, task_id, *, status, limit, offset)`：只读授权，跨项目 404，`WORKER` 命中 `restricted_test` 404。
  - `revoke_tool_authorization(service, actor, grant_id, *, payload, idempotency_key)`：`active → revoked`。
  - `invoke_registered_tool(service, actor, task_id, *, tool_key, action, arguments, idempotency_key)`：先校验 `tool_registry_entries.status='approved'` + `tool_authorization_grants.status='active'` + `mandate_id` 有效 + `expires_at` 未过期，再调用 `GuardedToolMcpGateway.invoke_tool`；输出脱敏。
- 内部 helper：`_verified_skill_version_in_tx`、`_tool_grant_in_tx`、`_active_mandate_for_task_in_tx`。

#### 4.4.2 HTTP 路由（`create_app()` 前）

| 方法 | 路径 | 服务入口 |
| --- | --- | --- |
| POST | `/api/v1/projects/{project_id}/skills/{skill_id}/security-reviews` | `submit_skill_security_review` |
| GET | `/api/v1/projects/{project_id}/skills/{skill_id}/security-reviews` | `list_skill_security_reviews` |
| POST | `/api/v1/projects/{project_id}/tools` | `register_tool` |
| GET | `/api/v1/projects/{project_id}/tools` | `list_tools` |
| POST | `/api/v1/projects/{project_id}/tools/{tool_id}/approve` | `approve_tool` |
| PATCH | `/api/v1/projects/{project_id}/tools/{tool_id}/status` | `update_tool_status` |
| POST | `/api/v1/tasks/{task_id}/tool-authorizations` | `grant_tool_authorization` |
| GET | `/api/v1/tasks/{task_id}/tool-authorizations` | `list_tool_authorizations` |
| POST | `/api/v1/tool-authorizations/{grant_id}/revoke` | `revoke_tool_authorization` |
| POST | `/api/v1/tasks/{task_id}/tool-invocations` | `invoke_registered_tool` |

保留既有 `/skills`、`/skills/{skill_id}/versions`、`/skills/{skill_id}/submit`、`/skills/{skill_id}/review`、`/knowledge/*` 不变。

#### 4.4.3 `ACTION_ROLES` 增量（冻结）

| 动作 | 允许 `actor_type` | 入口 |
| --- | --- | --- |
| `skill.security.review` | SUPREME / TESTER | `submit_skill_security_review` |
| `skill.security.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_skill_security_reviews` |
| `tool.registry.manage` | SUPREME / DEVELOPER | `register_tool` |
| `tool.registry.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_tools` |
| `tool.registry.approve` | SUPREME | `approve_tool` |
| `tool.registry.status` | SUPREME / DEVELOPER | `update_tool_status` |
| `tool.authorization.grant` | SUPREME / DEVELOPER | `grant_tool_authorization` |
| `tool.authorization.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_tool_authorizations` |
| `tool.authorization.revoke` | SUPREME / DEVELOPER | `revoke_tool_authorization` |
| `tool.invoke` | SUPREME / DEVELOPER / AGENT / WORKER | `invoke_registered_tool` |

#### 4.4.4 Schema（全部 `extra="forbid"`）

| Schema | 关键字段 |
| --- | --- |
| `SkillSecurityReviewCreate` | `review_level` ∈ `S1/S2/S3`；`verdict` ∈ `passed/failed`；`skill_version_no` ≥1；`findings` 列表；`evidence_ref` / `evidence_sha256` 非空且哈希合规；`idempotency_key` 非空 |
| `ToolRegistryCreate` | `tool_key` 2–64；`display_name` 1–200；`tool_kind` ∈ `tool/mcp`；`provider` 1–100；`risk_level` ∈ `low/medium/high`；`credential_ref` 1–200（禁明文凭据模式）；`scopes` 列表；`idempotency_key` 非空 |
| `ToolAuthorizationCreate` | `tool_id` / `mandate_id` 非空；`agent_instance_id` / `session_id` 可空；`action` 2–64；`scope` 对象；`expires_at` 可空；`idempotency_key` 非空 |
| `ToolInvokeRequest` | `tool_key` / `action` 非空；`arguments` 对象；`idempotency_key` 非空 |
| `ToolStatusUpdate` | `status` ∈ `disabled/revoked`（**不收 `approved`**；重新启用走 `approve_tool`）；`expected_version` ≥1；`reason` 8–2000，服务层落库为 `status_reason`（`revoked` 必填）；`idempotency_key` 非空 |

`ToolStatusUpdate.reason` 由服务层写入 `tool_registry_entries.status_reason`，并写审计 `tool.registry.status_changed`（含旧状态、新状态、原因、操作人）；`approve_tool` 的 `payload.reason`（可空）同样落 `status_reason` 并写审计 `tool.registry.approved`。

#### 4.4.5 状态与判定（冻结）

- Skill 状态机保持 `draft → pending → approved → active → deprecated/revoked` 与 `rejected`；`review_skill` 的既有 `approve/reject/activate/deprecate/revoke` 不变。
- S1：低风险，确定性内容/凭据/长度校验通过后可自动 `approve + activate`（写 `skill_security_reviews(S1,'passed')` 与既有事件）。
- S2：中风险，必须先在隔离环境完成安全验证（`S2 passed`），再进入人工 `review`；未通过不得 `approved/active`。
- S3：高风险，必须有 `S3 passed` 且由 `supreme_governor` 执行 `review`；无人类授权 `skill_s3_requires_governor` 403。
- 审核返工：任一 `S1/S2/S3` 结论为 `failed` 后，**必须**通过 `knowledge.add_skill_version` 递增 `version_no` 生成新版本再重新送审；不得对同一 `(skill_id, version_no)` 追加“补考”或换审核人重插（同版本同级别唯一由 `UNIQUE (project_id, skill_id, skill_version_no, review_level)` 与 append-only 触发器共同保证）。
- Skill 不得直接扩大工具权限；`LedgerSkillProvider` 仍只加载 `status='active'` 且 `content_sha256` 与 `_content_hash(instruction)` 一致的版本，篡改/未激活 `unverified_skill_rejected` 403。
- 工具注册与授权分离：`tool_registry_entries.status='approved'` 方可被授权；`tool_authorization_grants.status='active'` 且未过期、`mandate_id` 指向任务有效 Mandate 方可调用。
- 工具状态机：`pending → approved`、`disabled → approved` **仅**由 `approve_tool`（SUPREME）执行；`pending/approved → disabled/revoked`、`disabled → revoked` 由 `update_tool_status`（SUPREME / DEVELOPER）执行；两者均 `version` CAS 并写 `tool.registry.*` 审计。`revoked` 为终态，`status_reason` 必填且 ≥8 字符，并同步撤销该工具全部 `active` 授权（`active → revoked`）；`disabled` / `revoked` 不得清空既有 `decided_by` / `decided_at`（触发器强制保留审批溯源）。
- 不可变与重新注册：`provider` / `risk_level` / `credential_ref` / `scopes_json` 不可原地修改；变更允许范围或风险级别须先将旧行置 `revoked`（写原因），再注册新行并由 SUPREME 审批。
- 执行点鉴权：`invoke_registered_tool` 必须同时通过 RBAC、Task Mandate、grant、`authorize_execution_point` 令牌与 `GuardedToolMcpGateway._verify`；缺任一 `unauthenticated_tool_bypass_denied` 403，不执行工具。
- 凭据：只存 `credential_ref`；Schema 与服务层复用 `_SECRET_PATTERNS` 扫描，命中文档/日志/参数一律 `credential_material_detected` 422 并拒绝。

#### 4.4.6 错误码（增量）

`skill_security_review_required`(409)、`skill_s2_validation_required`(409)、`skill_s3_requires_governor`(403)、`skill_security_review_failed`(409)、`tool_not_registered`(404)、`tool_not_approved`(409)、`tool_key_conflict`(409)、`tool_status_transition_invalid`(409)、`tool_authorization_missing`(403)、`tool_authorization_expired`(409)、`tool_authorization_revoked`(409)、`tool_scope_exceeded`(403)、`tool_mandate_invalid`(403)、`unauthenticated_tool_bypass_denied`(403)、`credential_material_detected`(422)。

### 4.5 子域 D：完整账号池、额度策略与逻辑部门收敛（CORE-014）

#### 4.5.1 复用与新增

- 复用：`org_governance.create_department` / `register_roster` / `certify_roster` / `create_account_entry` / `decide_account_entry` / `create_quota_policy` / `update_quota_policy` / `evaluate_dispatch` / `record_quota_usage`；`012` 四表；`016` 预算四表及 `service.reserve_budget` / `settle_reservation` / `reconcile_conservative_hold`。
- 新增内部 helper（`control_plane/org_governance.py`）：
  - `_reserve_budget_with_governance_in_tx(session, service, actor, task, *, request, policy_context)`：先调用 `evaluate_dispatch` 同事务判定，再调用既有原子预留；任一硬限/部门/账号拒绝即整体回滚，不允许“先执行后补账”。
  - `_quota_usage_report_in_tx(session, project_id, period)`：聚合 `quota_usage_ledger` + `budget_reservations`（actual/estimated/unknown），未知不按 0。
- 新增服务入口（读为主）：
  - `get_quota_usage_report(service, actor, project_id, *, period)`。
  - `list_account_governance(service, actor, project_id, *, status, limit, offset)`（复用既有查询，不新建表）。

#### 4.5.2 HTTP 路由（`create_app()` 前）

| 方法 | 路径 | 服务入口 |
| --- | --- | --- |
| GET | `/api/v1/projects/{project_id}/governance/quota-report` | `get_quota_usage_report` |
| GET | `/api/v1/projects/{project_id}/governance/accounts` | `list_account_governance` |

保留既有 `/accounts`、`/quotas`、`/governance/evaluate-dispatch`、`/governance/quota-usage`、`/org/*` 不变。

#### 4.5.3 `ACTION_ROLES` 增量（冻结）

| 动作 | 允许 `actor_type` | 入口 |
| --- | --- | --- |
| `governance.quota.report` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `get_quota_usage_report` |
| `account.pool.governance.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | `list_account_governance` |

#### 4.5.4 Schema（全部 `extra="forbid"`）

- `QuotaReportQuery`：`period` ∈ `daily/monthly`；`department_key` 可空；不写库，仅查询。
- 账号创建/审批与额度创建/更新沿用 `control_plane/schemas.py` 真实类名：`AccountPoolCreate` / `AccountPoolDecide` / `QuotaPolicyCreate` / `QuotaPolicyUpdate`，不新增字段，不虚构不存在或未定义的账号 Schema。
- `allowed_tiers` 的元素类型是 `schemas.py` 的 `ModelTier = Literal["D1", "D2", "D3", "D4"]`（难度/模型预算层级，D1–D4）；它由 ADR-08 **§1.4** 的 D/M/R 正交保留，**不是**固定 `T1–T4` 综合能力等级；固定 `T1–T4` 的取消依据才是 ADR-08 §1.1。

#### 4.5.5 状态与判定（冻结）

- 账号池状态：`pending → approved/rejected/revoked`；`rejected/revoked` 必须有 `decided_by`、`decided_at` 与 ≥8 字符 `decision_reason`（既有 CHECK）。
- 额度策略：按项目默认与可选部门唯一；`daily_limit_units` / `monthly_limit_units` 为硬限，`warn_ratio_pct` 为预警。
- 调度与原子预留：`evaluate_dispatch` 先判 `department_not_configured`（仅显式指定部门时）、`agent_not_certified`、`account_not_approved`、`tier_not_allowed`、`quota_hard_limit_exceeded`；其中 `tier_not_allowed` 比较的是 `schemas.py` 的 `ModelTier = Literal["D1","D2","D3","D4"]`（难度/模型预算层级），**不是**已按 ADR-08 §1.1 取消的固定 `T1–T4` 综合能力等级；通过后再 `reserve_budget` 原子预留。任何一步失败 → 零执行、零预留、零脏写。
- 未知用量：`usage_kind='unknown'` 继续 `conservative_held_*`，不得按 0 释放；仅 `reconcile_conservative_hold` 可靠对账后调整。
- 逻辑部门：`department_key` 缺省不阻断；部门仅作职责/负载/认证视图，取消强制部门串行与摄政；部门配置不得绕过预算/租约/Mandate/Merge Gate。

#### 4.5.6 错误码（增量）

`quota_report_period_invalid`(422)、`account_not_approved`(409)、`account_entry_missing`(404)、`department_not_configured`(409，仅显式指定部门)、`department_disabled`(409)、`agent_not_certified`(403)、`tier_not_allowed`(403)、`quota_hard_limit_exceeded`(409)、`quota_policy_missing`(409)、`conservative_hold_unreconciled`(409)。

---

## 5. ADR-09_FINAL 硬门禁与诚实边界

### 5.1 两类验收必须分开（冻结）

1. **本地控制面与可替换适配器确定性工程验收**：迁移断言、服务状态机、RBAC/Mandate、原子预算、Merge Gate 规则、Bug/发布/Skill/工具授权的账本与负向用例。可在当前隔离 worktree 与临时 SQLite 中执行，标 `[实测]` 时必须注明“本地确定性 / 单机多逻辑节点模拟”。
2. **真实远端 GitHub 外部分支保护正式配置及正负向验收 + 真实 PR/CI 证据**：必须由所有者完成套餐升级或托管迁移后，在真实仓库配置必需检查、独立审查、拒绝直推/强推、阻止陈旧审查，并产生真实 PR/CI 运行记录。未取得前标 `[暂不可行]` / `[待验证]`，**不得**以本地 Git 钩子、`git_adapter` 本地 merge、Mock、离线模拟或绿色 CI 冒充 PASS。

### 5.2 Phase 6 退出强制前置（冻结）

- 真实外部分支保护 + Merge Gate 验收为 Phase 6 退出强制前置；未通过不得进入 Phase 7（ADR-09 §1.4）。
- 证据必须写入 `branch_protection_evidence`（真实 provider / HTTP 状态 / 必需检查 / 证据哈希）与 `remote_ci_evidence`（真实 `github_actions` / `gitea_actions` / `gitlab_ci`），且 `verdict='protected'`、`conclusion='success'`。
- 本地 `branch_protection_evidence` 仅记录“未验证/403”事实时，Phase 6 本地工程切片可继续，但阶段退出保持 `blocked`，不得宣布 Phase 6 关闭。

### 5.3 当前真实阻塞与所有者裁决前置（冻结）

- `evidence/phase0/git-protection.md` 已实测：`branches/main/protection` 与 `rulesets` HTTP 403，个人私有免费仓库不支持正式分支保护；需 GitHub Pro（参考 4 美元/月，实际结算待核对）或迁移私有托管（Gitea/GitLab/Codeberg）。
- 费用与托管安排属 V3.1 第十七章所有者裁决；未获裁决前不升级套餐、不迁移托管、不新建远端、不改远端设置。
- 本契约登记阻塞，不将“本地模拟保护”写成 PASS；Phase 6 本地工程成果与真实外部门禁分别记账。

### 5.4 五态标签在本阶段的用法（冻结）

| 标签 | Phase 6 适用 |
| --- | --- |
| `[实测]` | 仅限当前机器/会话实际执行并观察到的本地确定性断言；须注明临时库、隔离 HOME、命令与退出码 |
| `[文档依据·未实测]` | PRD/Roadmap/ADR/覆盖矩阵/既有代码事实；不升级为能力已实现 |
| `[需开发]` | 本契约冻结但尚未编码或未通过独立验收的 CORE-007–011/014/015/020 能力 |
| `[暂不可行]` | 真实外部分支保护正式配置（套餐 403）、真实远端 PR/CI 证据、真实 KMS 签名、真实部署环境 |
| `[待验证]` | 真实供应商额度/计量、真实外部 CI 一致性、真实 MCP 服务器安全边界 |

---

## 6. 切片拆分与 1:1 TDD 验收矩阵

### 6.1 切片计划（P6-S1..S5，冻结）

| 切片 | 主题 | 主要交付 | 依赖 | 迁移 |
| --- | --- | --- | --- | --- |
| P6-S1（P6-MIG） | `022` 迁移 + 模型 + 迁移断言 | `022` + 6 张旁表 ORM 模型 + 迁移正负向测试 | C27；`001`–`021` | **仅本切片引入 `022`**（六张旁表见 §3.2；先签 `TR-P6-MIGRATION-ASSERTIONS-001`） |
| P6-S2（P6-GIT） | 子域 A：真实 CI/分支保护证据、可信 Merge Gate、刑部独立验收、M1–M3 | `git_trust.py` + 路由 + 测试 | P6-S1；`004`/`006`/`009`/`xingbu`/`git_adapter` | 零新增 `.sql` |
| P6-S3（P6-DELIVERY） | 子域 B：Bug 目标版本复测、关闭/重开、R0–R3 发布回滚 | `bugs.py`/`release.py` 扩展 + 路由 + 测试 | P6-S1；`010`/`011` | 零新增 `.sql` |
| P6-S4（P6-SKILL-TOOL） | 子域 C：Skill S1–S3、Tools/MCP 注册与授权、执行点鉴权 | `knowledge.py`/`tools.py` 扩展 + 路由 + 测试 | P6-S1；`013`/`boundaries.py` | 零新增 `.sql` |
| P6-S5（P6-GOV） | 子域 D：账号池/额度完整策略、统计、逻辑部门收敛、与原子预留协同；E2E-G 本地链回归 | `org_governance.py` 扩展 + 路由 + E2E-G 本地用例 | P6-S1..S4；`012`/`016` | 零新增 `.sql` |

纪律：每切片先 TDD 红灯（可失败用例先行）再实现；完成须真实测试、静态必检与独立复核；不以模型自述或历史绿灯代替。`TR-P6-MIGRATION-ASSERTIONS-001` 的具体断言文本与旧测试白名单由总管在契约冻结后签发，P6-S1 过审后自动失效。

### 6.2 用例编号与判定口径（冻结）

- 迁移：`P6-MIG-POS-01..02` / `P6-MIG-NEG-01..02`（4 条）。
- Git/CI 与 Merge Gate：`P6-GIT-POS-01..02` / `P6-GIT-NEG-01..03`（5 条）。
- Bug/发布回滚：`P6-DELIV-POS-01..02` / `P6-DELIV-NEG-01..03`（5 条）。
- Skill S1–S3：`P6-SKILL-POS-01` / `P6-SKILL-NEG-01..02`（3 条）。
- Tools/MCP：`P6-TOOL-POS-01` / `P6-TOOL-NEG-01..03`（4 条）。
- 账号/额度/逻辑部门：`P6-GOV-POS-01..02` / `P6-GOV-NEG-01..02`（4 条）。
- E2E-G 交付治理：`P6-E2E-G-01..02`（2 条）。
- 合计 **27 条**，与 §6.3 表格行严格 1:1。

判定：正向用例必须真实执行并断言账本/状态/证据一致；负向用例必须断言确定性错误码、零脏写/零越权/零越界；任一无真实运行证据即维持 `[需开发]`/`[待验证]`；真实远端项不得以本地模拟替代。

### 6.3 TDD 验收矩阵

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P6-MIG-POS-01 | 正向 | 空库迁移至 `022` | 6 张新表/全部唯一与查询索引/触发器存在；`foreign_keys=1`；`integrity_check=ok`；`schema_migrations` 含 `022` |
| P6-MIG-POS-02 | 正向 | 对 `021` 既有数据升级 | 既有行零变化；新表可引用既有 `projects`/`tasks`/`git_deliveries`/`release_builds`/`bug_cases`/`skills`/`task_mandates` |
| P6-MIG-NEG-01 | 负向 | 校验 `001`–`021` 字节/校验和 | 零变化；`022` 无 `ALTER`/`DROP` 既有对象；无重名索引/触发器 |
| P6-MIG-NEG-02 | 负向 | 尝试 `UPDATE`/`DELETE` 追加/不可变行 | 触发器 `RAISE(ABORT)`；远端 CI/分支保护/Skill 审核证据不可改写或删除 |
| P6-GIT-POS-01 | 正向 | 隔离 worktree + 刑部 passed + 非自批 + 远端 CI success + 分支保护 protected → M1/M2 合并 | `merge_records` 落账；`base/head/merge` SHA 一致；M2 多层审查通过；不绕过 Merge Gate |
| P6-GIT-POS-02 | 正向 | M3 有效最高管理员审批 | `merge_approvals` 精确绑定 `task+delivery+head+revision`；`m3_approval_ref` 非空；合并成功 |
| P6-GIT-NEG-01 | 负向 | 开发自批 / 旧 SHA / 交付与验收 SHA 不一致 | `self_acceptance_forbidden`(403) / `base_sha_mismatch`(409) / `head_sha_mismatch`(409) / `acceptance_sha_mismatch`(409)，零落库；`base_sha_drift` 仅为 `GitAdapterError`，不按账本 409 断言 |
| P6-GIT-NEG-02 | 负向 | 伪造/本地 CI 冒充真实远端；无分支保护证据 | `ci_evidence_forged`(403) / `branch_protection_unverified`(409)；`local_deterministic` 不满足真实退出项 |
| P6-GIT-NEG-03 | 负向 | M3 无审批 / 审批陈旧 / 管理员离线 | `m3_approval_missing`(409) / `m3_approval_stale`(409) / 合法挂起；不得超时放行 |
| P6-DELIV-POS-01 | 正向 | 三份重复 Bug 报告 → 同一 `BugCase` → FixTask → 目标版本复测 passed → 关闭 | `report_count=3`、不重复派单；`retest.verified_head_sha=merge_sha`；`bug.case.closed` |
| P6-DELIV-POS-02 | 正向 | R0/R1/R2 构建部署 + 回滚；R3 最高管理员审批 | `release_builds`/`release_deployments`/`environment_active_releases` 一致；回滚到前序 build；R3 审批绑定 artifact |
| P6-DELIV-NEG-01 | 负向 | 目标版本不符 / 失败复测未解决 / 修复任务未合并 | `target_release_mismatch`(409) / `retest_required`(409) / `fix_task_not_merged`(409)，零结案 |
| P6-DELIV-NEG-02 | 负向 | 开发/报告人自复测自结案；非独立测试员 | `self_retest_forbidden`(403) / `self_close_forbidden`(403) |
| P6-DELIV-NEG-03 | 负向 | 未验证构建/签名/撤销构建部署；R3 无审批；回滚到当前 build | `release_build_not_verified` / `signature_not_verified` / `release_build_revoked` / `r3_approval_missing` / `rollback_same_build`(均为 409) |
| P6-SKILL-POS-01 | 正向 | S1 低风险 Skill 自动校验 → approve/activate；S2 隔离验证通过；S3 高风险人类授权 | `skill_security_reviews` 三条证据；状态正确；Skill 不扩大工具权限 |
| P6-SKILL-NEG-01 | 负向 | S2 未过隔离验证 / S3 无最高管理员 | `skill_s2_validation_required`(409) / `skill_s3_requires_governor`(403)，零发布 |
| P6-SKILL-NEG-02 | 负向 | 未激活/篡改哈希 Skill 被解析；凭据混入 Skill 内容 | `unverified_skill_rejected`(403) / `credential_material_detected`(422) |
| P6-TOOL-POS-01 | 正向 | 注册 MCP → SUPREME 审批 → 绑定有效 Mandate 授权 → 执行点令牌调用 | `tool_registry_entries` / `tool_authorization_grants` 落账；调用成功；输出脱敏 |
| P6-TOOL-NEG-01 | 负向 | 未注册/未审批工具调用 | `tool_not_registered`(404) / `tool_not_approved`(409)，零执行 |
| P6-TOOL-NEG-02 | 负向 | 无 grant / grant 过期 / Mandate 撤销 | `tool_authorization_missing`(403) / `tool_authorization_expired`(409) / `tool_mandate_invalid`(403) |
| P6-TOOL-NEG-03 | 负向 | 伪造/缺失执行点令牌；越 scope | `unauthenticated_tool_bypass_denied`(403) / `tool_scope_exceeded`(403)，零执行 |
| P6-GOV-POS-01 | 正向 | 账号池 approved + 额度策略 + `evaluate_dispatch` 通过 → `016` 原子预留 | 预留/结算账本一致；`active_slots_held`/`reserved_*` 不超额；未知用量 `conservative_held` |
| P6-GOV-POS-02 | 正向 | 未显式指定部门的项目正常调度；逻辑部门仅作视图 | 无 `department_not_configured` 阻断；取消强制部门串行；礼部 Skill/理藩院工具保留 |
| P6-GOV-NEG-01 | 负向 | 额度硬限超出 / 账号未批准 / 部门禁用 / 层级不允许 | `quota_hard_limit_exceeded`(409) / `account_not_approved`(409) / `department_disabled`(409) / `tier_not_allowed`(403，比较 `ModelTier` D1–D4，非 `T1–T4`)，零预留 |
| P6-GOV-NEG-02 | 负向 | 绕过原子预留直接执行；未知用量按 0 释放 | 拒绝或零脏写；`conservative_hold_unreconciled`(409)；审计如实记录 |
| P6-E2E-G-01 | 正向 | 本地确定性全链：交付 → 真实证据桩 → 刑部 → Merge Gate → Bug 复测 → 发布/回滚 | 账本/证据/状态一致；本地模拟明确标注，不冒充真实远端 |
| P6-E2E-G-02 | 负向 | 真实外部分支保护未配置 / 伪造 CI / 旧 SHA / 自批 | 明确阻断与挂起；`branch_protection_unverified`/`ci_evidence_forged`/`self_acceptance_forbidden`；不得以本地模拟 PASS |

### 6.4 诚实边界（冻结）

- 本地确定性可测：§6.3 全部 `P6-MIG` / `P6-GIT`（本地证据桩）/ `P6-DELIV` / `P6-SKILL` / `P6-TOOL` / `P6-GOV` 与 `P6-E2E-G` 的账本、状态、授权、预算与迁移断言。
- `[暂不可行]`：真实 GitHub 外部分支保护正式配置及正负向验收（当前套餐 403）、真实远端 PR/CI 证据、真实 KMS 签名、真实生产部署与回滚、真实 MCP 服务器安全边界。
- `[待验证]`：真实供应商额度/计量、真实 CI 与本地证据一致性、真实外部托管的必需检查与陈旧审查阻断。
- `P6-E2E-G-01` 只能证明本地确定性控制面与证据桩链路；不得写成真实 E2E-G PASS。Phase 6 退出仍以 §5.2 真实外部验收为强制前置。
- 绿色静态检查、Mock、离线确定性模拟各自只支持对应结论，不等于产品验收或 Phase 6 关闭。

---

## 7. 冻结结论与后续门禁

1. **本轮落盘**：本文件仅冻结 Phase 6 六项核心（CORE 映射与既有资产整合、ADR-08 §5.2 架构边界、`022` 迁移蓝图、四大子域接口、ADR-09 硬门禁与诚实边界、P6-S1..S5 切片与 27 条 TDD 矩阵），并绑定 C27 基线与继承约束。
2. **迁移门禁**：Phase 6 仅新增单份纯追加 `migrations/022_phase6_governance_delivery.sql`，且仅由 P6-S1 引入；落盘前须另签 `TR-P6-MIGRATION-ASSERTIONS-001`，`001`–`021` 零改写。
3. **编码准入**：本契约须经独立冻结复审并由总管登记 `docs/governance/BASELINE_MANIFEST.json` 后，方可进入 P6-S1 编码；落地前所有 Phase 6 能力维持 `[需开发]`。
4. **外部门禁**：真实外部分支保护 + Merge Gate 验收为 Phase 6 退出强制前置；当前私有免费套餐 403 与付费/托管裁决属所有者，未通过前 Phase 6 保持本地工程切片可推进、阶段退出 `blocked`，不得进入 Phase 7。
5. **边界**：不得恢复摄政或强制部门串行；不得为内部核心模块新增 `Protocol`/`ABC`；不得在持写锁事务内开第二连接写审计；不得以本地模拟、Mock 或绿色 CI 冒充真实远端验收或产品验收。
