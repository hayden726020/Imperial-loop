# Phase 5 自治与自愈最小契约冻结（P5 首批 · FROZEN）

- **状态**：`FROZEN`（2026-12-10 经 `grok` 第 2 轮独立只读复审 PASS，`P0=0, P1=0, P2=0`，原审定稿 R3 SHA-256 `255264ed4a8d25666f4d35396b32db0f5843e2b1fc2c69853a7ef7bf9b500cdb`；总管仅执行状态切换为 `FROZEN` 并登记 `docs/governance/BASELINE_MANIFEST.json`，未改动任何技术契约条文）
- **范围**：CORE-016（Runtime 递归委派与动态实例）、CORE-014（账号池/额度治理在跨机并发下的协同）、CORE-019（自主与自愈：事件触发、独立 Watchdog、确定性恢复优先）、CORE-015（安全审计与可靠性），收口 E2E-D / E2E-F，并正式收口 `TD-P3-ASYNC-MANDATE-001`
- **生效前置**：本契约已完成独立冻结审查；`021` 迁移落盘与 P5-S1 编码须待 `grok` 核证 `TR-P5-MIGRATION-ASSERTIONS-001` 与本批治理登记通过后启动，编码落地前 Phase 5 全部能力维持 `[需开发]`。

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

- `Plan/Imperial_Harness_Master_PRD_V2.2(1).docx` §3.2（动态注册与扩缩、递归委派）、§4.1（正式任务与主动执行）、§7.1（Task Mandate 交集与不扩大）、§8.3（Watchdog 与停止）、§11（CORE-016–020 新增能力编号，编号本身为编制建议、机制来自已确认 ARG）、§12（资源/成本硬限与设备主人暂停共享）、§14（E2E-D 并发、E2E-F 自愈与控制）。
- `Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx` Phase 5（自治与自愈：动态扩缩、递归子 Agent、SP 式主动事件执行、Watchdog、跨机调度与接力；退出证据为真实跨物理机并发、递归与断线、预算/深度/并发不突破、旧写拒绝、故障/取消/重启不失控）。
- `docs/adr/ADR-08_FINAL.md` §1.1（无固定 `T` 等级，按 Profile + 当前模型 + 可用工具 + 执行环境 + 已验证能力证据 + 当前任务授权确定性准入）、§1.3（`Urgent` / `Normal` / `Background` 三档不强制抢占且防饥饿）、§2.7（取消三态）、§3.6（无人类主责系统主动任务的权限天花板、阻塞升级路由、超时挂起与三分类结算）、§5.2（内部核心控制面模块保持标准 Python 包结构，禁止 `Protocol` / `ABC`、动态插件微内核与无意义接口转发层；共享中央 SQLite 事务）。
- 既有表与契约：`migrations/014_phase1_d3d4_core_contracts.sql`（`agent_profiles` / `task_mandates` / `agent_instances` / `agent_sessions` / `execution_leases` 扩展）、`015_phase1_rbac_mandates.sql`、`016_phase1_budget_engine.sql`（`budget_pools` / `task_budget_envelopes` / `budget_reservations` / `budget_ledger_events`）、`017_phase1_lifecycle_and_adr08.sql`（节点生命周期扩展点、能力证据、调度公平性、无主策略与待认领队列、任务取消三态）、`018_phase2_runtime_router_gui.sql`（`router_inbox`）、`019_phase3_event_communication.sql`（`event_threads` / `event_subscriptions` / `event_deliveries` / `event_references` / `async_tool_calls`）、`020_phase4_memory_context.sql`（`session_checkpoints` / `session_context_states` / `session_handoff_packets`）。
- 既有实现：`control_plane/service.py` 的 `spawn_agent_instance`、`evaluate_capability_admission`、`upsert_project_autonomous_policy`、`create_autonomous_task`、`escalate_unowned_task`、`suspend_timed_out_unowned_task`、`change_task_ownership`、`acquire_lease` / `renew_lease` / `release_lease` / `revoke_lease`、`recover_dangling_reservations`；`control_plane/events.py` 的异步工具调用；`control_plane/memory.py` 的 Phase 4 Session 检查点/轮转/恢复；`control_plane/admission.py` 的调度与能力准入；`control_plane/kernel_guard.py` 的 `MandatoryKernelGuard`。
- 上游契约：`docs/contracts/phase3-event-communication-contracts.md` §2.4 / §4.4 / §5.3 / §5.4、`docs/contracts/phase4-memory-context-contracts.md` §4.2–§4.6 / §5.2–§5.7。

### 0.3 继承约束（不可放宽）

- 沿用 `Deterministic First`、`Harness First`、`Memory as Infrastructure`、`Capability Integrity`、`Minimum Governance Overhead`。
- 固定 `T1–T4` 不参与运行时准入；`D1–D4` / `M1–M3` / `R0–R3` 正交保留，不得合并。
- 身份认证、RBAC / Task Mandate、多维原子预算、Lease / Fencing、账本事务一致性、执行点鉴权、Merge Gate 与审计为强制边界；任何自治、扩缩、递归、Watchdog 或跨机接力不得绕过、禁用或拆散。
- 共享同一中央 SQLite 事务上下文；不引入独立消息数据库、独立图数据库、动态插件微内核或常驻审批 Agent。
- 新增内部核心模块 `control_plane/autonomy.py` 与 `control_plane/watchdog.py` **不得**新增 `Protocol` / `ABC` 子类（ADR-08 §5.2）；仅 ADR-08 明列的 5 类外部适配边界可依既有契约定义 `Protocol` / `ABC`。
- `001`–`020` 迁移零改写；Phase 5 仅新增单份纯追加 `migrations/021_phase5_autonomy_selfhealing.sql`，且仅由 P5-S1 引入。
- 取消语义严格区分 `cancel_requested` / `stopping` / `terminated`（`017` 任务列与 ADR-08 §2.7）；不得把取消受理冒充执行已终止。
- 无固定 `L1–L5` 自愈等级；只允许“确定性检测 → 确定性恢复 → 必要语义诊断候选 → 外部控制循环复查至恢复或明确 `blocked`”。

### 0.4 本轮「冻结」与「非冻结」边界

| 类别 | 本轮冻结 | 非本轮冻结（后续实测/技术设计） |
| --- | --- | --- |
| 迁移 | `021` 表/列/唯一与查询索引/不可变或单向触发器/`ON DELETE RESTRICT` 蓝图；迁移断言类别 | 真实 SQLite 文件大小、WAL 调参、跨机网络实现 |
| 扩缩 | 递归深度硬限、任务/项目/节点三层并发槽位、父子 Mandate 不扩大、预算不重复计费、能力证据准入 | 真实节点容量曲线、异构执行器性能参数 |
| 优先级 | `Urgent` 不抢占、`Background` 防饥饿的确定性提升规则 | 真实负载下的动态批大小与等待时长实测 |
| 主动执行 | 事件来源、无主策略天花板、阻塞路由、超时挂起与三分类结算 | 真实群聊/通知渠道参数 |
| Watchdog | 确定性检测种类、重试硬限、副作用核验判决、恢复与 `blocked` 语义 | 语义诊断模型选型、诊断提示词与成本 |
| 跨机 | 节点 `online/draining/offline`、共享暂停与硬上限、旧租约/旧 fencing/旧版本 409、检查点/交接包接力 | 真实多物理机、休眠/掉电、网络分区 |
| 接口 | 服务入口、HTTP 路由、`ACTION_ROLES`、Schema、错误码/状态码、校验顺序 | 性能参数、缓存、队列批大小 |

### 0.5 诚实边界（冻结）

- 本地确定性可测（P5-S1..S4 完成后）：递归深度与并发槽位硬限、父子 Mandate 不扩大、父子预算不重复、能力证据准入、优先级防饥饿、无主策略封顶与三分类结算、旧租约/旧 fencing/旧版本拒绝、Watchdog 确定性检测与重试硬限、副作用核验判决、单机多逻辑节点接力的账本/状态/授权断言。
- `[暂不可行]`：真实多物理机跨机并发、真实休眠/掉电、真实网络分区、真实外部副作用不可撤销性核验。不得以单机多逻辑节点模拟冒充真实 E2E-D 通过。
- `[待验证]`：真实模型语义诊断的可观测性、成本与准确性；未验证前语义诊断只产出候选，不直接写状态。
- `ADR-09_FINAL` 外部正式分支保护保持 `DEFERRED_TO_PHASE_6`；`TD-P0-GIT-001` 容器层干净 `git init` 保持 `[暂不可行]`；二者不因 Phase 5 进展改写。
- 本契约已完成冻结，但在 P5-S1..S4 编码与独立复审通过前，Phase 5 全部能力仍维持 `[需开发]`，不得以本契约冻结宣称能力已实现。

---

## 1. 单份纯追加迁移 `021_phase5_autonomy_selfhealing.sql` 蓝图

### 1.1 复用优先与新增表职责（冻结）

Phase 5 **不造第二套体系**：节点、实例、Session、Mandate、预算、事件、订阅、异步工具、检查点与交接包全部复用既有对象。`021` 只新增 4 张旁表，分别承载当前无既有落点的自治运行状态：

| 新增表 | 唯一职责 | 复用/不复制 |
| --- | --- | --- |
| `node_lifecycle_states` | 节点共享生命周期与设备所有者暂停共享/硬上限 | 不复制 `workers` / `worker_instances` 身份与 `workers.owner_actor_id`；节点在线事实仍以 `workers.status` + `worker_instances.last_heartbeat_at` 为准 |
| `delegation_records` | 递归委派决策账本（父子实例、父子 Mandate、深度、预算请求/授予、决策摘要） | 不复制 `agent_instances.parent_instance_id` 身份；不复制 `task_mandates` 字段 |
| `watchdog_findings` | 确定性检测、恢复尝试计数、`blocked` 与可选语义诊断引用 | 不复制任务/实例/Session/事件身份；不建第二套状态机 |
| `side_effect_checks` | 有副作用重试前的真实状态核验证据 | 不复制 `async_tool_calls` 结果；不替代 `budget_reservations` 结算 |

硬规则：

