# Phase 4 记忆与上下文治理最小契约冻结（P4 首批 · FROZEN）

- **状态**：`FROZEN`（2026-12-09 经 `grok` 第 2 轮独立只读复审 PASS，原审定稿 R4 SHA-256 `394b7f0e409e38d65497aca52c9c90037ea59372a59163f7981a203a501f01a3`；本冻结版同步采纳 R2 唯一非阻断 P2 最小修订后由总管冻结并登记 `BASELINE_MANIFEST.json`）
- **范围**：CORE-011（知识记忆与 Skill）、CORE-018（上下文治理），补齐 E2E-E 后半程
- **生效前置**：本契约已完成独立冻结审查；`020` 迁移落盘与 P4-S1 编码须待 `grok` 核证 `TR-P4-MIGRATION-ASSERTIONS-001` 与本批治理登记通过后启动，编码落地前 Phase 4 全部能力维持 `[需开发]`。

---

## 0. 文档控制、权威依据与诚实边界

### 0.1 权威顺序

本契约不替代 Master PRD；冲突时按仓库 `AGENTS.md` 权威顺序处理：

1. 合法治理者授权与已确认决议
2. 已批准的 Master PRD 当前版本
3. 经授权的项目策略与正式 TaskRevision
4. 子 PRD / 技术设计
5. Agent 的即时计划与聊天输出

### 0.2 权威依据

- `Plan/Imperial_Harness_Master_PRD_V2.2(1).docx` §5（四层记忆、5.1 Memory Engine / Inline & Spill / Chain of Recall、5.2 Session 轮转与恢复）、§6（D1–D4、三类预算边界与参数纪律）、CORE-011 / CORE-018、E2E-E。
- `Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx` §03 Phase 4（四层记忆、Inline & Spill、引用图、Recall、压缩/轮转、D 分级与预算；退出证据与受限能力不冒充达标）。
- `docs/adr/ADR-08_FINAL.md` §5.2（两档模块边界：5 类外部适配边界可定义 `Protocol`/`ABC`；`Memory Engine` 等内部核心控制面模块保持标准 Python 包结构、禁止过度抽象）、§5.3/§5.4（安全不变量、不引入基础设施）；§6 仅为研发路线，不是模块边界依据。另含共享中央 SQLite、固定 `T` 停用、`D`/`M`/`R` 正交保留。
- 既有表与契约：`migrations/013_knowledge_skill_ledger.sql`、`014_phase1_d3d4_core_contracts.sql`、`015_phase1_rbac_mandates.sql`、`016_phase1_budget_engine.sql`、`017_phase1_lifecycle_and_adr08.sql`、`018_phase2_runtime_router_gui.sql`、`019_phase3_event_communication.sql`、`docs/contracts/phase3-event-communication-contracts.md`。

### 0.3 继承约束（不可放宽）

- 沿用 `Deterministic First`、`Harness First`、`Memory as Infrastructure`、`Capability Integrity`、`Minimum Governance Overhead`。
- 共享同一中央 SQLite 事务上下文；记忆、上下文与 Session 治理不引入独立图数据库、动态插件微内核或常驻记忆管理 Agent。
- `control_plane/memory.py`（`Memory Engine` 内部核心模块）不得新增 `Protocol` 或 `ABC` 子类（ADR-08 §5.2 两档模块边界）；该约束**仅**适用于内部核心模块，**不**误禁 ADR-08 §5.2 明列的 5 类外部适配边界（Executor Adapters / Tools·MCP / Skills / Git·CI Adapter / LLM·Model Client）依契约定义 `Protocol`/`ABC`。
- 固定 `T1–T4` 不参与运行时准入；`D1–D4` / `M1–M3` / `R0–R3` 正交保留，不得合并。
- 身份认证、RBAC/Mandate、多维原子预算、Lease/Fencing、账本事务一致性、执行点鉴权、审计为强制边界，任何记忆或上下文能力不得绕过。
- `001`–`019` 迁移零改写；Phase 4 仅新增单份纯追加 `migrations/020_phase4_memory_context.sql`，且仅由 P4-S1 引入。

### 0.4 本轮「冻结」与「非冻结」边界

| 类别 | 本轮冻结 | 非本轮冻结（后续实测/技术设计） |
| --- | --- | --- |
| 迁移 | `020` 表/列/唯一索引/触发器蓝图；迁移断言 | 真实 SQLite 文件大小、WAL 调参、分区或归档物理实现 |
| 记忆 | Inline & Spill 语义、原文不丢、Recall 授权与规模硬限 | 外部对象存储选型、压缩算法、tokenizer 具体实现 |
| 分级 | D1–D4 确定性评分规则、证据不足策略、Profile×D 默认矩阵 | 真实模型/CLI 精确容量与成本曲线 |
| 预算 | `actual`/`estimated`/`unknown` 计量与保守上界规则 | 真实执行器精确 token 观测（`[暂不可行]`/`[待验证]`） |
| Session | 软/硬阈值状态机、轮转、交接包字段、恢复受阻语义 | 执行器侧原生上下文迁移细节 |
| 服务 | 入口/路由/Schema/`ACTION_ROLES`/错误码 | 性能参数、批大小、缓存实现 |

### 0.5 诚实边界

- 本地确定性可测：D1–D4 纯函数评分、Profile×D 预算解析、软/硬阈值状态迁移、Inline/Spill 与原文保留、Recall 授权隔离、交接包字段完整性与凭据阻断、迁移断言。
- `[暂不可行]`：真实在线执行器的精确 Token 观测、跨厂商模型原生上下文热迁移，不得在本轮声称达标。
- `[待验证]`：真实 CLI/API 可观测性或可验证保守上界；未通过前仅允许具备可验证保守上界的场景，其他场景阻断，不得把受限模式当作最终通过。

---

## 1. 架构边界与单份纯追加迁移 `020` 蓝图

### 1.1 四层记忆与既有表映射（冻结）

| 记忆层 | 内容与管理 | 落点（复用优先） | Phase 4 边界 |
| --- | --- | --- | --- |
| 身份记忆 | Profile、职责、能力认证、权限 | `014.agent_profiles` / `task_mandates` / `agent_instances`，`015` RBAC/Mandate，`017` 生命周期 | 只读引用，不复制、不改写既有身份事实 |
| 项目知识 | 架构、契约、已批准决策、Skill | `013 knowledge_entries` / `knowledge_entry_versions` / `skills` / `skill_versions` / `skill_review_events` | Phase 4 只产**候选**；正式知识必须经礼部既有 `submit_*` / `review_*` 审核链 |
| 任务上下文 | 原始命令、Revision、事件、Git 基线、证据、检查点、引用 | `019.router_inbox` / `event_references` / `async_tool_calls`；`020.memory_artifacts` / `memory_references` | 正文仍经 `payload_ref` + `payload_sha256` 引用；020 只存关系与小型元数据 |
| 原生运行会话 | 当前 CLI/模型上下文与工具记录 | `014.agent_sessions`；`020.session_context_states` / `session_checkpoints` / `session_handoff_packets` | 按可观测能力捕获，不承诺完整导出；不伪造完整上下文 |

硬规则：

1. 记忆引用只新增关系，不建设第二套事件身份；`event_id` 恒等 `router_inbox.event_id`。
2. `020` 不复制 `router_inbox` 的 `seq_id`/`sender_actor_id`/`permission_source`/`event_type`/`payload_ref`/`payload_sha256` 等身份/排序/载荷字段。
3. `memory_artifacts` 不存大对象正文，只存内容寻址引用与摘要；`raw_preserved = 1` 保证原文不被静默丢弃。
4. `020` 不改写 `001`–`019` 任何表、列、索引或触发器。

### 1.2 `020_phase4_memory_context.sql` 候选纯追加表清单

`020` 只**新增**以下 7 张旁表、唯一/查询索引与不可变/追加触发器；全部外键沿用 `ON DELETE RESTRICT`，`PRAGMA foreign_keys=1` 由迁移框架统一。