1. `event_id` 恒等 `router_inbox.event_id`；不新建事件主表，不复制 `seq_id` / `sender_actor_id` / `permission_source` / `event_type` / `payload_ref` / `payload_sha256`。
2. `task_id` / `revision_id` / `agent_instance_id` / `session_id` / `mandate_id` / `async_tool_call_id` 全部引用既有主键，不另造平行 ID。
3. `delegation_records` 只记录一次委派决策，不充当父子实例的运行时状态源；运行时状态仍读 `agent_instances`。
4. `watchdog_findings` 不持有执行权限，不直接改任务/预算/租约；所有恢复动作仍调用既有确定性服务入口。
5. `021` 不改写 `001`–`020` 任何表、列、索引或触发器；不新增 `ALTER` / `DROP` 既有对象。

### 1.2 `021` 候选纯追加表清单

全部外键沿用 `ON DELETE RESTRICT`；`PRAGMA foreign_keys=1` 由迁移框架统一。

**1.2.1 `node_lifecycle_states`（节点共享生命周期与设备硬上限）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `node_id` | TEXT PRIMARY KEY REFERENCES workers(id) ON DELETE RESTRICT | 复用既有节点身份；设备所有者读 `workers.owner_actor_id`，不在本表复制 |
| `lifecycle_state` | TEXT NOT NULL DEFAULT 'online' CHECK(IN ('online','draining','offline')) | 节点共享生命周期 |
| `share_paused` | INTEGER NOT NULL DEFAULT 0 CHECK(IN (0,1)) | 设备所有者暂停共享 |
| `share_paused_by` | TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT | 暂停人 |
| `share_paused_at` | TEXT | 暂停时间 |
| `share_pause_reason` | TEXT | 暂停原因（长度服务层 1–500） |
| `max_concurrent_slots_override` | INTEGER CHECK(NULL OR >= 1) | 设备所有者下调的槽位上限；不得高于设备硬限 |
| `hard_slot_limit` | INTEGER CHECK(NULL OR >= 1) | 设备硬上限；服务层任何扩缩不得突破 |
| `last_state_reason` | TEXT | 最近状态迁移原因（`new_boot` / `owner_pause` / `drain` / `heartbeat_timeout` / `manual`） |
| `updated_at` | TEXT NOT NULL | 更新时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

表级 `CHECK(max_concurrent_slots_override IS NULL OR hard_slot_limit IS NULL OR max_concurrent_slots_override <= hard_slot_limit)`。

唯一：`node_id` 主键。索引：`idx_node_lifecycle_state(lifecycle_state, share_paused)`。设备所有者治理直接复用唯一真相源 `workers.owner_actor_id` 与既有 `_check_worker_owner`，本表不复制 `project_id` / `owner_actor_id`。

**1.2.2 `delegation_records`（递归委派账本）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `delegation_id` | TEXT PRIMARY KEY | 委派决策身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT | 项目作用域 |
| `task_id` | TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT | 所属任务 |
| `revision_id` | TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT | 所属修订 |
| `parent_instance_id` | TEXT NOT NULL REFERENCES agent_instances(id) ON DELETE RESTRICT | 父实例 |
| `child_instance_id` | TEXT NOT NULL UNIQUE REFERENCES agent_instances(id) ON DELETE RESTRICT | 子实例（一实例至多一次委派来源） |
| `parent_mandate_id` | TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT | 父 Mandate |
| `child_mandate_id` | TEXT NOT NULL UNIQUE REFERENCES task_mandates(id) ON DELETE RESTRICT | 子 Mandate（服务端签发） |
| `depth` | INTEGER NOT NULL CHECK(depth BETWEEN 1 AND 8) | 递归深度（根实例为 0，首次委派为 1） |
| `status` | TEXT NOT NULL DEFAULT 'granted' CHECK(IN ('granted','closed')) | 委派状态；校验失败不落库，本表只记录已授予委派 |
| `decision_code` | TEXT | 终态原因码：`completed` / `cancelled` / `mandate_revoked` / `drained`；`closed` 时非空 |
| `decision_sha256` | TEXT NOT NULL CHECK(64 位小写十六进制) | 授权与预算决策摘要 |
| `requested_budget_json` | TEXT NOT NULL DEFAULT '{}' | 请求预算 |
| `granted_budget_json` | TEXT NOT NULL DEFAULT '{}' | 实授预算（⊆ 父预算） |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT | 发起者 |
| `created_at` | TEXT NOT NULL | 创建时间 |
| `closed_at` | TEXT | 关闭时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, idempotency_key)`、`UNIQUE(child_instance_id)`、`UNIQUE(child_mandate_id)`。索引：`idx_delegation_parent(parent_instance_id, created_at)`、`idx_delegation_task(task_id, depth)`、`idx_delegation_status(status, created_at)`。

任何委派校验失败（含 §2.2 全部拒绝分支）均零落库；`delegation_records` 只在授予成功后写 `status='granted'`，不存在 `rejected` 行。

**1.2.3 `watchdog_findings`（确定性检测与恢复尝试）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `finding_id` | TEXT PRIMARY KEY | 检测身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT | 项目作用域 |
| `task_id` | TEXT REFERENCES tasks(id) ON DELETE RESTRICT | 关联任务，可空 |
| `agent_instance_id` | TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT | 关联实例，可空 |
| `session_id` | TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT | 关联 Session，可空 |
| `async_tool_call_id` | TEXT REFERENCES async_tool_calls(call_id) ON DELETE RESTRICT | 关联异步调用，可空 |
| `target_key` | TEXT NOT NULL CHECK(length(trim(target_key)) >= 1) | 归一化目标键：`instance:<id>` / `task:<id>` / `call:<id>` / `session:<id>`；不可变，用于活跃故障去重 |
| `finding_kind` | TEXT NOT NULL CHECK(IN ('heartbeat_lost','resource_exceeded','lease_timeout','repeated_call','no_progress','external_side_effect_unknown','mandate_invalid')) | 确定性检测种类 |
| `status` | TEXT NOT NULL DEFAULT 'open' CHECK(IN ('open','recovering','recovered','blocked')) | 恢复状态 |
| `attempt_count` | INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0) | 已尝试恢复次数 |
| `max_retries` | INTEGER NOT NULL DEFAULT 3 CHECK(max_retries BETWEEN 1 AND 10) | 重试硬限 |
| `last_error_code` | TEXT | 最近错误码 |
| `blocked_reason` | TEXT | `blocked` 原因 |
| `evidence_ref` | TEXT | 检测证据引用 |
| `evidence_sha256` | TEXT CHECK(NULL OR 64 位小写十六进制) | 证据摘要 |
| `semantic_diagnosis_ref` | TEXT | 可选语义诊断候选引用；不直接承载状态 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `detected_at` | TEXT NOT NULL | 首次检测时间 |
| `updated_at` | TEXT NOT NULL | 更新时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

表级 `CHECK(task_id IS NOT NULL OR agent_instance_id IS NOT NULL OR session_id IS NOT NULL OR async_tool_call_id IS NOT NULL)`（至少绑定一个目标对象）。

唯一：`UNIQUE(project_id, idempotency_key)`。部分唯一：`uq_active_watchdog_finding ON watchdog_findings(project_id, target_key, finding_kind) WHERE status IN ('open','recovering')`，以非空 `target_key` 收敛同一项目下同一目标同类活跃故障（规避 SQLite `NULL` 不参与唯一比较）。索引：`idx_watchdog_findings_status(project_id, status, detected_at)`、`idx_watchdog_findings_task(task_id, detected_at)`、`idx_watchdog_findings_async(async_tool_call_id)`。

**1.2.4 `side_effect_checks`（有副作用重试前的真实状态核验）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `check_id` | TEXT PRIMARY KEY | 核验身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT | 项目作用域 |
| `task_id` | TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT | 所属任务 |
| `async_tool_call_id` | TEXT REFERENCES async_tool_calls(call_id) ON DELETE RESTRICT | 关联异步调用，可空 |
| `agent_instance_id` | TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT | 关联实例，可空 |
| `check_kind` | TEXT NOT NULL CHECK(IN ('process_terminated','remote_state','ledger_consistency')) | 核验种类 |
| `expected_state` | TEXT NOT NULL | 重试前期望状态（结构化摘要） |
| `observed_state` | TEXT NOT NULL | 真实观测状态 |
| `verdict` | TEXT NOT NULL CHECK(IN ('safe_to_retry','already_applied','unsafe','unknown')) | 确定性判决 |
| `evidence_ref` | TEXT NOT NULL | 证据引用 |
| `evidence_sha256` | TEXT NOT NULL CHECK(64 位小写十六进制) | 证据摘要 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `checked_by` | TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT | 核验者 |
| `checked_at` | TEXT NOT NULL | 核验时间 |

唯一：`UNIQUE(project_id, idempotency_key)`。索引：`idx_side_effect_call(async_tool_call_id, checked_at)`、`idx_side_effect_task(task_id, checked_at)`、`idx_side_effect_verdict(verdict, checked_at)`。

### 1.3 具名索引与不可变/单向触发器（纳入 `TR-P5-MIGRATION-ASSERTIONS-001`）

唯一/查询索引与 §1.2 一一具名：`idx_node_lifecycle_state`、`uq_delegation_project_idem`、`uq_delegation_child_instance`、`uq_delegation_child_mandate`、`idx_delegation_parent`、`idx_delegation_task`、`idx_delegation_status`、`uq_watchdog_project_idem`、`uq_active_watchdog_finding`（`project_id, target_key, finding_kind`）、`idx_watchdog_findings_status`、`idx_watchdog_findings_task`、`idx_watchdog_findings_async`、`uq_side_effect_project_idem`、`idx_side_effect_call`、`idx_side_effect_task`、`idx_side_effect_verdict`。

不可变/单向触发器（冻结）：

- `node_lifecycle_states`：`node_id` 不可变；`lifecycle_state` 只允许 `online → draining|offline`、`draining → online|offline`、`offline → online`（`resume_node` 只触发 `draining → online`；`offline → online` 仅新 boot 注册/心跳路径且必须 `NEW.last_state_reason='new_boot'`）；其它跳跃 `RAISE(ABORT)`。`share_paused` 允许 `0 ↔ 1` 受控切换，但 `share_paused=1` 时 `NEW.share_paused_by` / `NEW.share_paused_at` 必须非空。
- `delegation_records`：`delegation_id` / `project_id` / `task_id` / `revision_id` / `parent_instance_id` / `child_instance_id` / `parent_mandate_id` / `child_mandate_id` / `depth` / `decision_sha256` / `requested_budget_json` / `granted_budget_json` / `created_at` 不可变；仅 `status` / `decision_code` / `closed_at` / `version` 可变；`status` 只允许 `granted → closed` 单向终态推进，`closed` 时 `decision_code` 与 `closed_at` 必须非空；不存在 `rejected` 状态迁移；`DELETE` 一律拒绝。
- `watchdog_findings`：`finding_id` / `project_id` / `task_id` / `agent_instance_id` / `session_id` / `async_tool_call_id` / `target_key` / `finding_kind` / `detected_at` / `idempotency_key` 不可变；仅 `status` / `attempt_count` / `last_error_code` / `blocked_reason` / `evidence_ref` / `evidence_sha256` / `semantic_diagnosis_ref` / `updated_at` / `version` 可变；`status` 只允许 `open → recovering | blocked`、`recovering → recovered | blocked` 单向，`recovered` / `blocked` 为终态不可回退；`DELETE` 一律拒绝。
- `side_effect_checks`：全列不可变；`BEFORE UPDATE` / `BEFORE DELETE` 一律拒绝（append-only）。

迁移断言（签署后写入）：迁移数量 `20 → 21`；`001`–`020` 校验和零变化；上述 4 表 / 全部唯一与查询索引 / 全部触发器存在；`PRAGMA foreign_keys=1`；`PRAGMA integrity_check` 为 `ok`；`PRAGMA journal_mode=WAL`；`021` 为纯追加且零 `ALTER` / `DROP` 既有对象；全部新外键 `ON DELETE RESTRICT`。

### 1.4 迁移纪律

- `021` 只能由 **P5-S1** 引入；P5-S2..S4 零新增 `.sql`。
- `021` 落盘前须另签 `TR-P5-MIGRATION-ASSERTIONS-001`；P5-S1 过审后该断言自动失效，后续切片零迁移。
- `TR-P5-MIGRATION-ASSERTIONS-001` 的精确白名单（允许变更的旧测试文件路径与字面量）由**总管**于本契约冻结后统一签发；本文档只登记断言类别与门禁，不越权签发白名单。
- `migrations/` 在本阶段固定 20 份零 diff，`021` 仅在 P5-S1 授权实施时新增为第 21 份。

---

## 2. 动态扩缩与受控递归委派（CORE-016 / CORE-014）

### 2.1 复用既有扩缩基础（冻结）

- 实例登记、启动、回收复用 `agent_instances` 与 `control_plane/service.py::spawn_agent_instance`；不另建 Instance Registry 表。
- Profile 并发上限复用 `agent_profiles.max_concurrent_instances`。
- 节点资源槽位复用 `worker_instances.resource_limits_json` / `workers.resource_limits_json` 与既有 `_occupied_node_slots` / `_effective_limits`。
- 预算复用 `016` 的 `budget_pools` / `task_budget_envelopes` / `budget_reservations` / `budget_ledger_events`；Phase 5 只增加跨节点/递归的并发复验，不新建预算引擎。
- 能力准入复用 `capability_evidence_records` / `runtime_capability_admissions` 与 `evaluate_capability_admission`；不恢复固定 `T` 等级。
- 优先级复用 `017` 的 `tasks.priority_band`、`worker_pool_queue.priority_band` / `starvation_promoted`、`scheduler_fairness_states`。
- **事务边界（冻结）**：所有在单个核心写事务内复用的既有逻辑，必须抽出接受外部 `session` 且内部不调用 `begin()` 的事务内 helper（如 `_spawn_agent_instance_in_tx` / `_evaluate_capability_admission_in_tx` / `_revoke_lease_in_tx` / `_create_autonomous_task_in_tx` / `_escalate_unowned_task_in_tx`）；已开启写事务中严禁调用自带 `session.begin()` 的外层公开入口（`db.py` 的 `_CoreGuardSession` 会确定性抛 `nested_split_transaction_detected`）。外层原有公开入口继续保留独立事务与既有行为，事务内 helper 复用同一实现。

### 2.2 父 Agent `delegate_spawn` 校验（冻结，按固定顺序）

父 Agent 发起子实例由服务端一次完成，**无逐次 Router 审批**（PRD §3.2）。校验顺序固定为：身份预检（403）→ 形式参数与空幂等键（422）→ 父/子对象存在性与跨项目（404）→ 写授权（403）→ 幂等回放（409）→ 业务/状态/CAS（403/422/409）→ 单事务写。

事务边界：`delegate_spawn` 在自身单事务内复用 `_spawn_agent_instance_in_tx` / `_evaluate_capability_admission_in_tx` / `_revoke_lease_in_tx` 等事务内 helper；严禁调用自带 `begin()` 的 `spawn_agent_instance` / `evaluate_capability_admission` / `revoke_lease` 外层公开入口。

必需校验：

1. **父实例有效**：`agent_instances.lifecycle_status ∈ ('running','idle')`，且 `current_session_id` 指向 `active` Session；否则 `delegation_parent_inactive`(409)。
2. **父 Mandate 有效**：父实例 `bound_mandate_id` 存在、`status='active'`、未过期；否则 `mandate_invalid`(403)。
3. **撤销链复核**：从 `root_mandate_id` 沿 `parent_mandate_id` 到父 Mandate 逐级 `status='active'` 且未过期；任一级 `revoked` / `expired` / `superseded` → `mandate_revoked`(403)，零落库。
4. **子 Mandate 不扩大**（服务端签发，不接受调用方传入完整 Mandate）：
   - `allowed_actions_json` ⊆ 父；
   - `allowed_tools_json` ⊆ 父；
   - `allowed_executors_json` ⊆ 父；
   - `allowed_path_prefixes_json` ⊆ 父；
   - `max_merge_risk` ≤ 父；
   - `max_release_risk` ≤ 父；
   - `budget_envelope_json` ⊆ 父（`max_concurrent_slots` / `max_calls` / `max_total_tokens` / `max_cost_micros` 均不得放大）。
   任一超界 → `delegation_scope_exceeded`(403)，零落库。
5. **任务/修订一致**：子实例 `bound_task_id` / `bound_mandate_id.task_id` / `revision_id` 与父一致；若需跨任务委派，子任务必须与父同 `project_id` 且 `root_mandate_id` 相同，否则 `delegation_scope_exceeded`(403)。不新增“推测任务”类型。
6. **递归深度硬限**：`depth = 父 depth + 1`（根实例 depth=0）；`depth > max_depth`（默认 3，可配置 1–8）→ `delegation_depth_exceeded`(422)，零落库。
7. **任务/项目/节点并发槽位硬限**（同一事务内计数，含本请求）：
   - 任务层：同 `task_id` 活跃子实例数 `<=` 父 Profile 的有效并发上限（`agent_profiles.max_concurrent_instances`；如任务策略另行收紧则取更小值）；
   - 项目层：同 `project_id` 活跃自治实例数 `<=` `ProjectAutonomousPolicy.max_concurrent_slots`（无主任务）或 `budget_pools.max_concurrent_slots`（有主任务）；
   - 节点层：同 `node_id` 占用槽位 `<=` `min(设备硬限, max_concurrent_slots_override)`。
   任一层超限 → `delegation_concurrency_exceeded`(409)，`details` 返回超限层级与当前/上限；零落库，不超发。
8. **节点共享状态**：`node_lifecycle_states.lifecycle_state='online'`、`share_paused=0`、`hard_slot_limit` 未被突破；否则 `node_share_paused`(409) / `node_draining`(409) / `node_offline`(409)。
9. **能力证据准入**：以 `evaluate_capability_admission` 对子 Profile + 执行器 + 模型 + 环境 + 父 Mandate 做确定性准入；`verdict='denied'` → 返回既有 `denial_code`（空时回落 `capability_admission_denied`(403)），零落库。临时实例继承已认证 Profile 的允许能力，但实际模型/环境仍须满足准入；不每次重复完整认证（PRD §3.3）。
10. **预算协同不重复计费**：子实例的真实调用按子 Mandate 的 `task_budget_envelopes` 原子预留/结算一次；父 envelope 只承担聚合上限，**不得**为 spawn 本身重复预留或计费；父子 `reserved_*` / `settled_*` / `conservative_held_*` 不重复计入。预留在 `016` 同一事务内完成，失败整笔回滚。
11. **零落库语义**：上述任一校验失败（含 403/404/409/422）均在写事务前拒绝，`delegation_records` / 子实例 / 子 Mandate / 预算预留一律不落库；`delegation_records` 仅在全部通过并授予后写入 `status='granted'`。

### 2.3 动态扩缩与优先级防饥饿（冻结）

- **确定性自动扩容**：仅当积压与资源规则同时满足（`worker_pool_queue` 存在 `queued` 项、节点槽位未满、预算可用、能力证据有效）时，可自动请求新实例；不因单条语义判断扩容。
- **优先级三档**：`Urgent` 优先获得下一可用且符合准入的槽位；`Normal` 默认；`Background` 资源允许时执行。`Urgent` **不中断**正在运行的任务，不建设强制抢占/检查点迁移。
- **防饥饿**：`scheduler_fairness_states.consecutive_non_background_dispatches` 达到 `max_non_background_streak`（默认 4）或 `Background` 等待超过 `background_max_wait_seconds`（默认 300）时，下一可用槽位必须优先调度 `Background`；可记 `worker_pool_queue.starvation_promoted=1`，但**不得**改写 `priority_band` 原始值，不得突破权限、预算、资源或能力证据。`starvation_promoted` 释放后清零。
- 所有优先级提升只影响排队顺序，不改变 Mandate / 预算 / 可见性 / 审批档位。

### 2.4 动态实例安全排空收缩（冻结）

- `drain_node`：`lifecycle_state='draining'`，停止接纳新 spawn，允许存量实例自然完成；超过 `drain_timeout_seconds` 后按取消三态安全停止：先 `cancel_requested` → `stopping` → `terminated`，撤销活跃租约并核验停止回执；不得直接杀进程冒充已终止。
- `drain_agent_instance`：实例进入 `paused` / `stopped`，当前工具调用按 Phase 3 取消优先处理；撤销绑定租约；保留 Session 检查点与交接包供恢复/接力。
- 排空/回收释放计算槽位与未消耗预算；已消耗按 `actual` 正常结算；`unknown` 继续 `conservative_held_*` 保守占用直至可靠对账（复用 `suspend_timed_out_unowned_task` 的三分类结算规则）。
- 旧租约/旧 fencing/旧版本写回一律 409（复用 `stale_fencing_token` / `worker_offline` / `lease_expired`），零脏写。

---

## 3. SP 式主动事件执行与无人类主责兜底（CORE-019 / ADR-08 §3.6）

### 3.1 基于 `019` 事件/订阅主动立案（冻结）

- `create_autonomous_task_from_event` 只接受已落盘 `router_inbox.event_id`；事件必须存在、与目标 `project_id` 一致，且存在有效 `event_subscriptions`（`status='active'`、`mandate_id` 有效或按既有规则无 Mandate 但订阅者有权）或事件来源在 `ProjectAutonomousPolicy.allowed_event_sources_json` 白名单内。
- 任务来源使用独立类型化字段：`tasks.origin_type='agent_event'`、`origin_ref=<event_id>`；`initiator_id=NULL`、`current_owner_id=NULL`；**不伪造人类外键**，不得把 `sender_actor_id` 当人类发起人写入 `initiator_id`。
- 不新增“推测任务”类型、专项预算或优先级制度；不新增常驻审批 Agent。事件触发只负责唤醒与路由，实际执行仍受 `014`/`015`/`016` 的 Mandate、原子预算、Lease/Fencing 与六因子准入约束。
- 重复事件按 `(project_id, idempotency_key)` 与 `origin_ref` 幂等回放；不因重投产生第二条任务或第二次预算预留。
- 事务边界：`create_autonomous_task_from_event` 在自身单事务内复用 `_create_autonomous_task_in_tx`（以及按需 `_escalate_unowned_task_in_tx`）；不得调用自带 `begin()` 的 `create_autonomous_task` / `escalate_unowned_task` 外层公开入口。

### 3.2 `ProjectAutonomousPolicy` 权限天花板（冻结）

- 无人类主责任务的 Task Mandate 必须满足 `MandateScope ⊆ ProjectAutonomousPolicy`：
  - `allowed_actions` / `allowed_tools` / `allowed_executors` / `allowed_path_prefixes` 均为策略子集；
  - `difficulty <= max_difficulty`（默认 `D2`，DB `CHECK` 锁定 `D1/D2`）；
  - `merge_risk <= max_merge_risk`（默认 `M1`，DB `CHECK` 锁定 `M0/M1`）；
  - `release_risk <= max_release_risk`（默认 `R0`，DB `CHECK` 锁定 `R0/R1`）；
  - `max_concurrent_slots` / `max_calls` / `max_total_tokens` / `max_cost_micros` 不得超策略。
- 策略缺失或 `status!='active'` → `autonomous_policy_missing_or_disabled`(403)；超策略 → `autonomous_policy_ceiling_exceeded`(403)；事件来源不在白名单 → `unauthorized_autonomous_event_source`(403)。均零落库。
- `approved_by_human_id` 必须为项目有权人类预签批；无人类主责不等于无人类授权，策略本身必须由人类批准。
- `SUPREME` 非越权豁免：仍受可见性、跨项目边界与策略天花板约束。

### 3.3 阻塞升级路由与超时挂起（冻结）

- 无主任务遇到执行受阻、预算告警、触碰自主策略上限或需要人工目标裁决时，调用既有 `escalate_unowned_task`：独立调用时由该入口在自身单事务内同写 `cabinet_reports` 与 `unowned_claim_queue`；若由外层组合写事务触发，则调用 `_escalate_unowned_task_in_tx`（接受外部 `session`、内部不 `begin()`），不得在已开启写事务内再次开启事务。同一事务内：
  1. 写 `cabinet_reports`（`target_channel='group_chat'`、`report_type='blocked'`）作为团队群聊告警记录；
  2. 写 `unowned_claim_queue`（`status='awaiting_claim'`、`timeout_at=escalated_at+escalation_timeout_seconds`）。
- `sweep_unowned_escalations` 为确定性周期入口（可由 Watchdog/巡检触发）：先以只读扫描取得 `now >= timeout_at` 且 `current_owner_id IS NULL` 的超期候选，再逐条在**独立事务**中调用既有 `suspend_timed_out_unowned_task`（不套外层大事务，避免长时间持锁与部分提交）：
  - 任务 `lifecycle_status='paused'`、`pause_reason='unowned_escalation_timeout'`；
  - 撤销全部活跃 `execution_leases`（`reason='unowned_escalation_timeout'`），取消 `worker_pool_queue` 排队项，终止关联外部执行进程并核验停止回执；
  - 实例置 `paused` / `stopped`；
  - 第 1 类可回收资源：`status='reserved' AND dispatch_committed=0` 全额释放槽位与未消耗预留；
  - 第 2 类已消耗：`usage_kind='actual'` 按真实回执结算并归还预留差额；
  - 第 3 类未知消耗：`dispatch_committed=1` 且 `usage_kind IN ('pending','unknown')` 在确认外部进程终止后释放槽位，但 `calls/tokens/cost_micros` 全额保留在 `conservative_held_*`，直至 `reconcile_conservative_hold` 可靠对账；严禁当作 0 释放；
  - 队列项置 `timed_out_suspended`，等待任意有权成员通过既有 `change_task_ownership(mode='takeover')` 自然认领（认领时同事务置 `claimed`）。
- 已消耗正常结算、可回收释放、未知保守占用三分类必须同事务落账；不得以“超时”为由丢弃账本事实。

### 3.4 `TD-P3-ASYNC-MANDATE-001` 收口契约（冻结）

Phase 5 正式收口 Phase 3 遗留受控技术债，不再保持独立。核心原则：**撤销/过期后必须阻断“让过期结果或继续执行入账”的路径，同时必须放行“安全止损收敛”的路径**，避免因 Mandate 失效把残留调用永久锁死。

1. **必须复核并阻断**（返 `async_mandate_invalid`(403)，零脏写，旧结果不入账）：
   - `complete_async_tool_call`（阻止过期结果入账）；
   - `recover_session`（阻止以失效 Mandate 恢复 Session）；
   - `recover_watchdog_finding(action ∈ ('retry','relay'))`（阻止在失效 Mandate 下重试/接力）。
2. **必须放行**（安全止损，不因 Mandate 失效而拒绝）：
   - `cancel_async_tool_call`（取消残留调用，释放悬挂状态）；
   - `recover_watchdog_finding(action ∈ ('stop','block'))`（停止/落 `blocked` 收敛）。
   放行路径仍须通过身份预检、RBAC/可见性、幂等与对象存在性校验；只豁免“绑定 Mandate 有效性”这一项，不得借机写入结果或重启执行。
3. **复核对象**（三源取交集，均在 CAS 前）：
   - `async_tool_calls.task_id` → 任务当前 active root `TaskMandate`；
   - `async_tool_calls.session_id` → `agent_sessions.mandate_id`；
   - `async_tool_calls.agent_instance_id` → `agent_instances.bound_mandate_id`。
4. **判定**：任一绑定 Mandate 不存在、`status!='active'`、已过期（`expires_at <= now`）或已撤销 → 阻断路径返 `async_mandate_invalid`(403)，零脏写；复核通过写 `async.mandate.recheck`（只读审计，不改变调用状态）。
5. **锁外审计**：`async.mandate.rejected` 必须在写事务退出后以独立审计连接写入（文件型 SQLite 禁止写锁内开第二连接写 `audit_events`，防死锁）；阻断路径先回滚/退出写锁再审计，`cancel` / `stop` / `block` 放行路径不写该拒绝审计。
6. **无绑定调用保持放行**：`task_id` / `session_id` / `agent_instance_id` 全为空的既有短调用不受影响，不因本收口扩大拒绝面。
7. **关闭条件**：P5-S3 实现并通过 `P5-ASYNC-MANDATE-01/02`，且 `PROJECT_STATE` 登记该技术债 `closed` 后方可宣布关闭；本契约冻结本身不关闭该技术债、不宣称已修复。

---

## 4. 独立 Watchdog、确定性恢复与副作用核验（CORE-015 / CORE-019 / E2E-F）

### 4.1 模块边界（冻结）

- 新增 `control_plane/watchdog.py`（内部核心模块，标准 Python 包结构，**不得**新增 `Protocol` / `ABC`，不建动态插件微内核）。
- Watchdog 不持有执行权限；检测与恢复动作全部调用既有确定性服务入口（租约、预算、Session、事件、任务）。
- 不设常驻独立服务或独立数据库；`run_watchdog_cycle` 由外部控制循环（调度器/巡检/明确 CLI）周期调用，共享同一中央 SQLite 事务。
- `kernel_guard.py` 中 `DEFERRED_STAGE_COMPONENTS` 的 `watchdog` 仅在 P5-S4 通过全部检查后移入强制组件；未挂载前相关高阶运行路径返回 `mandatory_service_unavailable`(503)，**禁止**用 `NoOp` 冒充已运行。
- P5-S4 **仅**将 `watchdog` 从 `DEFERRED_STAGE_COMPONENTS` 迁出并接入真实表自检；`event_engine` / `memory_engine` 保持原延迟状态不动，以维持 `tests/test_phase1_adr08_kernel_tx.py` 对既有 503 语义的兼容。

### 4.2 确定性检测（冻结，优先）

| `finding_kind` | 确定性判据 | 默认阈值/范围 |
| --- | --- | --- |
| `heartbeat_lost` | `worker_instances.last_heartbeat_at` 超过阈值，或 `workers.status='offline'`，且实例仍 `running` | `heartbeat_timeout_seconds=15`（可配 5–300） |
| `resource_exceeded` | `last_metrics_json` 超 `resource_limits_json` 硬限，或槽位占用超硬限 | 以设备硬限为准，不调大 |
| `lease_timeout` | `execution_leases.status='active'` 且 `now > expires_at` | 宽限 `lease_grace_seconds=0`（可配 0–60） |
| `repeated_call` | 同一 `async_tool_calls.idempotency_key` 或同一 `call_id` 重复完成/取消请求超阈值 | 同键重复 ≥2 次，或同 `call_id` 终态后重复写回 |
| `no_progress` | 任务/执行尝试在 `no_progress_timeout_seconds` 内无状态变更、无证据增量 | 默认 300（可配 60–3600） |
| `external_side_effect_unknown` | `async_tool_calls` 已发出外部调用但无 `result_ref`/`result_sha256`，或预算 `usage_kind='unknown'` 且无可靠上界 | 无默认放行，必须核验 |
| `mandate_invalid` | 绑定 Mandate 撤销/过期/非 active | 与 §3.4 同一判定 |

- 检测结果写 `watchdog_findings`；同一 `project_id` + `target_key` + `finding_kind` 的 `open`/`recovering` 记录由部分唯一索引收敛，不重复立案（`target_key` 归一化为 `instance:<id>` / `task:<id>` / `call:<id>` / `session:<id>`，避免可空列 `NULL` 绕过唯一性）。
- 检测只读事实源，不修改任务/预算/租约；检测本身不视为恢复。

### 4.3 恢复与重试硬限（冻结）

- 外部控制循环 `run_watchdog_cycle`：检测 → 按 `finding_kind` 选择确定性恢复动作 → 复查 → `recovered` 或 `blocked`；不设 `L1–L5`。
- 确定性恢复动作：
  - `heartbeat_lost` / `lease_timeout`：撤销/回收旧租约（`_revoke_lease_in_tx`），由服务端记录 `old_lease_end_proof` 并写审计，将实例置 `paused`/`failed`，按需从 `worker_pool_queue` 重新排队；旧 fencing/旧版本写回 409。撤销本身不写 `lease_handoffs`（延续 `007` 与 `_record_handoff` 语义，见 §5.2）。
  - `resource_exceeded`：停止新 spawn、安全排空，不超发。
  - `repeated_call`：以幂等账本收敛，不产生第二次副作用；终态重复写回按既有 409 拒绝。
  - `no_progress`：先触发 Phase 4 检查点；仍无进展则安全停止并 `blocked`，不无限重试。
  - `external_side_effect_unknown`：必须走 §4.4 副作用核验；`unknown` / `unsafe` → `blocked`。
  - `mandate_invalid`：只允许 `stop` / `block` 收敛，**严禁**自行恢复、`retry` / `relay` 或重新签发 Mandate；`retry` / `relay` 返 `async_mandate_invalid`(403)。
- 重试硬限：`attempt_count < max_retries`（默认 3，范围 1–10）才允许再次尝试；达到上限 → `status='blocked'` + 非空 `blocked_reason` + 审计 `watchdog.retry_exhausted`；不得无限重试。
- `status` 推进以 `version` CAS；`rowcount != 1` → `watchdog_finding_stale`(409)，零脏写。
- 撤销 Mandate、任务取消（`cancel_requested`/`stopping`/`terminated`）或恢复证据不足时，**严禁自行恢复**；只落 `blocked` 并按需升级。
- `open → blocked` 与 `recovering → blocked` 为合法单向迁移（如 `mandate_invalid` / `external_side_effect_unknown` / 取消后止损）；`recovered` / `blocked` 为终态不可回退。

### 4.4 有副作用重试前真实状态核验（冻结）

- 任何有外部副作用的重试前，必须先写 `side_effect_checks` 并取得确定性 `verdict`：
  - `process_terminated`：进程树终止回执与残留子进程核验；
  - `remote_state`：外部系统真实状态查询结果；
  - `ledger_consistency`：账本/回执哈希与预算预留一致性。
- 判决处理：
  - `safe_to_retry`：允许一次重试；重试仍失败则进入 `blocked`，不得无限重试。
  - `already_applied`：视为已生效，幂等收敛为完成/结算，**不重复产生副作用**。
  - `unsafe`：`blocked` + 升级，不重试。
  - `unknown`：`side_effect_verification_unknown`(409)，不重试、不释放未知消耗。
- 核验证据写入 `side_effect_checks`，append-only；不得以“模型判断”替代真实状态证据。

### 4.5 可选语义诊断（冻结边界）

- 仅当确定性检测/恢复无法判定（如语义歧义、非结构化失败原因）时，才可调用既有 `LLM / Model Client` slow path；慢路径只产出候选 `semantic_diagnosis_ref`，**不直接写状态、不直接重试、不直接释放预算**。
- 候选必须回到与确定性路径相同的鉴权、幂等、状态校验与服务入口；失败/超时 → `blocked`，不得猜测补全。
- 真实模型语义诊断的可观测性、成本与准确性为 `[待验证]`；未验证前只作候选，不纳入 PASS 证据。

---

## 5. 跨机调度、节点掉线与租约/检查点接力（CORE-014 / CORE-016 / E2E-D）

### 5.1 节点生命周期与设备共享（冻结）

- 节点事实源：`workers.status` + `worker_instances.status` / `last_heartbeat_at` + `execution_leases.status`；`node_lifecycle_states` 只承载共享策略与生命周期旁证，**不造离线第二真相源**。
- 允许状态：`online` / `draining` / `offline`。
  - `online`：可接纳新实例；
  - `draining`：不接纳新实例，存量安全完成或排空；
  - `offline`：心跳超时或显式下线，撤销/回收活跃租约，实例置 `paused`/`failed`；重新上线只能由节点新 boot 注册/心跳路径以 `last_state_reason='new_boot'` 且新 boot 身份触发。
- 设备所有者可 `pause_node_share` / `resume_node_share`：`share_paused=1` 时停止新 spawn、不接纳新任务，但**不**强制终止已在安全执行且未超时/未撤销的实例；设备硬上限 `hard_slot_limit` 任何角色不得突破。设备所有者唯一真相源为 `workers.owner_actor_id`，直接复用既有 `_check_worker_owner`；为空时仅 `SUPREME` 可治理。
- `resume_node` 仅允许 `draining → online`（且无活跃排空实例）；`offline → online` 不由管理端恢复接口触发，管理端对非 `draining` 调用返 `validation_error`(422) 零落库。
- 共享暂停/恢复与节点状态变更均写 `audit_events`（`autonomy.node.share_paused` / `resumed` / `drained` / `offline`）。

### 5.2 掉线租约失效与旧写拒绝（冻结）

- 心跳超时 → `offline`：同事务撤销该节点所有 `active` 租约（`_revoke_lease_in_tx`，`reason='worker_offline'`），由服务端记录 `old_lease_end_proof` 并写审计；撤销本身**不**写 `lease_handoffs`；不把 `active` 租约改挂新 Session。
- `lease_handoffs` 严格延续 `007_worker_fencing_handoff.sql` 与既有 `_record_handoff` 语义：仅在真正签发后继租约（`to_lease_id` / `to_attempt_id` / `to_fencing_token` 全非空）时，以既有 8 个合法原因码（`worker_offline` / `worker_paused` / `resource_exceeded` / `lease_expired` / `new_boot` / `task_transition` / `revision_superseded` / `manual_revoke`）写入；需要标注接力/掉线上下文时只写 `handoff_reason_detail`。`021` 不改 `007`、不 `ALTER` 既有表，禁止新造 `relay` 等原因码。
- 旧租约/旧 fencing/旧版本写回：
  - 旧 `fencing_token` → `stale_fencing_token`(409)；
  - 旧 `epoch` → 既有 `lease_expired` / `stale_fencing_token`(409)；
  - 旧 Session `version` / 旧上下文 `version` → `session_context_stale` / `session_rotation_conflict`(409)；
  - 旧实例 `version` → `agent_instance_stale`(409)。
  均零脏写，不进入账本或合并流程。
- 取消优先：取消受理后旧结果一律 409；不可撤销外部副作用如实记录，不冒充已终止。

### 5.3 跨节点实例接力（冻结）

`relay_instance` 复用 Phase 4 交接包语义，不新建第二套检查点；恢复不在接力单事务内完成，而由调用方在提交释放写锁后独立调用；单事务精确顺序冻结如下（因 `spawn_agent_instance` 新建实例时 `current_session_id=None`，且 Phase 4 `rotate_session` 只适用于**同一** `agent_instance_id`，不得把同实例轮转语义套到跨实例接力）：

1. **前置校验（同一事务）**：源实例 `running/idle`、源 Session `active`、源 Task / Revision / Mandate 有效；源租约若 `active` 须 `fencing_token` 匹配；目标节点 `online`、`share_paused=0`、非 `draining`、目标 daemon `online` 且属于目标节点、槽位充足、能力证据匹配。
2. **源租约核销**：源租约 `active` 时在同一事务内撤销/释放（`_revoke_lease_in_tx`；释放走既有释放的事务内路径），由服务端生成 `old_lease_end_proof`（结构化摘要，调用方传入一律忽略）；无活跃租约时记录 `lease_id=None, status='absent'`。此处撤销本身**不**写 `lease_handoffs`；`lease_handoffs` 仅在后续真正签发后继租约时按 `007` 与 `_record_handoff` 既有语义、以既有 8 个合法原因码写入（需要标注接力上下文时只写 `handoff_reason_detail`）。
3. **目标新实例**：同一事务在目标节点创建新 `AgentInstance`（`current_session_id=None`），从源实例继承 Profile / Task / Mandate / 父实例并更新 `node_id` / `daemon_instance_id`；源实例置 `lifecycle_status='stopped'` + `stop_reason='relayed'`。
4. **新 Session 与源 Session 关闭**：同一事务在**新实例**上开启 `new_session`（`agent_instance_id=new_instance.id`、`previous_session_id=old_session.id`、`seq_no=1`，因新实例无历史 Session），源 Session 置 `status='rotated'` + `close_reason`、源 `session_context_states.state='rotated'`；**禁止**在源实例上调用同实例语义的 `rotate_agent_session`。
5. **交接包提交（单事务终点）**：复用 Phase 4 交接包字段校验与凭据扫描；命中凭据则回滚写事务、退出写锁后独立写 `memory.handoff.secret_rejected` 审计并返 `session_handoff_credential_forbidden`(422)；通过则写 `session_handoff_packets(recovery_status='pending', previous_session_id=old_session.id, new_session_id=new_session.id)`，按 Phase 4 §1.2.5 初始化新 Session 的 `session_context_states`，提交后返回 `new_instance_id` / `new_session_id` / `handoff_id`。**单事务内不得调用 `recover_session`**；阶段 1 任一步失败则整笔回滚。恢复由调用方或外部控制循环（如 Watchdog 恢复编排）在阶段 1 提交并释放写锁后**独立调用** `recover_session`；若失败，由 `recover_session` 按 Phase 4 既定语义在独立事务中将该已提交交接包置 `blocked` 并返 `session_recovery_blocked`(409) 快照。
6. 旧租约/旧 fencing/旧版本后续写回一律 409。
- 以上“先建新实例、再在新实例上开新 Session”的顺序与既有 `rebuild_agent_instance_on_daemon` 一致，但复用 Phase 4 `rotated` / `pending` 语义，不沿用其 `aborted` / `recycled` 语义。
- 检查点、交接包、引用图与事件订阅不复制第二份；接力只换实例/节点/Session 身份，Task / Revision / Mandate / Thread 保持连续。
- 单机多逻辑节点模拟仅证明控制面账本与状态机；真实多物理机/休眠/掉电为 `[暂不可行]` / `[待验证]`。

### 5.4 跨节点 + 递归并发下预算与槽位不超额（冻结）

- 同一事务内同时校验：父子预算（`016` 原子预留）、任务/项目/节点三层槽位、递归深度、能力证据。
- 父子预算不重复占用或计费；跨节点竞争同一 `budget_pools` 时以原子预留/结算收敛，超限即拒绝，不做“先执行后补账”。
- 压测断言（P5-E2E-D-01/02）：多节点 + 递归委派 + 并发领取后，`active_slots_held` / `reserved_tokens` / `settled_tokens` / `conservative_held_tokens` 与账本一致，任何维度不超硬限。

---

## 6. 完整接口契约

### 6.1 模块归属（冻结）

- 新增 `control_plane/autonomy.py`：承载 §2 / §3 / §5 的服务入口与确定性辅助函数（标准 Python 模块，**不得**新增 `Protocol` / `ABC`）。
- 新增 `control_plane/watchdog.py`：承载 §4 的检测、恢复与副作用核验（同上约束）。
- 模型落入既有 `control_plane/models.py` 的纯追加 ORM 定义；路由并入既有 `control_plane/api.py`（必须在 `create_app()` 前注册）；Schema 并入 `control_plane/schemas.py`；`ACTION_ROLES` 接入既有 `control_plane/service.py`；不另建第二套权限表。
- 复用既有 `service.py` 的 `spawn_agent_instance` / `evaluate_capability_admission` / `upsert_project_autonomous_policy` / `create_autonomous_task` / `escalate_unowned_task` / `suspend_timed_out_unowned_task` / `change_task_ownership` / 租约入口；复用 `events.py` 异步工具与 `memory.py` Phase 4 入口。
- **事务边界（冻结）**：`autonomy.py` / `watchdog.py` 的组合写事务必须复用 `service.py` / `events.py` / `memory.py` 中接受外部 `session` 且内部不 `begin()` 的事务内 helper；已开启写事务严禁调用自带 `session.begin()` 的外层公开入口（`spawn_agent_instance` / `evaluate_capability_admission` / `escalate_unowned_task` / `suspend_timed_out_unowned_task` / `revoke_lease` / `create_autonomous_task` / `recover_session`）。外层公开入口保留独立事务与既有行为。

### 6.2 服务入口（冻结接口语义，`[需开发]`）

| 服务入口 | 动作 |
| --- | --- |
| `delegate_spawn(actor, parent_instance_id, *, profile_id, node_id, daemon_instance_id, task_id, revision_id, requested_actions, requested_tools, requested_executors, requested_path_prefixes, requested_budget, max_merge_risk, max_release_risk, required_capabilities, executor_kind, model_id, env_fingerprint, max_depth=None, idempotency_key)` | 父实例受控递归委派；服务端签发不扩大父权的子 Mandate（§2.2） |
| `list_delegations(actor, project_id, *, parent_instance_id=None, task_id=None, status=None, limit=50)` | 只读委派账本（`limit` 1–200） |
| `get_delegation(actor, delegation_id)` | 只读单条委派 |
| `pause_node_share(actor, node_id, *, reason, idempotency_key)` | 设备所有者暂停节点共享（§5.1） |
| `resume_node_share(actor, node_id, *, reason, idempotency_key)` | 恢复节点共享 |
| `drain_node(actor, node_id, *, reason, drain_timeout_seconds, idempotency_key)` | 节点安全排空（§2.4） |
| `resume_node(actor, node_id, *, reason, idempotency_key)` | 仅 `draining → online`（无活跃排空实例）；`offline` 只能经新 boot 注册/心跳以 `last_state_reason='new_boot'` 恢复，管理端对非 `draining` 返 `validation_error`(422) |
| `get_node_lifecycle(actor, node_id)` | 只读节点生命周期/共享状态 |
| `drain_agent_instance(actor, instance_id, *, reason, idempotency_key)` | 实例安全排空/停止（§2.4） |
| `create_autonomous_task_from_event(actor, event_id, *, title, goal, priority_band, difficulty, target_profile_id, requested_actions, requested_tools, requested_executors, requested_path_prefixes, requested_budget, acceptance_criteria, constraints, initiator_id=None, requested_merge_risk=None, requested_release_risk=None, pool_id=None, idempotency_key)` | 基于有效事件/订阅创建无主任务与受策略封顶 Mandate（§3.1）；`initiator_id` 非空在委派既有 `create_autonomous_task` 前显式返 `autonomous_origin_forbidden`(403) 零落库 |
| `sweep_unowned_escalations(actor, project_id, *, now=None, limit=50, idempotency_key)` | 确定性超时挂起扫描：只读取得超期候选后逐条独立事务调用既有 `suspend_timed_out_unowned_task`（§3.3） |
| `run_watchdog_cycle(actor, project_id, *, now=None, max_findings=50, dry_run=False, idempotency_key)` | 外部控制循环：检测 → 确定性恢复 → 复查至 `recovered`/`blocked`（§4.3） |
| `list_watchdog_findings(actor, project_id, *, status=None, finding_kind=None, limit=50)` | 只读检测列表（`limit` 1–200） |
| `get_watchdog_finding(actor, finding_id)` | 只读单条检测 |
| `recover_watchdog_finding(actor, finding_id, *, action, evidence_ref, evidence_sha256, idempotency_key)` | 受控恢复动作（`action ∈ retry|stop|relay|block`），复核 Mandate 与副作用（§4.3/§4.4） |
| `verify_side_effect_state(actor, *, task_id, check_kind, expected_state, observed_state, verdict, evidence_ref, evidence_sha256, async_tool_call_id=None, agent_instance_id=None, idempotency_key)` | 写副作用核验证据（append-only，§4.4） |
| `relay_instance(actor, instance_id, *, target_node_id, target_daemon_instance_id, handoff_packet, idempotency_key)` | 跨节点实例接力：单事务新实例 + 新 Session + `session_handoff_packets(pending)`，提交后返回 `new_instance_id` / `new_session_id` / `handoff_id`；恢复由调用方在提交释放写锁后独立调用 `recover_session`（§5.3）；不复用同实例 `rotate_session` |

纪律：所有入口先 `_precheck_actor_type`；写入口要求非空 `idempotency_key`；读入口不接受幂等键；`dry_run=True` 的 Watchdog 周期只读，不写 finding、不改状态。

### 6.3 最小 HTTP 路由（`[需开发]`，须在 `create_app()` 前注册）

| 方法 | 路径 | 服务入口 | 切片 |
| --- | --- | --- | --- |
| POST | `/api/v1/instances/{instance_id}/delegations` | `delegate_spawn` | P5-S2 |
| GET | `/api/v1/projects/{project_id}/delegations` | `list_delegations` | P5-S2 |
| GET | `/api/v1/delegations/{delegation_id}` | `get_delegation` | P5-S2 |
| POST | `/api/v1/nodes/{node_id}/share/pause` | `pause_node_share` | P5-S2 |
| POST | `/api/v1/nodes/{node_id}/share/resume` | `resume_node_share` | P5-S2 |
| POST | `/api/v1/nodes/{node_id}/drain` | `drain_node` | P5-S2 |
| POST | `/api/v1/nodes/{node_id}/resume` | `resume_node` | P5-S2 |
| GET | `/api/v1/nodes/{node_id}/lifecycle` | `get_node_lifecycle` | P5-S2 |
| POST | `/api/v1/instances/{instance_id}/drain` | `drain_agent_instance` | P5-S2 |
| POST | `/api/v1/events/{event_id}/autonomous-tasks` | `create_autonomous_task_from_event` | P5-S3 |
| POST | `/api/v1/projects/{project_id}/unowned/sweep` | `sweep_unowned_escalations` | P5-S3 |
| POST | `/api/v1/projects/{project_id}/watchdog/cycles` | `run_watchdog_cycle` | P5-S4 |
| GET | `/api/v1/projects/{project_id}/watchdog/findings` | `list_watchdog_findings` | P5-S4 |
| GET | `/api/v1/watchdog/findings/{finding_id}` | `get_watchdog_finding` | P5-S4 |
| POST | `/api/v1/watchdog/findings/{finding_id}/recover` | `recover_watchdog_finding` | P5-S4 |
| POST | `/api/v1/side-effects/verify` | `verify_side_effect_state` | P5-S4 |
| POST | `/api/v1/instances/{instance_id}/relay` | `relay_instance` | P5-S4 |

### 6.4 新增 `ACTION_ROLES`（冻结）

| `action` 键 | 允许 `actor_type` | 对应服务入口 |
| --- | --- | --- |
| `autonomy.delegation.write` | SUPREME / DEVELOPER / AGENT | `delegate_spawn` / `drain_agent_instance` |
| `autonomy.delegation.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `list_delegations` / `get_delegation` |
| `autonomy.node.manage` | SUPREME / DEVELOPER（叠加既有 `_check_worker_owner`：`SUPREME` 直通，其余须为 `workers.owner_actor_id`） | `pause_node_share` / `resume_node_share` / `drain_node` / `resume_node` |
| `autonomy.node.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `get_node_lifecycle` |
| `autonomy.event.write` | SUPREME / DEVELOPER / AGENT | `create_autonomous_task_from_event` |
| `autonomy.escalation.sweep` | SUPREME / DEVELOPER / AGENT | `sweep_unowned_escalations` |
| `autonomy.watchdog.run` | SUPREME / DEVELOPER / AGENT | `run_watchdog_cycle` / `recover_watchdog_finding` |
| `autonomy.watchdog.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER | `list_watchdog_findings` / `get_watchdog_finding` |
| `autonomy.side_effect.verify` | SUPREME / DEVELOPER / AGENT | `verify_side_effect_state` |
| `autonomy.relay.write` | SUPREME / DEVELOPER / AGENT | `relay_instance` |