**1.2.1 `memory_artifacts`（原始/外溢记忆对象）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `artifact_id` | TEXT PRIMARY KEY | 记忆对象身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `task_id` | TEXT REFERENCES tasks(id) | 关联任务，可空 |
| `session_id` | TEXT REFERENCES agent_sessions(id) | 归属 Session，可空 |
| `event_id` | TEXT REFERENCES router_inbox(event_id) | 触发/来源事件，可空 |
| `artifact_kind` | TEXT NOT NULL CHECK(IN ('raw','spill','checkpoint','handoff','recall_view','knowledge_candidate')) | 对象种类 |
| `storage_mode` | TEXT NOT NULL CHECK(IN ('inline','spill')) | 当前注入模式（非存储位置） |
| `storage_ref` | TEXT NOT NULL | 内容寻址引用（与 `019` 载荷引用同风格） |
| `storage_sha256` | TEXT NOT NULL CHECK(64 位小写十六进制) | 所引用原文内容的 64 位小写 hex SHA-256 摘要（非对 `storage_ref` 字符串求值） |
| `raw_preserved` | INTEGER NOT NULL DEFAULT 1 CHECK(raw_preserved = 1) | 原文永不静默丢弃 |
| `byte_size` | INTEGER NOT NULL CHECK(byte_size >= 0) | 原始字节数 |
| `token_estimate` | INTEGER CHECK(token_estimate IS NULL OR token_estimate >= 0) | `actual`/`estimated` 时非空；`unknown` 可空 |
| `measurement_kind` | TEXT NOT NULL DEFAULT 'unknown' CHECK(IN ('actual','estimated','unknown')) | 计量来源 |
| `visibility_scope` | TEXT NOT NULL CHECK(IN ('project_internal','channel_public','personal_private','restricted_test')) | 可见性边界 |
| `retention_class` | TEXT NOT NULL CHECK(IN ('ephemeral','session','task','project','permanent')) | 保留策略 |
| `ttl_at` | TEXT | `ephemeral` 必填（服务层校验） |
| `credential_scan` | TEXT NOT NULL DEFAULT 'clean' CHECK(credential_scan = 'clean') | 凭据扫描通过才可落库 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 创建者 |
| `created_at` | TEXT NOT NULL | 创建时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, idempotency_key)`。索引：`idx_memory_artifacts_scope(project_id, visibility_scope, artifact_kind, created_at)`、`idx_memory_artifacts_task(task_id)`、`idx_memory_artifacts_session(session_id)`。

`storage_mode` 默认 `'inline'`。服务层以可选参数 `inline_budget_bytes`（默认 **65536** 字节、`1 <= inline_budget_bytes <= 2097152`）为确定性判定阈值：`byte_size <= inline_budget_bytes` 保持 `'inline'`；超过则**自动 Spill**（同 §2.2 口径），绝不静默丢弃原文。`storage_sha256` 为所引用**原文内容**的 64 位小写 hex SHA-256 摘要；`storage_ref` 为内容寻址引用标识（与 `019.payload_ref` 同风格，**不是**对引用路径字符串本身求 SHA-256）。服务层校验：`storage_ref` 非空合法（1–500 字符、无控制字符、非本机绝对路径、无凭据），`storage_sha256` 为 64 位小写 hex，否则 `validation_error`(422)，零落库；显式 `spill_memory_artifact` 还须校验入参 `storage_sha256` 与源对象一致（否则 `validation_error`(422)，见 §2.2）。

**1.2.2 `memory_references`（记忆引用边）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `mem_ref_id` | TEXT PRIMARY KEY | 边身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 强制同项目 |
| `source_artifact_id` | TEXT NOT NULL REFERENCES memory_artifacts(artifact_id) | 源记忆对象 |
| `target_object_type` | TEXT NOT NULL CHECK(见 §1.3) | 目标对象类型 |
| `target_object_id` | TEXT NOT NULL | 目标对象 ID |
| `relation` | TEXT NOT NULL CHECK(IN ('derived_from','spill_of','recall','checkpoint','handoff','knowledge_candidate','correlation')) | 关系 |
| `created_at` | TEXT NOT NULL | 创建时间 |

唯一：`UNIQUE(project_id, source_artifact_id, target_object_type, target_object_id, relation)`。索引：`idx_memory_references_source(source_artifact_id, created_at)`、`idx_memory_references_target(target_object_type, target_object_id, created_at)`。

边界（冻结）：`memory_references` **不替代** `019.event_references`；二者可交叉但各自独立。**不强制全图 DAG**：仅禁止 `source_artifact_id` 自引用（`target_object_type='memory_artifact'` 且 `target_object_id=source_artifact_id` 非法）；不做全局无环校验，`019` 的 `causal` 成环规则不迁移到本表。

**1.2.3 `context_assessments`（确定性 D1–D4 评估）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `assessment_id` | TEXT PRIMARY KEY | 评估身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `task_id` | TEXT NOT NULL REFERENCES tasks(id) | 被评估任务 |
| `revision_id` | TEXT REFERENCES task_revisions(id) | 任务修订，可空 |
| `scope_score` | INTEGER NOT NULL CHECK(BETWEEN 0 AND 3) | 影响范围特征分 |
| `dependency_score` | INTEGER NOT NULL CHECK(BETWEEN 0 AND 3) | 依赖特征分 |
| `clarity_score` | INTEGER NOT NULL CHECK(BETWEEN 0 AND 3) | 需求明确度特征分 |
| `verification_score` | INTEGER NOT NULL CHECK(BETWEEN 0 AND 3) | 验证复杂度特征分 |
| `difficulty` | TEXT NOT NULL CHECK(IN ('D1','D2','D3','D4')) | 确定性结果 |
| `evidence_complete` | INTEGER NOT NULL CHECK(IN (0,1)) | 证据完整性；不足按保守策略 |
| `policy_version` | TEXT NOT NULL | 评分策略版本 |
| `superseded_by` | TEXT REFERENCES context_assessments(assessment_id) | 新评估替换旧评估 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 评估者 |
| `created_at` | TEXT NOT NULL | 评估时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, idempotency_key)`；`uq_active_assessment_per_task_rev`（`task_id, IFNULL(revision_id,'')` 于 `superseded_by IS NULL` 时唯一）。该唯一约束按 `(task_id, revision_id)` 分域，故**同一任务不同修订可并存各自 active 评估行**；消费方（如 Session 初始化）必须显式指定修订，不得跨修订任取（见 §1.2.5）。

**1.2.4 `session_budget_configs`（Profile × D 上下文预算配置）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `config_id` | TEXT PRIMARY KEY | 配置身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `profile_id` | TEXT NOT NULL REFERENCES agent_profiles(id) | 目标 Profile |
| `difficulty` | TEXT NOT NULL CHECK(IN ('D1','D2','D3','D4')) | 难度档 |
| `context_capacity_tokens` | INTEGER NOT NULL CHECK(BETWEEN 1024 AND 2097152) | 上下文容量 |
| `output_reserve_tokens` | INTEGER NOT NULL CHECK(output_reserve_tokens >= 0) | 输出预留 |
| `soft_compress_ratio` | INTEGER NOT NULL CHECK(BETWEEN 1 AND 99) | 自动压缩软阈值百分比 |
| `hard_rotate_ratio` | INTEGER NOT NULL CHECK(BETWEEN 1 AND 100) | 强制轮转硬阈值百分比 |
| `policy_version` | TEXT NOT NULL | 配置策略版本 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 配置者 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, profile_id, difficulty, policy_version)`。校验：`soft_compress_ratio < hard_rotate_ratio`；`output_reserve_tokens < context_capacity_tokens`；`floor(context_capacity_tokens * hard_rotate_ratio / 100) <= context_capacity_tokens - output_reserve_tokens`。

**1.2.5 `session_context_states`（Session 上下文预算状态与计量）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `session_id` | TEXT PRIMARY KEY REFERENCES agent_sessions(id) | 复用既有 Session 身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `profile_id` | TEXT NOT NULL REFERENCES agent_profiles(id) | 生效 Profile |
| `difficulty` | TEXT NOT NULL CHECK(IN ('D1','D2','D3','D4')) | 当前难度 |
| `config_id` | TEXT REFERENCES session_budget_configs(config_id) | 解析来源配置 |
| `context_capacity_tokens` | INTEGER NOT NULL CHECK(context_capacity_tokens >= 1024) | 生效容量 |
| `output_reserve_tokens` | INTEGER NOT NULL CHECK(output_reserve_tokens >= 0) | 生效输出预留 |
| `soft_compress_tokens` | INTEGER NOT NULL CHECK(soft_compress_tokens >= 0) | 软阈值（tokens） |
| `hard_rotate_tokens` | INTEGER NOT NULL CHECK(hard_rotate_tokens >= 1) | 硬阈值（tokens） |
| `used_tokens` | INTEGER NOT NULL DEFAULT 0 CHECK(used_tokens >= 0) | 当前占用 |
| `conservative_upper_bound_tokens` | INTEGER CHECK(conservative_upper_bound_tokens IS NULL OR conservative_upper_bound_tokens >= used_tokens) | `unknown` 计量时的保守上界；升至 `actual`/`estimated` 时置 `NULL`（见 §3.4） |
| `measurement_kind` | TEXT NOT NULL DEFAULT 'unknown' CHECK(IN ('actual','estimated','unknown')) | 计量来源 |
| `state` | TEXT NOT NULL DEFAULT 'normal' CHECK(IN ('normal','compress_pending','rotation_required','rotated','blocked')) | 上下文状态 |
| `last_checkpoint_id` | TEXT REFERENCES session_checkpoints(checkpoint_id) | 最近检查点（外键指检查点，非记忆对象） |
| `updated_at` | TEXT NOT NULL | 更新时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

校验：`soft_compress_tokens < hard_rotate_tokens`；`hard_rotate_tokens <= context_capacity_tokens - output_reserve_tokens`；`used_tokens <= context_capacity_tokens`。

**初始化时机（冻结）**：`session_context_states` 不在 Session 创建时预建，而是首次被 `get_session_context_state` / `record_context_usage` / `checkpoint_session` / `rotate_session` 访问时按需**原子初始化**——读取 `agent_sessions`（`project_id`/`profile_id`/`task_id`）确定难度：若有 `task_id`，只取 `tasks.current_revision_id`（`001_initial.sql:56`）对应修订上 `superseded_by IS NULL` 的**唯一** `context_assessments` 行（`revision_id = tasks.current_revision_id`，由 `uq_active_assessment_per_task_rev` 保证至多一行）；**无 `task_id`、无 `current_revision_id` 或该修订无 active 评估时一律保守置 D3**，绝不在多修订行中任取。再经 `resolve_context_budget` 解析容量/输出预留/软硬阈值写入本表（`state='normal'`、`used_tokens=0`）。并发首次初始化以 `session_id` 主键唯一约束收敛，败者按已存在行重读。Session 轮转时为**新 `session_id`** 同步初始化。**初始化后 `difficulty`/`config_id`/`context_capacity_tokens`/`output_reserve_tokens`/`soft_compress_tokens`/`hard_rotate_tokens` 均不可由本表写入路径变更**，只能通过受控轮转换新 Session 生效（见 §1.3 触发器）。

**1.2.6 `session_checkpoints`（Session 检查点）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `checkpoint_id` | TEXT PRIMARY KEY | 检查点身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `session_id` | TEXT NOT NULL REFERENCES agent_sessions(id) | 所属 Session |
| `artifact_id` | TEXT NOT NULL REFERENCES memory_artifacts(artifact_id) | 检查点内容引用 |
| `checkpoint_seq` | INTEGER NOT NULL CHECK(checkpoint_seq >= 1) | 会话内序号 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 创建者 |
| `created_at` | TEXT NOT NULL | 创建时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(session_id, checkpoint_seq)`、`UNIQUE(project_id, idempotency_key)`。