约束：上表只声明 `actor_type` 准入；实际仍叠加项目成员资格、Task Mandate、可见性、对象归属与设备所有者校验。`WORKER` / `TESTER` 不得委派、扩缩、暂停共享、主动立案、运行 Watchdog 或跨节点接力，越权统一 403；`restricted_test` 关联对象对 `WORKER` 彻底隐藏（见 §6.6）。`SUPREME` 非越权豁免。

### 6.5 Schema 约束（冻结，全部 `extra="forbid"`）

| Schema | 关键字段约束 |
| --- | --- |
| `DelegationSpawnRequest` | `profile_id` / `node_id` / `daemon_instance_id` / `task_id` / `revision_id` 非空；四个请求列表枚举；`requested_budget` 多维整数 `>=0`；`max_merge_risk` / `max_release_risk` 枚举；`max_depth` 可选 1–8；`idempotency_key` 非空 |
| `NodeSharePauseRequest` | `reason` 1–500；`idempotency_key` 非空 |
| `NodeShareResumeRequest` | `reason` 1–500；`idempotency_key` 非空 |
| `NodeDrainRequest` | `reason` 1–500；`drain_timeout_seconds` 1–86400；`idempotency_key` 非空 |
| `NodeResumeRequest` | `reason` 1–500；`idempotency_key` 非空 |
| `InstanceDrainRequest` | `reason` 1–500；`idempotency_key` 非空 |
| `AutonomousTaskFromEventCreate` | `title` / `goal` 非空；`priority_band` ∈ `urgent/normal/background`；`difficulty` ∈ `D1–D4`；`requested_*` 列表；`requested_budget` 多维整数；`acceptance_criteria` / `constraints` 列表；`initiator_id` 可选（非空即 `autonomous_origin_forbidden`(403)）；`requested_merge_risk` / `requested_release_risk` 可选枚举；`pool_id` 可选；`idempotency_key` 非空 |
| `UnownedSweepRequest` | `now` 可选 ISO UTC；`limit` 1–200；`idempotency_key` 非空 |
| `WatchdogCycleRequest` | `now` 可选 ISO UTC；`max_findings` 1–200；`dry_run` 布尔；`idempotency_key` 非空 |
| `SideEffectVerifyRequest` | `task_id` / `check_kind` / `expected_state` / `observed_state` / `verdict` / `evidence_ref` / `evidence_sha256` 非空或枚举；`evidence_sha256` 64 位小写 hex；`idempotency_key` 非空 |
| `WatchdogRecoverRequest` | `action` ∈ `retry/stop/relay/block`；`evidence_ref` / `evidence_sha256` 非空或 64 位小写 hex；`idempotency_key` 非空 |
| `InstanceRelayRequest` | `target_node_id` / `target_daemon_instance_id` 非空；`handoff_packet` 必含 Phase 4 §4.4 全部调用方字段；不得携带 `new_session_id` / `old_lease_end_proof`；`idempotency_key` 非空 |

共 12 个 Schema，全部 `extra="forbid"`；字段与 §6.2 服务入口逐一对应。

### 6.6 固定校验顺序、权限与 `restricted_test`（冻结）

顺序固定：**身份预检（403）→ 形式参数/空幂等键校验（422）→ 项目/对象存在性与归属（404，跨项目同 404）→ `_authorize_write`（403）→ `_idempotent` 幂等回放（同键同载荷 `deduped`；同键异载荷 `idempotency_conflict`(409)）→ 业务/策略/状态/预算/CAS（403/422/409）→ 写事务**。

- 形式校验恒先于存在性/授权/幂等；业务校验恒在幂等回放之后，确保同键异载荷的确定性 409 不被业务 422 提前截胡。
- 写事务使用既有防死锁模式；文件型 SQLite 的 `_reject` 审计路径不得在持写锁事务内开第二连接写 `audit_events`；409/422 拒绝须退出写锁后再审计。
- `restricted_test`：若委派/看门狗记录关联的任务、实例、Session 或异步调用涉及 `restricted_test` 记忆对象、Session 或交接包，`WORKER` 读取一律 404（`delegation_not_found` / `watchdog_finding_not_found` / 既有 `session_*_not_found`）；`list_delegations` / `list_watchdog_findings` 对 `WORKER` 按同一规则过滤命中的条目（不返回、不计数、不泄露存在性），与 Phase 4 列表隐藏规则一致。
- 跨项目、失权、Mandate 失效或超出 `PROJECT_ROLE_CAP` 一律拒绝；不得以 `SUPREME` 绕过可见性或跨项目边界。