**1.2.7 `session_handoff_packets`（标准交接包）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `handoff_id` | TEXT PRIMARY KEY | 交接包身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `task_id` | TEXT REFERENCES tasks(id) | 关联任务 |
| `revision_id` | TEXT REFERENCES task_revisions(id) | 关联修订 |
| `mandate_id` | TEXT REFERENCES task_mandates(id) | 授权引用（不授予新权限） |
| `previous_session_id` | TEXT NOT NULL REFERENCES agent_sessions(id) | 轮出 Session |
| `new_session_id` | TEXT NOT NULL REFERENCES agent_sessions(id) | 轮入 Session（轮转签发时即确定，落库即非空） |
| `old_lease_end_proof` | TEXT NOT NULL | 旧租约结束证明（引用/摘要，非凭据） |
| `goal_acceptance_ref` | TEXT NOT NULL | 目标与验收引用 |
| `git_sha` | TEXT NOT NULL | Git SHA / 持久化改动基线 |
| `changed_refs_json` | TEXT NOT NULL DEFAULT '[]' | 改动引用 |
| `evidence_refs_json` | TEXT NOT NULL DEFAULT '[]' | 证据引用 |
| `unfinished_json` | TEXT NOT NULL DEFAULT '[]' | 未完成项 |
| `environment_json` | TEXT NOT NULL DEFAULT '{}' | 执行环境摘要 |
| `knowledge_refs_json` | TEXT NOT NULL DEFAULT '[]' | 知识引用 |
| `spill_refs_json` | TEXT NOT NULL DEFAULT '[]' | Spill/记忆引用 |
| `pending_external_side_effects_json` | TEXT NOT NULL DEFAULT '[]' | 待核外部副作用 |
| `credential_scan` | TEXT NOT NULL DEFAULT 'clean' CHECK(credential_scan = 'clean') | 长期凭据阻断锚点 |
| `recovery_status` | TEXT NOT NULL DEFAULT 'pending' CHECK(IN ('pending','recovered','blocked')) | 恢复状态 |
| `blocked_reason` | TEXT | 恢复受阻原因 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 创建者 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, idempotency_key)`。校验：`recovery_status != 'blocked' OR blocked_reason IS NOT NULL`。`WORKER` 可见性：若交接包引用的任一 artifact、或 `previous_session_id`/`new_session_id` 下任一 `memory_artifacts` 为 `restricted_test`，`get_session_handoff` 对 `WORKER` 一律返回 `session_handoff_not_found`(404)，不返回正文或引用（见 §2.4）。

### 1.3 索引与不可变/追加触发器（纳入 `TR-P4-MIGRATION-ASSERTIONS-001`）

允许的 `memory_references.target_object_type`（源固定为 `memory_artifact`）：

```text
memory_artifact | event | thread | task | revision | agent_instance
| agent_session | async_tool | delivery | evidence | audit | git_delivery
| knowledge_entry | skill
```

唯一/查询索引与 §1.2 一一具名：`uq_memory_artifacts_project_idem`（`UNIQUE(project_id, idempotency_key)`）、`uq_memory_references_edge`、`uq_context_assessments_project_idem`、`uq_active_assessment_per_task_rev`、`uq_session_budget_configs_profile_difficulty_policy`（`UNIQUE(project_id, profile_id, difficulty, policy_version)`）、`uq_session_checkpoints_session_seq`、`uq_session_checkpoints_project_idem`、`uq_session_handoff_packets_project_idem`；查询索引见各表小节。

不可变/追加触发器（冻结）：

- `memory_artifacts`：`artifact_id`/`project_id`/`artifact_kind`/`storage_sha256`/`raw_preserved`/`created_at` 不可变；`storage_mode` 在 `BEFORE UPDATE` 中**仅允许** `'inline' → 'spill'` 单向一次变更（禁止回退 `'spill' → 'inline'`，禁止其它跳跃；INSERT 初始值允许 `'inline'` 或 `'spill'`）；`BEFORE DELETE` 仅允许 `artifact_kind='recall_view' AND retention_class='ephemeral'`，其余一律拒绝（原文不静默丢弃）。
- `memory_references`：`BEFORE UPDATE` 全列不可变，任何 UPDATE 拒绝；`BEFORE DELETE` 一律拒绝（append-only）。
- `context_assessments`：`assessment_id`/`project_id`/`task_id`/`revision_id`/四项特征分/`difficulty`/`evidence_complete`/`policy_version`/`created_at` 不可变；`superseded_by` 仅允许 `NULL → 非 NULL` 单向一次。
- `session_budget_configs`：`config_id`/`project_id`/`profile_id`/`difficulty`/`policy_version`/`created_at` 不可变；容量/阈值/比率仅可经有权治理动作创建新 `policy_version` 行，唯一索引保证同 `project_id × profile_id × difficulty × policy_version` 仅一行。
- `session_context_states`：`session_id`/`project_id`/`profile_id`/`difficulty`/`config_id`/`context_capacity_tokens`/`output_reserve_tokens`/`soft_compress_tokens`/`hard_rotate_tokens` **不可变**（在 DB 层彻底杜绝单 Session 调大预算）；`used_tokens`/`conservative_upper_bound_tokens`/`measurement_kind`/`state`/`last_checkpoint_id`/`updated_at`/`version` 可变。
- `session_checkpoints`：全列不可变，`BEFORE DELETE` 一律拒绝。
- `session_handoff_packets`：`handoff_id`/`project_id`/`task_id`/`revision_id`/`mandate_id`/`previous_session_id`/`new_session_id`/`created_at` 及全部必含字段列不可变；仅 `recovery_status`/`blocked_reason`/`updated_at`/`version` 可变；`recovery_status` 仅 `pending → recovered|blocked` 单向，`blocked` 后不可回 `pending`；`DELETE` 一律拒绝。

迁移断言（签署后写入）：迁移数量 `19 → 20`；`001`–`019` 校验和零变化；上述 7 表/全部唯一与查询索引/全部触发器存在；`PRAGMA foreign_keys=1`；`PRAGMA integrity_check` 为 `ok`；`PRAGMA journal_mode=WAL`；`020` 为纯追加且零 `ALTER`/`DROP` 既有对象。

### 1.4 迁移纪律

- `020` 只能由 **P4-S1** 引入；P4-S2..S4 零新增 `.sql`。
- `020` 落盘前须另签 `TR-P4-MIGRATION-ASSERTIONS-001`；P4-S1 过审后该断言自动失效，后续切片零迁移。
- `TR-P4-MIGRATION-ASSERTIONS-001` 的**精确白名单**（允许变更的旧测试文件路径与字面量）由**总管**于本契约冻结后在 `docs/plans/phase0-phase1-contract-prep.md` 统一签发；本文档只登记断言类别与门禁，不越权签发白名单。
- `migrations/` 在本阶段固定 19 份零 diff，`020` 仅在 P4-S1 授权实施时新增为第 20 份。

---

## 2. Memory Engine（Inline & Spill、Chain of Recall 与授权隔离）

### 2.1 原文自动持久化（冻结）

- Harness 自动持久化可获取的原始记录（命令、事件、工具结果、Git 基线、证据、检查点、引用），维护索引、对象 ID、权限、版本、保留与淘汰策略；Agent 只是生产者和消费者。
- 任何可获取的原文均以 `memory_artifacts`（`artifact_kind='raw'` 或 `'spill'`，`raw_preserved=1`）持久化；工具结果同受约束。
- **绝不静默丢原文**：超出注入预算时改走 Spill 并返回可追溯引用，不删除原始记录（删除仅允许 `recall_view` + `ephemeral`，见 §1.3）。

### 2.2 Inline & Spill（冻结语义，阈值可配置）

- 预算内注入必要内容；`storage_mode='inline'` 表示当前可注入。
- **自动 Spill 判定（冻结）**：`persist_memory_artifact` 以 `inline_budget_bytes`（可选入参，默认 65536 字节）为确定性阈值；`byte_size <= inline_budget_bytes` 保持 `'inline'`，超过则在同一写事务内自动执行 Spill（见下），并返回可追溯引用。`P4-MEM-POS-01` 以此判定口径为断言依据。
- **显式 Spill（`spill_memory_artifact`）冻结语义**：
  1. 校验入参 `storage_sha256` 与源对象（`storage_sha256`）一致，不一致 → `validation_error`(422)，零落库；
  2. 在同一写事务新建 `artifact_id=<new_spill_id>` 对象：`artifact_kind='spill'`、`storage_mode='spill'`、`raw_preserved=1`、`storage_ref`/`storage_sha256` 与源一致、`byte_size`/`token_estimate` 继承或重新计量；
  3. 同事务写 `memory_references(source_artifact_id=<new_spill_id>, target_object_type='memory_artifact', target_object_id=<source_id>, relation='spill_of')` 指向**源对象**（源对象是该边的 target，非 source，从而不触发 §1.2.2 自引用禁止）；
  4. 同事务将源对象 `storage_mode` 由 `'inline'` 置为 `'spill'`（单向，触发器仅允许 `'inline' → 'spill'`）；源对象 `storage_sha256` 不变，因此不违反 §1.3 不可变约束。
- Inline 与 Spill 是**注入策略**而非第二份正文：源对象与 `spill` 对象的 `storage_sha256` 恒等，不得因 Spill 复制出不一致正文。
- 工具结果、Recall 视图与压缩产物遵循同一约束；不得以"超预算"为理由丢弃原文。

### 2.3 Chain of Recall（冻结）

- Harness 建立并控制引用链，Agent 按需召回、逐级读取；不要求整个历史一次注入。
- 召回规模硬限（服务层参数，默认值冻结、可下调不可越界）：`max_hops <= 4`、`max_artifacts <= 64`、`max_bytes <= 262144`。
- 硬限判定分级（冻结）：在**形式校验阶段**（不触库、先于存在性/授权）即判定——`max_hops > 4` / `max_artifacts > 64` / `max_bytes > 262144` 返回专用码 `memory_recall_limit_exceeded`(422)，**不归入 `validation_error`**；`<= 0` 或类型非法仍返回 `validation_error`(422)。
- 硬限以内调用：若实际引用链长于本次上限，按上限**截断**并成功返回（不注入越界正文、不带越界引用，不因图链长本身返回 422）。
- 召回只沿 `memory_references` 与 `event_references` 的**有权**边展开；每级均按 `project_id` 与 `visibility_scope` 过滤，不整图一次性注入。

### 2.4 授权隔离与防存在性探测（冻结，复用 `phase3` §5.3 铁律）

1. 先 `_precheck_actor_type(actor, action)`：`actor_type` 无权限即 `403`（零读取）。
2. 有权角色按单对象 `artifact_id`/`session_id`/`handoff_id` 定位：不存在或归属调用方无权访问的项目，统一 `404`（不泄露存在性）。
3. `create_memory_reference`（P4-S2）调用方有权访问两端但记忆引用跨项目/跨可见性写边 → `memory_artifact_scope_violation`(422)，零落库；任一端不存在或无权重叠统一 `404`（不泄露存在性）。
4. `restricted_test` 关联的记忆对象对 `WORKER` **彻底隐藏**（读/召回/检查点/交接均按 `404` 处理，不泄露存在性）：
   - `list_session_checkpoints`：按检查点关联 `artifact_id` 的 `visibility_scope`，以及该 `session_id` 下是否存在任一 `restricted_test` 记忆对象判定；命中则对 `WORKER` 返回 `session_not_found`(404)。
   - `get_session_handoff`：若其引用的任一 artifact、或 `previous_session_id`/`new_session_id` 下任一 `memory_artifacts` 为 `restricted_test`，对 `WORKER` 一律返回 `session_handoff_not_found`(404)，不返回任何正文或引用。
5. 跨项目、失权、Mandate 失效或超出 `PROJECT_ROLE_CAP` 一律拒绝；`SUPREME` 非越权豁免，仍受可见性与跨项目边界约束。

### 2.5 礼部候选隔离（冻结）

- Agent 可提炼经验并写入 `memory_artifacts(artifact_kind='knowledge_candidate')`，仅作**候选**。
- 正式知识/ Skill 必须经 `013`/`knowledge.py` 既有 `submit_knowledge_entry` / `review_knowledge_entry` / `submit_skill` / `review_skill` 审核链；Phase 4 不得直接把候选写成正式知识，也不得绕过礼部版本与审核事件。
- 未经验证的候选不作为正式知识；不设常驻记忆管理 Agent，不新增审批 Agent。

### 2.6 禁止内容（冻结）

- 禁止持久化或注入长期凭据、密钥、Token、Cookie、私钥、密码。
- 禁止泄露私人目录内容、不可见推理、超授权日志。
- 命中敏感模式的服务入口返回 `memory_secret_forbidden`(422)，零落库，并写 `audit_events` 动作 `memory.secret.rejected`；交接包命中返回 `session_handoff_credential_forbidden`(422)。

---

## 3. 确定性 D1–D4 分级、Profile×D 阈值与三类预算协同

### 3.1 结构化特征与确定性评分（冻结，纯函数）

Harness 使用可观察的结构化任务特征确定等级，不由 LLM 任意定级。四个维度各取 `0..3`：

| 维度 | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| `scope`（影响范围） | 单文件 | 同模块多文件 | 跨模块 | 跨项目/跨系统 |
| `dependency`（依赖） | 无 | 同模块线性 | 跨模块/外部依赖 | 未知或疑似环 |
| `clarity`（需求明确度） | 明确验收 | 部分明确 | 存在歧义 | 缺失/不可判定 |
| `verification`（验证复杂度） | 单元测试 | 集成测试 | 真实 CLI/端到端 | 人工验收/不可验证 |

评分：`score = scope + dependency + clarity + verification`（`0..12`）。该四维**等权相加**与 §3.2 证据不足保守策略是本地确定性默认 `policy_version` 的实现，响应 Master PRD §6.1 的确定性分级要求；正式算法与权重仍待真实数据实测后由新 `policy_version` 冻结，届时旧评估通过 `superseded_by` 受控替换。

| score | difficulty |
| --- | --- |
| 0–2 | D1 |
| 3–5 | D2 |
| 6–8 | D3 |
| 9–12 | D4 |

### 3.2 证据不足与重分级（冻结）

- 缺失/`None` 特征一律记 `3` 并置 `evidence_complete=0`；计算后若 `difficulty < D3`，保守提升至 **D3**。证据完整时才允许 D1/D2。
- 子任务按自身 `task_id`/`revision_id` 独立评估，不继承父任务等级。
- 新增客观证据允许重新分级：新增 `context_assessments` 行，旧行 `superseded_by` 指向新行（单向一次）；预算变化必须通过**受控 Session 轮转**生效，不得直接改写现有 `session_context_states` 的难度或容量。
- 旧评估写回或并发替换 → `context_assessment_stale`(409)，零脏写。

### 3.3 Profile × D1–D4 默认矩阵与配置边界（冻结默认基线）

`profile_tier` 由 `agent_profiles.role_kind` 确定性映射（缺省保守）：

| `role_kind` | 默认 `profile_tier` |
| --- | --- |
| `router` / `patrol` | economy |
| `tester` / `coder` | standard |
| `reviewer` | high |
| `planner` | frontier |
| `custom` | economy（可显式配置升档，须有权治理动作） |

容量（tokens）默认矩阵：

| tier \ D | D1 | D2 | D3 | D4 |
| --- | --- | --- | --- | --- |
| economy | 32768 | 49152 | 65536 | 98304 |
| standard | 49152 | 65536 | 98304 | 131072 |
| high | 65536 | 98304 | 131072 | 163840 |
| frontier | 98304 | 131072 | 163840 | 196608 |

输出预留（tokens）默认矩阵：

| tier \ D | D1 | D2 | D3 | D4 |
| --- | --- | --- | --- | --- |
| economy | 4096 | 6144 | 8192 | 12288 |
| standard | 6144 | 8192 | 12288 | 16384 |
| high | 8192 | 12288 | 16384 | 20480 |
| frontier | 12288 | 16384 | 20480 | 24576 |

阈值默认：`soft_compress_ratio=60`、`hard_rotate_ratio=85`；`soft_compress_tokens=floor(capacity*60/100)`、`hard_rotate_tokens=floor(capacity*85/100)`。

配置边界（冻结，越界 `validation_error`(422)，零落库）：
- `1024 <= context_capacity_tokens <= 2097152`；
- `0 <= output_reserve_tokens < context_capacity_tokens`；
- `1 <= soft_compress_ratio < hard_rotate_ratio <= 100`；
- `floor(capacity*hard_rotate_ratio/100) <= capacity - output_reserve_tokens`；
- 配置只允许有权治理动作写入；**Agent 不得自行调大**本 Session 预算；硬限不因任何优先级或轮转被放宽。

以上数值源自 Master PRD §6.3 候选区间（32K–192K、60%/85%）并冻结为默认基线；真实模型/CLI 能力验证后由配置覆盖，覆盖只能经有权治理动作并在受控轮转后生效。

**`resolve_context_budget` 确定性选择规则（冻结）**：

1. 传 `policy_version`：按 `(project_id, profile_id, difficulty, policy_version)` 精确查 `session_budget_configs`；命中返回该行，未命中 → `context_budget_not_configured`(422)。
2. 未传 `policy_version`：取该项目该 `profile_id × difficulty` 下 `created_at` 最新的配置行（同时间戳以 `config_id` 降序确定性打破平局）；无任何配置行 → 回落本节冻结默认矩阵（按上述 `role_kind → profile_tier` 映射取容量/输出预留/软硬阈值）。
3. 返回标注来源：显式配置行 `source='configured'`（并在 `session_context_states.config_id` 记录该 `config_id`）；回落默认矩阵 `source='default_matrix'` 且 `config_id=NULL`。同一输入在数据不变时必须返回同一结果（确定性，无随机、无 LLM 参与）。

### 3.4 `actual` / `estimated` / `unknown` 计量与保守上界（冻结）

- `actual`：执行器提供精确 token 计数。
- `estimated`：`used_tokens` 入参为**本次上报累计值**（reported）；服务端确定性施加保守上抬 `ceiled = ceil(reported * 110 / 100)`（系数默认 `+10%`，可由冻结策略版本替代），`+10%` **仅作用于本次申报值**，再按 `used_tokens = max(已落库 used_tokens, ceiled)` 单调不减写入；**严禁对已落库累计列重复乘 1.10**；记 `measurement_kind='estimated'`。
- `unknown`：无可观测计量时，入参必须提供可验证的 `conservative_upper_bound_tokens`；缺失即阻断相关调用（`context_budget_unknown`(422)），零落库；提供则以上界写入 `used_tokens` 并同步记录 `conservative_upper_bound_tokens`，不记为零或无限，不得冒充达标。
- 上界维护（冻结）：`measurement_kind` 由 `unknown` 升至 `actual`/`estimated` 时，服务端将 `conservative_upper_bound_tokens` 置 `NULL`（避免后续 `used_tokens` 增长撞上 `>= used_tokens` CHECK）；维持 `unknown` 继续上报时，新上界须 `>= 原上界`，并在同一事务同步更新 `used_tokens` 与 `conservative_upper_bound_tokens`。
- 计量声明不可降级：`actual` 不得回写为 `estimated`/`unknown`；单次调用只能使 `used_tokens` 单调不减（除受控轮转新建 Session）。
- `used_tokens > context_capacity_tokens` → `context_usage_overrun`(409)，零脏写。

### 3.5 与 `016` 三类预算协同（冻结）

| 预算 | 事实源 | 协同规则 |
| --- | --- | --- |
| Session 上下文 | `020.session_context_states` | 只判定本 Session 软/硬阈值，不单独计费 |
| Task 累计消耗 | `016.task_budget_envelopes` / `budget_reservations` | 每次真实调用按既有原子预留/结算一次；轮转**不重复**占用或计费父预算 |
| Account/资源 | `016.budget_pools` / `account_pool_entries` | 沿用既有并发槽位、次数、token/金额硬限与未知上界 |

硬规则：父子预算不重复占用或计费；`unknown` 用量按 `conservative_held` 保守占用直至可靠对账；无可靠控制即阻断该场景，不把受限模式当最终通过；槽位/次数不等于精确 token，不替代本 Session 治理验收。

---

## 4. Session 压缩、强制轮转与标准交接恢复

### 4.1 软/硬阈值状态机（冻结）

`normal → compress_pending`（`used_tokens >= soft_compress_tokens`）→ `rotation_required`（`used_tokens >= hard_rotate_tokens`）→ `rotated`；不可恢复则为 `blocked`。

- 逼近硬限前 Harness 自动压缩并准备交接；触及硬限强制轮转。
- `rotation_required`/`blocked` 状态下拒绝继续同 Session 的重型调用（`context_budget_exceeded`(409)），**不允许 Agent 自行增大该 Session 预算**。
- 状态迁移只经确定性服务入口，且必须以 CAS（`version`）推进，`rowcount != 1` → `session_context_stale`(409)。

### 4.2 自动压缩与检查点（冻结）

- 在 `compress_pending` 触发：生成 `memory_artifacts(artifact_kind='checkpoint')` + `session_checkpoints`，刷新 `last_checkpoint_id`，将超预算原文改 `storage_mode='spill'`（保留 `raw_preserved=1`）。
- 压缩只减少注入规模，不删除原文，不改变既有事件/任务事实。
- 检查点幂等：同键同载荷返回首次快照 `deduped=True`；同键异载荷 `idempotency_conflict`(409)。

### 4.3 强制轮转与旧租约结束证明（冻结）

- Phase 4 `rotate_session(actor, session_id, *, reason, handoff_packet, idempotency_key)` **复用并联动既有 `service.py::rotate_agent_session`**（不另建第二套 Session 轮转、不双轨写 `agent_sessions`），但**不得直接把既有外层入口当独立事务调用**：既有 `rotate_agent_session` 在 `service.py:11486` 自带 `session.begin()`，而 `db.py` 的 `core_transaction` 通过 `_CoreGuardSession` **确定性阻断嵌套 `begin()`**。因此 Phase 4 必须**复用/抽出同事务内部实现**（把既有关闭/签发主体抽成接受外部 `session` 的内部函数，由调用方统一开启单事务），不得在 `core_transaction` 内再次 `begin()`。
- 单事务原子步骤（提交前全部成功或全部回滚）：
  1) 核验旧 Session 处于 `active`（`agent_instances.current_session_id` 指向它）；
  2) **同事务核验 `execution_leases` 无该实例 `active` 租约**（或同事务把旧租约核销为 `released` 等非 `active` 终态）；
  3) 关闭旧 Session（`status='rotated'`/`closed_at`/`close_reason`），并将本 Session `session_context_states.state` 置 `'rotated'`（CAS `version`）；
  4) 签发新 `agent_sessions`（`seq_no+1`、`previous_session_id` 指向旧 Session）并更新 `agent_instances.current_session_id`；
  5) 写 `session_handoff_packets(previous_session_id=<old>, new_session_id=<new>, recovery_status='pending')` 并回填 `old_sess.handoff_ref = handoff_id`；
  6) 为新 `session_id` 初始化 `session_context_states`（见 §1.2.5）。
  上述步骤必须在**同一事务提交前**完成，任一失败整笔回滚，不得留下半笔关闭或半笔签发。
- 旧租约结束证明（冻结）：`old_lease_end_proof` 落库值**只用服务端同事务核验结果**（结构化摘要：租约 ID + 核销后状态 + 时间/版本；无租约时允许 `lease_id` 为空、`status=absent`），调用方若在 `handoff_packet` 中携带 `old_lease_end_proof` 字段则**直接忽略**（不要求调用方字符串与服务端证明相等，也不以调用方字符串充当证明）。**有未核销 `active` 租约时直接返回 `session_rotation_conflict`(409)、零脏写，且不得像既有 `service.py:11633` 那样把该 `active` 租约改挂到新 Session**。
- `rotate_session` 返回 `new_session_id` 与 `handoff_id`。**`new_session_id` 由服务端在轮转时确定性签发并写入交接包，调用方不得传入**（`handoff_packet` 中若携带 `new_session_id` 一律 `validation_error`(422)）；由此消除「轮转置空、恢复回填」的旧矛盾——`.pending` 状态即已非空，恢复只校验与置状态。
- 轮转保持 `Task` / `AgentInstance` 逻辑关联与 Phase 3 订阅连续性；旧 Session 的订阅关系按 Phase 3 语义保持，不因轮转丢事件。
- 并发轮转/旧 Session 非 `active`/`agent_instances.current_session_id` 不匹配/旧租约未核销 → `session_rotation_conflict`(409)，零脏写。

### 4.4 标准交接包必含字段与长期凭据阻断（冻结）

必含字段（与 `session_handoff_packets` 落库行 1:1）：Task / Revision、目标与验收（`goal_acceptance_ref`）、Mandate、Git SHA / 持久化改动（`git_sha`、`changed_refs_json`）、证据（`evidence_refs_json`）、未完成项（`unfinished_json`）、环境（`environment_json`）、旧租约结束证明（`old_lease_end_proof`，由服务端同事务核验写入，调用方无需提供、若携带则忽略）、知识引用（`knowledge_refs_json`）、Spill/记忆引用（`spill_refs_json`）、待核外部副作用（`pending_external_side_effects_json`）。

- 长期凭据阻断：交接包文本字段经确定性敏感模式扫描；命中 → `session_handoff_credential_forbidden`(422)，零落库，写 `audit_events` 动作 `memory.handoff.secret_rejected`。`credential_scan` 必须为 `clean` 才可落库。
- 必含字段缺失 → `session_handoff_incomplete`(422)，零落库。
- 交接包不自动扩大 Mandate、预算、工具或项目权限。

### 4.5 恢复语义（冻结）

- `recover_session(actor, handoff_id, *, new_session_id=None, idempotency_key)`：校验 `handoff_id` 存在且属本项目、`recovery_status='pending'`；校验目标 Session（传则必须等于该交接包已签发的 `new_session_id`，否则默认取交接包 `new_session_id`）、Task 状态、Mandate、Phase 3 订阅与 Spill 引用完整性。
- **通过** → 置 `recovery_status='recovered'`（CAS，单向）。
- **不通过** → **在独立事务中**持久化 `recovery_status='blocked'` + 非空 `blocked_reason` 并提交，之后再返回 `session_recovery_blocked`(409)，避免 409 回滚吞掉 `blocked` 落库；**不伪造成功**，不将局部恢复标为达标。
- 恢复必须保持 Task 状态、Phase 3 订阅与引用可追溯；跨 Session/兼容执行器恢复失败即明确受阻。
- 重复恢复幂等返回首次结果（已 `blocked` 返回 `blocked` 快照，已 `recovered` 返回首次快照）；非法状态推进 → `session_recovery_blocked`(409)。

### 4.6 与 `TD-P3-ASYNC-MANDATE-001` 的边界（冻结）

`TD-P3-ASYNC-MANDATE-001` 为 Phase 3 受控技术债，**保持独立**：Phase 4 不在本切片中顺带修复、扩展或关闭该债务，也不将其作为 Phase 4 准入或退出条件。Phase 4 只在其自身范围内保证记忆/Session 语义不依赖该债务；若后续需要联动，须单独任务修订与授权。

---

## 5. 服务入口、HTTP 路由、`ACTION_ROLES`、Schema、幂等与错误码

### 5.1 模块归属（冻结）

- 新增 `control_plane/memory.py`（标准 Python 模块，**不得**新增 `Protocol`/`ABC` 子类），承载 Phase 4 服务入口与确定性辅助函数。
- 模型落入既有 `control_plane/models.py` 的纯追加 ORM 定义；路由并入既有 `control_plane/api.py`；Schema 并入 `control_plane/schemas.py`。
- `ACTION_ROLES` 接入既有 `control_plane/service.py`；不另建第二套权限表。

### 5.2 服务入口（冻结接口语义，`[需开发]`）

| 服务入口 | 动作 |
| --- | --- |
| `persist_memory_artifact(actor, project_id, *, task_id=None, session_id=None, event_id=None, artifact_kind, storage_ref, storage_sha256, byte_size, token_estimate=None, measurement_kind, visibility_scope, retention_class, ttl_at=None, inline_budget_bytes=None, idempotency_key)` | 自动持久化原文/外溢对象（超 `inline_budget_bytes` 自动 Spill，见 §2.2） |
| `spill_memory_artifact(actor, artifact_id, *, storage_ref, storage_sha256, idempotency_key)` | 显式外存并保留可追溯引用（校验 `storage_sha256` 与源一致，见 §2.2） |
| `get_memory_artifact(actor, artifact_id)` | 只读单对象（按可见性过滤） |
| `recall_memory(actor, project_id, *, anchor_object_type, anchor_object_id, task_id=None, session_id=None, max_hops=2, max_artifacts=16, max_bytes=65536)` | Chain of Recall 逐级召回（只读） |
| `create_memory_reference(actor, artifact_id, *, target_object_type, target_object_id, relation, idempotency_key)` | 显式建记忆引用边（P4-S2；跨项目/跨可见性有权写边 → `memory_artifact_scope_violation`(422)） |
| `assess_task_context(actor, task_id, *, revision_id=None, features, policy_version, idempotency_key)` | 确定性 D1–D4 评估 |
| `resolve_context_budget(actor, profile_id, *, difficulty, policy_version=None)` | 只读解析 Profile×D 预算（选择规则见 §3.3） |
| `upsert_session_budget_config(actor, profile_id, *, difficulty, context_capacity_tokens, output_reserve_tokens, soft_compress_ratio, hard_rotate_ratio, policy_version, idempotency_key)` | 写入/更新 Profile×D 预算配置（P4-S1；仅 `SUPREME`/`DEVELOPER`，见 §5.4） |
| `record_context_usage(actor, session_id, *, used_tokens=None, measurement_kind, conservative_upper_bound_tokens=None, expected_version=None, idempotency_key)` | 记录上下文计量并推进状态（`unknown` 无上界 → 422，见 §3.4） |
| `get_session_context_state(actor, session_id)` | 只读上下文状态（首次访问按 §1.2.5 初始化） |
| `checkpoint_session(actor, session_id, *, checkpoint_ref, checkpoint_sha256, idempotency_key)` | 自动压缩检查点 |
| `list_session_checkpoints(actor, session_id, *, limit=50)` | 只读列出 Session 检查点（P4-S4，`limit` 1–200） |
| `rotate_session(actor, session_id, *, reason, handoff_packet, idempotency_key)` | 强制轮转并写交接包（复用既有 `rotate_agent_session`，见 §4.3） |
| `get_session_handoff(actor, handoff_id)` | 只读交接包 |
| `recover_session(actor, handoff_id, *, new_session_id=None, idempotency_key)` | 恢复交接（失败独立事务落 `blocked`，见 §4.5） |

纪律：所有入口先 `_precheck_actor_type`；写入口要求非空 `idempotency_key`；读入口不接受幂等键。

### 5.3 最小 HTTP 路由（`[需开发]`）

| 方法 | 路径 | 服务入口 | 切片 |
| --- | --- | --- | --- |
| POST | `/api/v1/projects/{project_id}/memory/artifacts` | `persist_memory_artifact` | P4-S2 |
| POST | `/api/v1/memory/artifacts/{artifact_id}/spill` | `spill_memory_artifact` | P4-S2 |
| GET | `/api/v1/memory/artifacts/{artifact_id}` | `get_memory_artifact` | P4-S2 |
| POST | `/api/v1/memory/artifacts/{artifact_id}/references` | `create_memory_reference` | P4-S2 |
| POST | `/api/v1/projects/{project_id}/memory/recall` | `recall_memory` | P4-S2 |
| POST | `/api/v1/tasks/{task_id}/context-assessment` | `assess_task_context` | P4-S1 |
| GET | `/api/v1/profiles/{profile_id}/context-budget` | `resolve_context_budget` | P4-S1 |
| POST | `/api/v1/profiles/{profile_id}/context-budget` | `upsert_session_budget_config` | P4-S1 |
| GET | `/api/v1/sessions/{session_id}/context-state` | `get_session_context_state` | P4-S3 |
| POST | `/api/v1/sessions/{session_id}/context-usage` | `record_context_usage` | P4-S3 |
| POST | `/api/v1/sessions/{session_id}/checkpoints` | `checkpoint_session` | P4-S4 |
| GET | `/api/v1/sessions/{session_id}/checkpoints` | `list_session_checkpoints` | P4-S4 |
| POST | `/api/v1/sessions/{session_id}/rotate` | `rotate_session` | P4-S4 |
| GET | `/api/v1/session-handoffs/{handoff_id}` | `get_session_handoff` | P4-S4 |
| POST | `/api/v1/session-handoffs/{handoff_id}/recover` | `recover_session` | P4-S4 |

### 5.4 新增 `ACTION_ROLES`（冻结）

| `action` 键 | 允许 `actor_type` | 对应服务入口 |
| --- | --- | --- |
| `memory.artifact.write` | SUPREME / DEVELOPER / AGENT | `persist_memory_artifact` |
| `memory.artifact.spill` | SUPREME / DEVELOPER / AGENT | `spill_memory_artifact` |
| `memory.artifact.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `get_memory_artifact` |
| `memory.reference.write` | SUPREME / DEVELOPER / AGENT | `create_memory_reference` |
| `memory.recall` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `recall_memory` |
| `memory.context.assess` | SUPREME / DEVELOPER / AGENT | `assess_task_context` |
| `memory.context.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `resolve_context_budget` / `get_session_context_state`（共用） |
| `memory.context.record` | SUPREME / DEVELOPER / AGENT / WORKER | `record_context_usage` |
| `memory.budget.configure` | SUPREME / DEVELOPER（**显式排除 AGENT / WORKER / TESTER**） | `upsert_session_budget_config` |
| `session.checkpoint.write` | SUPREME / DEVELOPER / AGENT / WORKER | `checkpoint_session` |
| `session.checkpoint.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `list_session_checkpoints` |
| `session.rotate` | SUPREME / DEVELOPER / AGENT | `rotate_session` |
| `session.recover` | SUPREME / DEVELOPER / AGENT | `recover_session` |
| `session.handoff.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `get_session_handoff` |

约束：上表只声明 `actor_type` 准入；实际仍叠加项目成员资格、Task Mandate、可见性与对象归属。`WORKER`/`TESTER` 不得持久化正式记忆、评估 D 等级、强制轮转或恢复；**`memory.budget.configure` 仅限 `SUPREME`/`DEVELOPER`**，`AGENT`/`WORKER`/`TESTER` 调用一律 `403`（落实 `P4-BUDGET-NEG-03`「Agent 自行调大预算 → 403」）；`restricted_test` 对 `WORKER` 彻底隐藏：`list_session_checkpoints`/`get_session_handoff` 命中所属 `restricted_test` 时分别以 `session_not_found`/`session_handoff_not_found` 的 `404` 隐藏（见 §2.4）；`SUPREME` 非越权豁免。

### 5.5 Schema 约束（冻结，全部 `extra="forbid"`）

| Schema | 关键字段约束 |
| --- | --- |
| `MemoryArtifactCreate` | `artifact_kind` 枚举；`storage_ref` 长度 1–500；`storage_sha256` 64 位小写 hex；`byte_size >= 0`；`measurement_kind` 枚举；`visibility_scope` 4 枚举；`retention_class` 枚举；`ephemeral` 必须 `ttl_at`；`inline_budget_bytes` 可选 1–2097152 |
| `MemoryArtifactSpill` | `storage_ref` 非空；`storage_sha256` 64 位小写 hex（须与源一致） |
| `MemoryReferenceCreate` | `target_object_type` 取 §1.3 允许列表枚举；`target_object_id` 非空；`relation` 枚举（**排除 `spill_of`**，仅 `derived_from`/`recall`/`checkpoint`/`handoff`/`knowledge_candidate`/`correlation`，`spill_of` 只由 `spill` 内部产生） |
| `MemoryRecallQuery` | `anchor_object_type` 枚举；`max_hops`/`max_artifacts`/`max_bytes` 为整数，`<=0` 或类型非法 → `validation_error`(422)，超硬限（`max_hops>4`/`max_artifacts>64`/`max_bytes>262144`）→ 专用码 `memory_recall_limit_exceeded`(422)（形式校验阶段，见 §2.3/§5.6） |
| `ContextAssessmentCreate` | 四个特征分 0–3；`evidence_complete` 布尔；`policy_version` 非空 |
| `ContextUsageRecord` | `used_tokens` 可选（`int >= 0`；`unknown` 可空）；`measurement_kind` 枚举；`conservative_upper_bound_tokens` 可选（`int >= 0`；`unknown` 必填，否则 `context_budget_unknown`(422)）；`expected_version` 可选（`int >= 1`，CAS 支撑 `session_context_stale`(409)） |
| `SessionBudgetConfigUpsert` | `context_capacity_tokens` 1024–2097152；`output_reserve_tokens >= 0` 且 `< context_capacity_tokens`；`1 <= soft_compress_ratio < hard_rotate_ratio <= 100`；`policy_version` 非空 |
| `SessionCheckpointCreate` | `checkpoint_ref` 非空；`checkpoint_sha256` 64 位小写 hex |
| `SessionRotate` | `reason` 长度 1–500；`handoff_packet` 必含 §4.4 全部调用方字段（`old_lease_end_proof` 由服务端同事务核验写入，调用方若携带则忽略，不要求与服务端证明相等）；**不得携带 `new_session_id`**（服务端签发，携带即 422） |
| `SessionHandoffRecover` | 可选 `new_session_id`（若传须等于交接包已签发值） |

### 5.6 固定校验顺序、幂等与并发（冻结）

顺序固定：**身份预检（403）→ 形式参数/空幂等键校验（422）→ 项目/对象存在性与归属（404，跨项目同 404）→ `_authorize_write`（403）→ `_idempotent` 幂等回放（同键同载荷 `deduped`；同键异载荷 `idempotency_conflict`(409)）→ 业务/跨作用域/凭据/状态/CAS 校验（422/409）→ 写事务**。

形式校验（仅入参结构与必填、空 `idempotency_key`、枚举/长度/范围，不触库）恒先于存在性/授权/幂等；业务校验（跨项目作用域、凭据扫描、状态机推进、`version` CAS）恒在幂等回放之后，确保同键异载荷的确定性 409 **不被业务 422 提前截胡**。召回硬限（`max_hops>4`/`max_artifacts>64`/`max_bytes>262144`）属形式校验阶段的**专用 422**（`memory_recall_limit_exceeded`，不归 `validation_error`），同样先于存在性/授权；`<=0`/类型非法仍用 `validation_error`(422)。

- 写事务使用既有防死锁模式；文件型 SQLite 的经 `_reject` 审计路径不得在持写锁事务内开第二连接写 `audit_events`；409/422 拒绝须退出写锁后再审计。
- 幂等：同键同载荷返回首次快照并置 `deduped=True`；同键异载荷 `idempotency_conflict`(409)；读入口不做幂等。
- 并发：`session_context_states`、`session_handoff_packets`、`context_assessments` 以 `version` CAS 推进；`rowcount != 1` 按上表错误码零脏写拒绝。

### 5.7 错误码与状态码矩阵（`[需开发]`，复用优先）

| 错误码 | HTTP | 触发条件 |
| --- | --- | --- |
| `memory_artifact_not_found` | 404 | 记忆对象不存在（含跨项目/无权访问目标项目） |
| `memory_artifact_scope_violation` | 422 | 有权访问两端但记忆引用跨项目/跨可见性写边，零落库 |
| `memory_recall_limit_exceeded` | 422 | 召回 `max_hops>4`/`max_artifacts>64`/`max_bytes>262144`，形式校验阶段返回，非 `validation_error`；`<=0`/类型非法仍走 `validation_error` |
| `memory_secret_forbidden` | 422 | 持久化内容命中长期凭据/敏感模式 |
| `context_assessment_stale` | 409 | 旧评估写回/并发替换 |
| `context_budget_not_configured` | 422 | 显式传入 `policy_version` 未命中配置行（未传则回落 §3.3 默认矩阵，不报此码） |
| `context_budget_exceeded` | 409 | `used_tokens >= hard_rotate_tokens` 仍尝试继续同 Session |
| `context_budget_unknown` | 422 | 无可观测计量且无可靠保守上界，阻断 |
| `context_usage_overrun` | 409 | `used_tokens > context_capacity_tokens` |
| `session_not_found` | 404 | Session 不存在（含跨项目）；检查点关联 `restricted_test` 时对 `WORKER` 同码隐藏 |
| `session_rotation_conflict` | 409 | 并发轮转/旧 Session 非 `active`/旧租约未核销 |
| `session_handoff_not_found` | 404 | 交接包不存在（含跨项目）；引用任一 `restricted_test` artifact 或 session 时对 `WORKER` 同码隐藏 |
| `session_handoff_credential_forbidden` | 422 | 交接包含长期凭据，零落库 |
| `session_handoff_incomplete` | 422 | 交接包必含字段缺失 |
| `session_recovery_blocked` | 409 | 恢复失败或非法状态推进；如实受阻 |
| `session_context_stale` | 409 | 上下文状态旧 `version` 写回 |
| `forbidden` / `not_found` | 403 / 404 | 复用既有身份/对象拒绝 |
| `validation_error` | 422 | 入参/配置越界（复用） |
| `idempotency_conflict` | 409 | 同键异载荷（复用） |

---

## 6. 切片计划与 1:1 TDD 验收矩阵（覆盖 E2E-E）

### 6.1 切片计划（P4-S1..S4，冻结）

| 切片 | 主题 | 主要交付 | 依赖 | 迁移 |
| --- | --- | --- | --- | --- |
| P4-S1（P4-MIG） | `020` 迁移 + 模型 + 确定性 D 分级 + 预算解析与配置写入 | `020` + ORM + `assess_task_context` / `resolve_context_budget` / `upsert_session_budget_config` + 迁移测试 | Phase 1 `014`/`015`/`016`；Phase 3 `019` | **仅本切片引入 `020`**（先签 `TR-P4-MIGRATION-ASSERTIONS-001`） |
| P4-S2（P4-MEM） | Memory Engine、Inline & Spill、Chain of Recall、记忆引用建边、授权隔离、礼部候选隔离 | `persist/spill/get/recall/create_memory_reference` + 路由 + 测试 | P4-S1 | 零新增 `.sql` |
| P4-S3（P4-BUDGET） | D 分级服务化、Session 上下文状态与计量、`016` 协同 | `record_context_usage` / `get_session_context_state` + 状态机 + 测试 | P4-S1、P4-S2 | 零新增 `.sql` |
| P4-S4（P4-SESS） | 自动压缩、强制轮转、交接包、检查点枚举、恢复、E2E-E 收口 | `checkpoint/list_session_checkpoints/rotate/handoff/recover` + 路由 + 全链测试 | P4-S1..S3 | 零新增 `.sql` |

纪律：每切片先 TDD 红灯（可失败用例先行）再实现；完成须真实测试、静态必检与独立复核；不以模型自述或历史绿灯代替。`TR-P4-MIGRATION-ASSERTIONS-001` 的具体断言文本与旧测试白名单由**总管**在契约冻结后于 `docs/plans/phase0-phase1-contract-prep.md` 签发，P4-S1 过审后自动失效；本文档不越权签发该白名单。

### 6.2 用例编号与判定口径（冻结）

- 迁移：`P4-MIG-POS-01..02` / `P4-MIG-NEG-01..02`（4 条）。
- 记忆：`P4-MEM-POS-01..03` / `P4-MEM-NEG-01..03`（6 条）。
- 分级与预算：`P4-BUDGET-POS-01..02` / `P4-BUDGET-NEG-01..03`（5 条）。
- Session：`P4-SESS-POS-01..02` / `P4-SESS-NEG-01..03`（5 条）。
- E2E-E 全链：`P4-E2E-01..02`（2 条）。
- 合计 **22 条**，与 §6.3 表格行严格 1:1。

判定：正向用例必须真实执行并断言账本/状态/证据一致；负向用例必须断言确定性错误码、零脏写/零越权；任一无真实运行证据即维持 `[需开发]`/`[待验证]`。

### 6.3 TDD 验收矩阵

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P4-MIG-POS-01 | 正向 | 空库迁移至 `020` | 7 张表/全部唯一与查询索引/触发器存在；`foreign_keys=1`；`integrity_check=ok`；`journal_mode=WAL` |
| P4-MIG-POS-02 | 正向 | 对 `019` 既有数据升级 | 既有行零变化；`memory_artifacts`/`references` 可引用既有 `event_id`/`task_id`/`session_id` |
| P4-MIG-NEG-01 | 负向 | 校验 `001`–`019` 字节/校验和 | 零变化；`020` 无 `ALTER`/`DROP` 既有对象 |
| P4-MIG-NEG-02 | 负向 | 尝试 `UPDATE`/`DELETE` 不可变/追加行 | 触发器 `RAISE(ABORT)`；原文/引用/检查点不可被静默改写或删除 |
| P4-MEM-POS-01 | 正向 | 持久化可获取原文并超阈值 | `raw_preserved=1`；超阈值自动 `spill`；`storage_sha256` 一致；可追溯 |
| P4-MEM-POS-02 | 正向 | 从锚点逐级 Recall | 按链路召回，规模在硬限内；结果与引用一致 |
| P4-MEM-POS-03 | 正向 | Agent 提炼经验 | 仅落 `knowledge_candidate`；正式知识仍须礼部审核链 |
| P4-MEM-NEG-01 | 负向 | 跨项目/跨可见性/失权召回 | 无权访问另一项目统一 `404`；有权两端跨作用域写边 `memory_artifact_scope_violation`(422)，零落库 |
| P4-MEM-NEG-02 | 负向 | `WORKER` 读取 `restricted_test` 关联记忆；无权角色探测不存在 `artifact_id` | `404` 隐藏 / 身份预检先 `403`，零读取 |
| P4-MEM-NEG-03 | 负向 | 持久化含长期凭据内容；Recall 超硬限；硬限内但图链更长 | `memory_secret_forbidden`(422) 零落库；超硬限 `memory_recall_limit_exceeded`(422)；硬限内按上限截断成功返回，不注入越界正文 |
| P4-BUDGET-POS-01 | 正向 | 四类特征组合输入评分 | D1–D4 与 `score` 阈值严格一致；子任务独立评估 |
| P4-BUDGET-POS-02 | 正向 | 解析 Profile×D 预算并记录 `actual`/`estimated` 用量 | 容量/输出预留/软硬阈值与冻结矩阵一致；状态按软阈值推进 |
| P4-BUDGET-NEG-01 | 负向 | 证据不足/缺失特征 | 缺失记 3、`evidence_complete=0`；D1/D2 提升至至少 D3 |
| P4-BUDGET-NEG-02 | 负向 | `unknown` 且无可验证保守上界；或 `used_tokens` 超容量 | `context_budget_unknown`(422) 阻断；`context_usage_overrun`(409)，零脏写 |
| P4-BUDGET-NEG-03 | 负向 | Agent 自行调大预算；旧评估写回 | `403`/`validation_error`(422)；`context_assessment_stale`(409) |
| P4-SESS-POS-01 | 正向 | 达软阈值自动压缩 | 生成检查点与 `checkpoint` 对象；超预算原文转 Spill，原文保留 |
| P4-SESS-POS-02 | 正向 | 达硬阈值强制轮转 | 旧 Session `rotated` + `closed_at`；新 `session_id`；交接包字段齐全；Task/订阅连续 |
| P4-SESS-NEG-01 | 负向 | 触硬限仍尝试继续；并发轮转 | `context_budget_exceeded`(409)；`session_rotation_conflict`(409)，零脏写 |
| P4-SESS-NEG-02 | 负向 | 交接包含长期凭据；必含字段缺失 | `session_handoff_credential_forbidden`(422) / `session_handoff_incomplete`(422)，零落库 |
| P4-SESS-NEG-03 | 负向 | 恢复失败/非法状态推进 | `recovery_status='blocked'` + 非空原因；`session_recovery_blocked`(409)，不伪造成功 |
| P4-E2E-01 | 正向 | E2E-E 全链：重复投递/取消/断线/轮转后恢复引用与任务状态 | 事件身份与任务状态不丢；轮转后引用可追溯；Recall 结果与账本一致 |
| P4-E2E-02 | 负向 | E2E-E 越权召回与受限执行器 | 越权召回拒绝（`404`/`403`）；无可靠 token 控制时阻断，不把受限模式标为达标 |

### 6.4 诚实边界（冻结）

- 本地确定性可测：§6.3 全部 `P4-MIG`/`P4-MEM`/`P4-BUDGET`/`P4-SESS` 与 `P4-E2E-01` 的账本/状态/授权/迁移断言。
- `[暂不可行]`：真实在线执行器精确 token 观测与原生上下文热迁移；不得以本地模拟冒充真实 E2E-E 上下文测量通过。
- `[待验证]`：真实 CLI/API 的可观测性或可验证保守上界；未验证前仅允许保守上界场景，其他阻断。
- 绿色静态检查、Mock、离线确定性模拟各自只支持对应结论，不等于产品验收或 Phase 4 关闭。

---

## 7. 冻结结论与后续门禁

1. **本轮落盘**：本文件仅冻结 Phase 4 六项核心（`020` 迁移蓝图、Memory Engine / Inline & Spill / Recall、D1–D4 与 Profile×D 预算、Session 压缩/轮转/交接恢复、服务/路由/权限/Schema/错误码、切片与 TDD 矩阵），并绑定基线、继承约束与诚实边界。
2. **迁移门禁**：Phase 4 仅新增单份纯追加 `migrations/020_phase4_memory_context.sql`，且仅由 P4-S1 引入；落盘前须另签 `TR-P4-MIGRATION-ASSERTIONS-001`，`001`–`019` 零改写。
3. **编码准入**：本契约须经 `grok` 独立冻结审查通过后，由总管更新为 `FROZEN` 并登记 `BASELINE_MANIFEST.json`，方可进入 P4-S1 编码；未通过前所有 Phase 4 能力维持 `[需开发]`。
4. **边界**：`TD-P3-ASYNC-MANDATE-001` 保持独立，不随本契约联动或关闭；`restricted_test`/无可靠 token 控制等受限能力不得冒充达标。