### 6.7 错误码与状态码矩阵（`[需开发]`，复用优先）

| 错误码 | HTTP | 触发条件 |
| --- | --- | --- |
| `delegation_parent_inactive` | 409 | 父实例非 `running/idle` 或无 active Session |
| `delegation_scope_exceeded` | 403 | 子 Mandate 扩大父 Mandate / 跨任务越界 |
| `delegation_depth_exceeded` | 422 | 递归深度超过 `max_depth`（默认 3，范围 1–8） |
| `delegation_concurrency_exceeded` | 409 | 任务/项目/节点任一层并发槽位超限 |
| `delegation_not_found` | 404 | 委派不存在（含跨项目；`restricted_test` 对 WORKER 同码隐藏） |
| `mandate_invalid` | 403 | 父/子 Mandate 不存在、非 active 或过期 |
| `mandate_revoked` | 403 | 撤销链任一级 revoked/expired/superseded |
| `capability_admission_denied` | 403 | 能力准入 denied 且无既有 `denial_code` |
| `node_not_found` | 404 | 节点不存在（`workers` 全局身份；不泄露存在性） |
| `node_owner_mismatch` | 403 | 非设备所有者且非 `SUPREME` 尝试暂停/恢复共享；`autonomy.node.manage` 以 `workers.owner_actor_id` 判定并返该码，最终写操作仍由既有 `_check_worker_owner` 复核，不新建权限模型 |
| `node_share_paused` | 409 | 共享暂停期间请求新 spawn / 接纳 |
| `node_draining` | 409 | 排空期间请求新 spawn / 接纳 |
| `node_offline` | 409 | 节点离线请求新 spawn / 接纳（复用 `worker_offline` 语义时可返回既有码） |
| `agent_instance_stale` | 409 | 旧实例 `version` 写回（复用既有 CAS 语义） |
| `stale_fencing_token` | 409 | 旧 `fencing_token` 写回（复用） |
| `lease_expired` | 409 | 旧 `epoch` / 租约过期（复用） |
| `autonomous_policy_missing_or_disabled` | 403 | 无主任务策略缺失/禁用（复用） |
| `autonomous_policy_ceiling_exceeded` | 403 | 无主任务超策略天花板（复用） |
| `unauthorized_autonomous_event_source` | 403 | 事件来源不在策略白名单（复用） |
| `autonomous_origin_forbidden` | 403 | `initiator_id` 非空或把事件发送者当人类发起人（新增入口显式判定；既有 `create_autonomous_task` 的 `forged_human_initiator_rejected`(422) 语义不变） |
| `task_not_unowned` | 409 | 已有人类主责仍尝试按无主升级（复用） |
| `claim_timeout_not_reached` | 409 | 未到超时即触发挂起（复用） |
| `async_mandate_invalid` | 403 | `complete_async_tool_call` / `recover_session` / `recover_watchdog_finding(retry|relay)` 前绑定 Mandate 撤销、过期或非 active（TD 收口，零脏写；`cancel` 与 `stop|block` 放行） |
| `session_recovery_blocked` | 409 | 复用 Phase 4 §4.4：`relay_instance` 交接包提交后由调用方独立调用 `recover_session` 失败或非法状态推进 |
| `watchdog_finding_not_found` | 404 | 检测不存在（含跨项目；`restricted_test` 对 WORKER 同码隐藏） |
| `watchdog_finding_stale` | 409 | 检测 `version` CAS 失败 |
| `watchdog_retry_exhausted` | 409 | 恢复尝试达到 `max_retries` 仍失败 |
| `side_effect_verification_required` | 409 | 有副作用重试前缺少核验证据 |
| `side_effect_verification_unknown` | 409 | 核验判决 `unknown`，阻断重试与未知消耗释放 |
| `side_effect_unsafe` | 409 | 核验判决 `unsafe`，阻断并升级 |
| `forbidden` / `not_found` | 403 / 404 | 复用既有身份/对象拒绝 |
| `validation_error` | 422 | 入参/配置越界（复用） |
| `idempotency_conflict` | 409 | 同键异载荷（复用） |

---

## 7. 切片拆分、1:1 TDD 验收矩阵与诚实边界

### 7.1 切片计划（P5-S1..S4，冻结）

| 切片 | 主题 | 主要交付 | 依赖 | 迁移 |
| --- | --- | --- | --- | --- |
| P5-S1（P5-MIG） | `021` 迁移 + 模型 + 节点生命周期/委派账本/看门狗检测/副作用核验基础 | `021` + ORM + 迁移测试 + 断言 | Phase 1 `014`–`017`；Phase 3 `019`；Phase 4 `020` | **仅本切片引入 `021`**（先签 `TR-P5-MIGRATION-ASSERTIONS-001`） |
| P5-S2（P5-DELEG） | 动态扩缩、受控递归委派、能力准入、优先级防饥饿、节点共享/排空 | `delegate_spawn` / `list_delegations` / `get_delegation` / 节点共享与排空 + 路由 + 测试 | P5-S1；P5 契约 §2/§5.1–§5.2 | 零新增 `.sql` |
| P5-S3（P5-AUTO） | SP 式主动事件立案、无主策略封顶、阻塞/超时/三分类结算、`TD-P3-ASYNC-MANDATE-001` 收口 | `create_autonomous_task_from_event` / `sweep_unowned_escalations` + 异步 Mandate 复核 + 路由 + 测试 | P5-S1、P5-S2；Phase 3 `events.py`；Phase 4 `memory.py` | 零新增 `.sql` |
| P5-S4（P5-WD） | 独立 Watchdog、确定性恢复、副作用核验、跨节点接力、E2E-D/F 收口、kernel guard 挂载 | `watchdog.py` / `run_watchdog_cycle` / `recover_watchdog_finding` / `verify_side_effect_state` / `relay_instance` + 路由 + 全链测试 | P5-S1..S3 | 零新增 `.sql` |

纪律：每切片先 TDD 红灯（可失败用例先行）再实现；完成须真实测试、静态必检与独立复核；不以模型自述或历史绿灯代替。`TR-P5-MIGRATION-ASSERTIONS-001` 的具体断言文本与旧测试白名单由**总管**在契约冻结后签发，P5-S1 过审后自动失效。

### 7.2 用例编号与判定口径（冻结）

- 迁移：`P5-MIG-POS-01..02` / `P5-MIG-NEG-01..02`（4 条）。
- 扩缩与递归委派：`P5-DELEG-POS-01..02` / `P5-DELEG-NEG-01..03`（5 条）。
- 主动执行与无主兜底：`P5-AUTO-POS-01..02` / `P5-AUTO-NEG-01..02`（4 条）。
- Watchdog 与副作用核验：`P5-WD-POS-01..02` / `P5-WD-NEG-01..03`（5 条）。
- 跨机并发 E2E-D：`P5-E2E-D-01..02`（2 条）。
- 自愈与控制 E2E-F：`P5-E2E-F-01..02`（2 条）。
- 异步 Mandate 收口：`P5-ASYNC-MANDATE-01..02`（2 条）。
- 合计 **24 条**，与 §7.3 表格行严格 1:1。

判定：正向用例必须真实执行并断言账本/状态/证据一致；负向用例必须断言确定性错误码、零脏写/零越权/零越界；任一无真实运行证据即维持 `[需开发]`/`[待验证]`。

### 7.3 TDD 验收矩阵

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P5-MIG-POS-01 | 正向 | 空库迁移至 `021` | 4 张新表/全部唯一与查询索引/触发器存在；`foreign_keys=1`；`integrity_check=ok`；`journal_mode=WAL` |
| P5-MIG-POS-02 | 正向 | 对 `020` 既有数据升级 | 既有行零变化；新表可引用既有 `workers` / `tasks` / `agent_instances` / `agent_sessions` / `async_tool_calls` |
| P5-MIG-NEG-01 | 负向 | 校验 `001`–`020` 字节/校验和 | 零变化；`021` 无 `ALTER`/`DROP` 既有对象 |
| P5-MIG-NEG-02 | 负向 | 尝试 `UPDATE`/`DELETE` 不可变/追加行 | 触发器 `RAISE(ABORT)`；委派/看门狗/副作用证据不可被静默改写或删除 |
| P5-DELEG-POS-01 | 正向 | 父实例委派子实例 | 子 Mandate ⊆ 父、`depth=1`、预算不重复、能力证据通过、槽位不超额、`delegation_records` 落账 |
| P5-DELEG-POS-02 | 正向 | `Background` 连续等待超阈值 + `urgent` 运行中 | 下一可用槽位优先调度 `Background`；不中断运行中任务；不突破预算/资源/权限 |
| P5-DELEG-NEG-01 | 负向 | 子 Mandate 扩大 / 撤销链断 / 递归超 `max_depth` | `delegation_scope_exceeded`(403) / `mandate_revoked`(403) / `delegation_depth_exceeded`(422)，零落库 |
| P5-DELEG-NEG-02 | 负向 | 任务/项目/节点任一层并发槽位超限 | `delegation_concurrency_exceeded`(409)，零超发、零脏写 |
| P5-DELEG-NEG-03 | 负向 | 能力证据缺失/过期、节点 `draining`、共享暂停 | `capability_admission_denied`(403) / `node_draining`(409) / `node_share_paused`(409)，零落库 |
| P5-AUTO-POS-01 | 正向 | 有效事件 + 有效订阅 + 策略白名单创建无主任务 | `origin_type='agent_event'`、`origin_ref=event_id`、`initiator_id=NULL`、`current_owner_id=NULL`、Mandate ⊆ Policy；不伪造人类外键 |
| P5-AUTO-POS-02 | 正向 | 无主任务阻塞升级 + 超时扫描 | `cabinet_reports(group_chat)` + `unowned_claim_queue(awaiting_claim)`；超时后任务 `paused`、租约撤销、三分类结算正确 |
| P5-AUTO-NEG-01 | 负向 | 伪造人类 `initiator_id` / 超策略 / 未授权事件来源 | `autonomous_origin_forbidden`(403) / `autonomous_policy_ceiling_exceeded`(403) / `unauthorized_autonomous_event_source`(403)，零落库 |
| P5-AUTO-NEG-02 | 负向 | 已有人类主责 / 未到超时 / 策略缺失或禁用 的无主升级调用 | `task_not_unowned`(409) / `claim_timeout_not_reached`(409) / `autonomous_policy_missing_or_disabled`(403)，零落库 |
| P5-WD-POS-01 | 正向 | 心跳丢失/租约超时/无进展故障注入 | 生成对应 `watchdog_findings`；确定性恢复至 `recovered`；`attempt_count` 正确 |
| P5-WD-POS-02 | 正向 | 有副作用重试前核验 `safe_to_retry`；另案 `already_applied` | 允许一次重试并结算；`already_applied` 幂等收敛，不重复副作用 |
| P5-WD-NEG-01 | 负向 | 恢复连续失败达到 `max_retries` | `status='blocked'` + 非空 `blocked_reason` + `watchdog.retry_exhausted` 审计；不无限重试 |
| P5-WD-NEG-02 | 负向 | 撤销 Mandate / 任务取消后 `recover_watchdog_finding(retry|relay)` 与 `(stop|block)` | `retry`/`relay` → `async_mandate_invalid`(403) 零脏写、不自行恢复/不重签 Mandate；`stop`/`block` 允许并落 `blocked` 收敛 |
| P5-WD-NEG-03 | 负向 | 副作用核验 `unknown` / `unsafe` | `side_effect_verification_unknown`(409) / `side_effect_unsafe`(409)，不重试、不释放未知消耗 |
| P5-E2E-D-01 | 正向 | 单机多逻辑节点：节点 A `draining` → 实例/租约/检查点接力至节点 B | 旧租约结束证明、新 Session 交接、订阅/任务连续；旧 fencing/旧版本 409；预算/槽位不超额 |
| P5-E2E-D-02 | 正向 | 心跳超时 → `offline` → 新 boot 接管 | 旧租约失效、旧写拒绝、无离线第二真相源；重启后状态可恢复 |
| P5-E2E-F-01 | 正向 | 故障注入：心跳/资源/重复调用/无进展 | 确定性检测与恢复优先；语义诊断仅候选；最终 `recovered` 或明确 `blocked` |
| P5-E2E-F-02 | 负向 | 故障不可恢复 + 撤销 Mandate | 明确 `blocked` + 群聊/待认领升级；撤销后不自行恢复；不伪造成功 |
| P5-ASYNC-MANDATE-01 | 正向 | 绑定 Mandate 仍有效时 `complete`/`cancel` | 正常完成/取消；审计 `async.mandate.recheck`；结果/取消事件正确落账 |
| P5-ASYNC-MANDATE-02 | 负向 | 绑定 Mandate 撤销/过期时 `complete` / `recover_session` / `recover_watchdog_finding(retry|relay)`，以及 `cancel` / `recover_watchdog_finding(stop|block)` | 阻断路径 `async_mandate_invalid`(403) 零脏写、旧结果不入账；`cancel` 与 `stop|block` 成功收敛（不因撤销锁死）；`async.mandate.rejected` 仅阻断路径锁外写入；无绑定调用放行 |

### 7.4 诚实边界（冻结）

- 本地确定性可测：§7.3 全部 `P5-MIG` / `P5-DELEG` / `P5-AUTO` / `P5-WD` 与 `P5-E2E-D-01` / `P5-E2E-F-01` / `P5-ASYNC-MANDATE` 的账本、状态、授权、预算与迁移断言。
- **单机多逻辑节点模拟**（同一 SQLite + 多个逻辑 `worker` / `daemon` 身份）只能证明控制面状态机与账本不超额；标记为 `[实测]` 时须明确注明“单机模拟”，不得写成真实多物理机。
- `[暂不可行]`：真实多物理机并发、真实休眠/掉电、真实网络分区、真实外部副作用不可撤销性核验。不得以 Mock、离线模拟或单机多逻辑节点冒充真实 E2E-D。
- `[待验证]`：真实模型语义诊断的可观测性、成本与准确性；真实供应商额度/计量。未验证前只允许保守上界场景，其余阻断。
- `ADR-09_FINAL` 外部正式分支保护保持 `DEFERRED_TO_PHASE_6`；`TD-P0-GIT-001` 容器层干净 `git init` 保持 `[暂不可行]`；`TD-P3-ASYNC-MANDATE-001` 仅在 P5-S3 通过 §3.4 用例并由总管登记后关闭，本契约冻结本身不关闭。
- 绿色静态检查、Mock、离线确定性模拟各自只支持对应结论，不等于产品验收或 Phase 5 关闭。

### 7.5 冻结结论与后续门禁

1. **本轮落盘**：本文件仅冻结 Phase 5 七项核心（`021` 迁移蓝图、动态扩缩与受控递归委派、SP 式主动事件与无主兜底、独立 Watchdog 与副作用核验、跨机调度与接力、服务/路由/权限/Schema/错误码、切片与 TDD 矩阵），并绑定基线、继承约束与诚实边界。
2. **迁移门禁**：Phase 5 仅新增单份纯追加 `migrations/021_phase5_autonomy_selfhealing.sql`，且仅由 P5-S1 引入；落盘前须另签 `TR-P5-MIGRATION-ASSERTIONS-001`，`001`–`020` 零改写。
3. **编码准入**：本契约已通过 `grok` 第 2 轮独立冻结复审并由总管切换为 `FROZEN` 登记 `BASELINE_MANIFEST.json`；`TR-P5-MIGRATION-ASSERTIONS-001` 经 `grok` 核证通过后方可进入 P5-S1 编码，落地前所有 Phase 5 能力维持 `[需开发]`。
4. **边界**：`TD-P3-ASYNC-MANDATE-001` 按 §3.4 在 P5-S3 收口，未通过前保持未关闭；`DEFERRED_TO_PHASE_6`、`TD-P0-GIT-001`、真实跨物理机与真实语义诊断等受限能力不得冒充达标。
