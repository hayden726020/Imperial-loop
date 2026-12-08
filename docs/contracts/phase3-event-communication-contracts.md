# Phase 3 事件与通信最小契约冻结（P3 首批）

- **文档状态**：FROZEN（2026-12-08 经 Grok 第 3 轮独立冻结复审 PASS，审定原件 SHA-256 `37e5772653fc9e90fe09a12563b5a17e5f287b3259c69b4a3147c6631b1e6de3`；本文件冻结接口与不变量契约，不代表 Phase 3 能力已实现或产品级关闭）
- **冻结基线与日期**：Master PRD V2.2 / Engineering Roadmap V2.2 / `ADR-08_FINAL` / `ADR-09_FINAL` / Phase 3 起始 HEAD `5f9769de30c5c1f1d1d54448f66e85159a2559d5`（C12）；起草日 2026-12-08。
- **文件性质**：Phase 3 编码前接口先行契约草案。仅新增本文件，零代码、零迁移、零既有契约改动。

---

## 0. 文档控制、权威依据与诚实边界

### 0.1 权威顺序与基线绑定

发生冲突时按以下顺序裁决：① 合法治理者授权与已确认决议；② Master PRD V2.2；③ 经授权的项目策略与正式 TaskRevision；④ 子 PRD / 技术设计（含本契约与 `ADR-08_FINAL` / `ADR-09_FINAL`）；⑤ Agent 即时计划或模型自述。

本契约不覆盖 V2.2 原件、不重写无关章节、不变更 V3.1 自主研发授权。与 V2.2 冲突条款按 `ADR-08_FINAL` 执行，其余以 V2.2 为准。基线文件引用（只读，不改）：

- `docs/adr/ADR-08_FINAL.md`（架构收敛与协作体验补丁，ACTIVE 增量）
- `docs/adr/ADR-09_FINAL.md`（阶段门禁归属调整，ACTIVE 增量）
- `docs/contracts/phase2-runtime-gui-p0-contracts.md`（Phase 2 Router 队列、控制快路径、执行器与 GUI-P0 冻结接口）
- `docs/contracts/phase1-core-d3d4-contracts.md`（对象身份 / RBAC-Mandate / 原子预算 / 生命周期 / 兼容迁移）
- `docs/contracts/phase1-adr08-increments-contracts.md`（T/P/DMR / 归属与授权分离 / 无主任务 / 外部边界 / 共享事务）
- `docs/standards/v2.2-coverage-matrix.md`（CORE-017 事件通信条目只读索引）
- `control_plane/intent.py`、`control_plane/router_runtime.py`、`control_plane/service.py`、`control_plane/models.py`、`control_plane/api.py`

### 0.2 继承约束（不可放宽）

1. **ADR-09 外部保护归属**：外部正式分支保护配置与真实正负向验收为 `DEFERRED_TO_PHASE_6`。Phase 3 任何交付、验收或提示**不得**把外部分支保护标为 `PASS`；只允许如实标注 `[暂不可行]` 或 `[文档依据·未实测]`。
2. **TD-P0-GIT-001**：容器层干净 `git init` 与完整 Worktree 隔离未根治，保持延期 `[暂不可行]`。Phase 3 不以宿主 linked worktree 实测冒充容器根治。
3. **真实在线执行器边界**：真实在线 `codex exec` 端到端调用维持 `[暂不可行]` / `[待验证]`；本契约只冻结事件与通信接口，不把离线模拟 PASS 写成真实在线 PASS。
4. **单份纯追加迁移**：Phase 3 只允许新增 **一份** 纯追加迁移草案 `migrations/019_phase3_event_communication.sql`，且**仅由 P3-S1 引入**；严禁修改 `001`–`018` 任何字节。落盘前须另签 `TR-P3-MIGRATION-ASSERTIONS-001`，未签署不得写入迁移文件。
5. **轻量可组合架构**：不建设动态插件微内核、Cordis/TypeScript 全量迁移、运行时热卸载、插件市场、模块自动发现或独立部署微服务集群（`ADR-08_FINAL` §5.1、§5.4）。
6. **不增常驻审批 Agent**：朝廷式职责与界面隐喻不构成运行时固定审批链；不新增常驻「部门审批 Agent」（Engineering Roadmap V2.2 Phase 3；Master PRD V2.2 治理章节）。
7. **复用中央 SQLite**：事件、引用图与投递复用同一中央数据库、同一事务上下文；不建设独立消息数据库或独立图数据库（`ADR-08_FINAL` §2.4、§5.2）。
8. **五种证据标签**：`[实测]` / `[文档依据·未实测]` / `[需开发]` / `[暂不可行]` / `[待验证]`。`[实测]` 仅指当前可核的独立运行证据；读代码、读文档、历史绿灯均不得升级为 `[实测]`。本契约中 Phase 3 新能力默认 `[需开发]`。
9. **隔离与安全不变量**：身份认证、RBAC/Task Mandate、多维原子预算、Lease/Fencing、账本事务一致性、执行点鉴权、Merge Gate、审计为强制边界；任何事件路由、订阅或异步工具扩展不得绕过、禁用或拆散核心原子事务。

### 0.3 本轮「冻结」与「非冻结」边界总表

| 范围 | 本轮处置 | 诚实标签 |
| --- | --- | --- |
| 统一事件 Envelope（复用 `router_inbox.event_id`）、Thread/Subscription/Reference Graph 对象 ID 契约 | **冻结**（接口与不变量） | `[需开发]` |
| `019` 候选纯追加表、外键、唯一索引、不可变触发器边界 | **冻结**（表与约束草案） | `[需开发]`（落盘前无实现） |
| Trigger fast/slow 路径、普通讨论防误派、主动事件执行归属 | **冻结**（判定顺序与硬规则） | fast path 现件 `[文档依据·未实测]`；slow path 与防误派 `[需开发]` |
| Thread / Subscription / Pass-through 确定性路由 | **冻结**（语义与拒绝边界） | `[需开发]` |
| 持久投递、幂等消费、重试/死信、有界背压、异步工具、动态唤醒 | **冻结**（语义与确定性行为） | `[需开发]` |
| P3-S1..S4 切片、P3-ENV/ROUTE/DELIV/ASYNC 用例编号与判定 | **冻结**（用例编号与判定口径） | `[需开发]` |
| 背压水位、重试次数、租约时长、异步超时等具体数值 | **非冻结**（可调参数） | 参数可调、行为确定 |
| 真实在线执行器、真实跨物理机、外部保护、容器层隔离 | **非冻结/后移** | `[暂不可行]` / `[待验证]` / `DEFERRED_TO_PHASE_6` |
| 动态插件微内核、独立消息/图数据库、常驻审批 Agent | **明确不引入** | — |

### 0.4 与 Phase 1/2 现件的复用与不触碰边界

- **直接复用（只读）**：`DomainError` 与统一错误包 `{"error": {"code", "message", "details?"}}`；`Authorization` 与 `X-Actor-Token` 鉴权；`Idempotency-Key`；`_idempotent`、`_authorize`、`_audit`、`_record_rejection`、`_require`、`_precheck_actor_type`；RBAC 动作键；Lease/Fencing；多维原子预算；`agent_instances` / `agent_sessions` / `tasks` / `projects` / `agent_identities` / `audit_events` / `task_events` / `git_deliveries`。
- **Phase 2 现件（只读核对 `[文档依据·未实测]`）**：
  - `migrations/018_phase2_runtime_router_gui.sql` 已建 `router_scope_sessions`、`router_inbox`（以 `event_id` 为主键，含 `event_type`/`seq_id`/`sender_actor_id`/`permission_source`/`project_id`/`task_id`/`reference_refs_json`/`scope_key`/`visibility_scope`/`conversation_ref`/`idempotency_key`/`payload_ref`/`payload_sha256`/`status`/领取与 fencing 字段），并含身份不可变触发器与 4 个索引。
  - `control_plane/router_runtime.py` 已具备 `enqueue_router_event` / `claim_router_inbox`（头节点、同域合批、fencing 递增）/ `authorize_router_batch`（逐条发送者鉴权）/ `complete_router_event`（终态、fencing 校验）/ `get_router_inbox_event`。其现件顺序如实记录：先 `session.get` 缺失返回 404；传不符 `project_id` 的跨项目访问返回 404；未传 `project_id` 时无权返回 403。Phase 3 新入口**不得沿用**该「先查对象后判权限」的现件顺序，须按 §5.3 先 `_precheck_actor_type` 后 `_require`。
  - `control_plane/intent.py` 已具备确定性 `classify_intent`（discussion/query/command/clarification/invalid）与 `submit_intent`（仅 `command` 进入创建；其余返回 `not_task`/`clarification_required`）。
  - `control_plane/api.py` 已有 `POST /projects/{project_id}/router/messages` 与 `GET /router/inbox/{event_id}` 路由。
- **严禁触碰**：`migrations/001`–`018`、`BASELINE_MANIFEST.json`、`docs/progress/PROJECT_STATE.md`、既有 Phase 1/2 契约、`Plan/` 原件、任何代码与测试。

### 0.5 与 Phase 2 的平滑演进交接

Phase 2 的 `router_inbox` 是 Phase 3 事件体系的**唯一事件主键与基础字段来源**。Phase 3 只允许在其上叠加 Thread、Subscription、持久投递、Reference Graph 与异步工具调用等**旁表**，**不得重命名、重建或复制 `event_id` 主键**，不得建设第二套消息系统。Phase 2 的入队/领取/授权/完成语义保持兼容；Phase 3 新增路由与投递必须复用同一 `event_id`、`scope_key`、`seq_id`、`fencing_token` 语义。

Phase 2（P2-S1..S5）收口报告及审查留档的既有非阻断 P2 索引，**不并入**本 Phase 3 契约修改范围。

---

## 1. 统一事件 Envelope、Reference Graph 与单份纯追加迁移草案（`019`）

### 1.1 统一事件 Envelope（复用 `router_inbox`，冻结）

**强约束（`ADR-08_FINAL` §2.4）**：`router_inbox` 与 Phase 3 事件体系必须复用/共享 `event_id` 主键与基础字段，**绝不建设第二套消息系统**。Phase 3 的「事件 Envelope」即为 `router_inbox` 行本身，不新建 `events` 主表。

| Envelope 维度 | 承载字段（`router_inbox`，复用） | Phase 3 语义 |
| --- | --- | --- |
| 事件身份 | `event_id` | 全局唯一，跨入队/投递/引用/工具结果恒等 |
| 事件类型 | `event_type` | 意图/控制/回奏/结果/工具结果/取消等，不因合批改写 |
| 到达顺序 | `(scope_key, seq_id)` | 作用域内严格升序；Phase 3 不得另设第二套序号 |
| 发送者 | `sender_actor_id` | 单条事件发送者；禁止因合批被覆盖 |
| 权限来源 | `permission_source` | 执行时按此独立鉴权，禁止借同批他人权限 |
| 作用域 | `project_id` / `scope_key` / `visibility_scope` / `conversation_ref` | 项目与可见性边界；Phase 3 Thread 必须同项目、同可见性 |
| 关联任务 | `task_id` | 可空；用于事件与任务投影，不得跨项目 |
| 引用关系 | `reference_refs_json` | 小引用集合；Phase 3 以 `event_references` 结构化展开 |
| 载荷身份 | `payload_ref` / `payload_sha256` | 正文外部引用与 64 位小写十六进制摘要 |
| 生命周期 | `status` / `claim_*` / `lease_expires_at` / `fencing_token` | Phase 3 投递复用 fencing 与租约语义 |
| 幂等 | `idempotency_key` | 与 `scope_key` 组合去重 |

硬规则：

1. Phase 3 需要的事件元数据（Thread 归属、因果、相关、投递）一律通过 `019` 旁表引用既有 `event_id`，**不得**在 `router_inbox` 上新增重复身份字段，也**禁止旁表复制事件主身份/排序/载荷字段**（`seq_id`/`sender_actor_id`/`permission_source`/`event_type`/`payload_ref`/`payload_sha256`）。`event_thread_events` 与 `event_subscriptions` 中的 `project_id`/`visibility_scope` 仅是同作用域约束与索引所需的**不可变校验副本**，不构成第二份事件身份。
2. 事件正文仍只经 `payload_ref` + `payload_sha256` 引用；旁表只存关系与小型元数据，不存大对象。
3. 事件校验以既有 `router_scope_invalid`(422) / `router_payload_ref_invalid`(422) 为基线；Phase 3 不弱化。

### 1.2 `019_phase3_event_communication.sql` 候选纯追加表清单

`019` 只**新增**以下表、索引与触发器；不改写 `001`–`018` 任何对象。全部外键沿用 `ON DELETE RESTRICT` 风格，`PRAGMA foreign_keys=1` 由迁移框架统一。

**1.2.1 `event_threads`（环境事件流，冻结语义）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `thread_id` | TEXT PRIMARY KEY | Thread 身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `visibility_scope` | TEXT NOT NULL CHECK(visibility_scope IN ('project_internal','channel_public','personal_private','restricted_test')) | 可见性边界 |
| `thread_kind` | TEXT NOT NULL CHECK(IN ('environment','channel','conversation')) | 事件流来源语义；**不等于** Session/Task |
| `thread_key` | TEXT NOT NULL | 项目内稳定键 |
| `created_at` | TEXT NOT NULL | 创建时间 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, thread_key)`。Thread 是**环境事件流**载体，严格区别于 Session（对话轮转上下文）、Task（工作项）与群聊窗口（GUI 频道展示）；三者不得互相冒充。

**1.2.2 `event_thread_events`（事件 ↔ Thread 关联）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `event_id` | TEXT NOT NULL REFERENCES router_inbox(event_id) | 复用统一事件主键 |
| `thread_id` | TEXT NOT NULL REFERENCES event_threads(thread_id) | 所属 Thread |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 冗余以便鉴权/索引 |
| `visibility_scope` | TEXT NOT NULL CHECK(visibility_scope IN ('project_internal','channel_public','personal_private','restricted_test')) | 冗余校验副本，必须与 Thread 一致 |
| `linked_at` | TEXT NOT NULL | 关联时间 |

主键：`PRIMARY KEY(event_id, thread_id)`。校验：遵循 §5.3 统一铁律——调用方无权访问另一项目时按单对象定位先返回 `404`（不泄露存在性）、零落库；仅当调用方有权访问两端（或同项目内）但 `event_id` 与 `thread_id` 的 `project_id`/`visibility_scope` 不一致时返回 `thread_event_scope_violation`(422)，零落库。

**1.2.3 `event_subscriptions`（Worker ↔ Thread 多对多）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `subscription_id` | TEXT PRIMARY KEY | 订阅身份 |
| `thread_id` | TEXT NOT NULL REFERENCES event_threads(thread_id) | 订阅目标 Thread |
| `subscriber_actor_id` | TEXT NOT NULL REFERENCES agent_identities(id) | 订阅者身份（Worker/Agent） |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `visibility_scope` | TEXT NOT NULL CHECK(visibility_scope IN ('project_internal','channel_public','personal_private','restricted_test')) | 必须与 Thread 一致（不可变校验副本） |
| `mandate_id` | TEXT REFERENCES task_mandates(id) | 建立时授权引用（**不授予权限**） |
| `status` | TEXT NOT NULL DEFAULT 'active' CHECK(IN ('active','paused','revoked')) | 订阅态 |
| `created_by` | TEXT NOT NULL REFERENCES agent_identities(id) | 建立者 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(thread_id, subscriber_actor_id)`。**订阅不授予任何权限**：订阅者仍按自身 RBAC/Mandate/可见性独立鉴权。跨项目/无权访问目标项目按 §5.3 统一返回 `404`；有权 Thread 但订阅者无资格或超 Mandate `event_subscription_forbidden`(403)；均零落库。

**1.2.4 `event_deliveries`（持久投递）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `delivery_id` | TEXT PRIMARY KEY | 投递身份 |
| `event_id` | TEXT NOT NULL REFERENCES router_inbox(event_id) | 复用统一事件主键 |
| `subscription_id` | TEXT NOT NULL REFERENCES event_subscriptions(subscription_id) | 目标订阅 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `status` | TEXT NOT NULL DEFAULT 'pending' CHECK(IN ('pending','waiting','delivered','acked','declined','failed','blocked','dead_letter')) | 投递态（8 态） |
| `attempt_count` | INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0) | 至少一次重试计数 |
| `idempotency_key` | TEXT NOT NULL | 与订阅/事件组合去重 |
| `claim_owner` | TEXT REFERENCES agent_identities(id) | 当前领取者身份（同 `router_inbox` 领取语义） |
| `claim_at` | TEXT | 本次领取时间 |
| `lease_expires_at` | TEXT | 投递租约；过期可崩溃重领 |
| `next_retry_at` | TEXT | 下次退避重试时间（可调参数） |
| `fencing_token` | INTEGER NOT NULL DEFAULT 0 CHECK(fencing_token >= 0) | 每次领取递增 |
| `last_error_code` | TEXT | 最近确定性错误码 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(subscription_id, event_id)`（至多一条物化投递记录；「至少一次」由 `attempt_count` 与重试实现，业务效果由 `(event_id, subscriber_actor_id)` 幂等）。索引：`idx_event_deliveries_claim(status, lease_expires_at, project_id)`、`idx_event_deliveries_event(event_id)`。

状态机（冻结）：`pending` → `delivered` → `acked`（正常终态）；`pending`/`delivered` → `failed` → `dead_letter`（重试耗尽终态）；`pending` → `waiting`（无合适执行环境挂起，环境恢复回 `pending`，不误计已执行）；`pending`/`delivered` → `declined`（Worker 退回不适用事件，**回流 Router**，不产生消费副作用）；`pending`/`delivered` → `blocked`（无权限/预算不可用等明确受阻，**不无限重试**，外部解除后回 `pending` 或转 `dead_letter`）。已终态行（`acked`/`declined`/`dead_letter`）**不可复活**：`declined` 回流 Router 后若分派至**另一条不同订阅**（不同 `subscription_id`），自然产生该新订阅的 `delivery_id`；同一订阅者（同 `subscription_id`）的再次业务投递必须使用**新的 `router_inbox.event_id`**，不得复用旧 `event_id` 复活已终态投递。

**1.2.5 `event_references`（Reference Graph 边）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `ref_id` | TEXT PRIMARY KEY | 边身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域（强制同项目） |
| `source_event_id` | TEXT REFERENCES router_inbox(event_id) | 源事件（证据/对象边可为空） |
| `source_object_type` | TEXT NOT NULL CHECK(见 §1.4) | 源对象类型 |
| `source_object_id` | TEXT NOT NULL | 源对象 ID |
| `target_object_type` | TEXT NOT NULL CHECK(见 §1.4) | 目标对象类型 |
| `target_object_id` | TEXT NOT NULL | 目标对象 ID |
| `relation` | TEXT NOT NULL CHECK(IN ('causal','reply','evidence','thread','task','async_tool','correlation')) | 关系 |
| `created_at` | TEXT NOT NULL | 创建时间 |

唯一：`UNIQUE(project_id, source_object_type, source_object_id, target_object_type, target_object_id, relation)`（对象 ID 边界按项目隔离；不假定跨项目对象 ID 全局唯一）。索引：`idx_event_references_source(source_object_type, source_object_id, created_at)`、`idx_event_references_target(target_object_type, target_object_id, created_at)`。边为 **append-only**：`BEFORE UPDATE` 禁止改边身份、`BEFORE DELETE` 一律拒绝（详见 §1.3）。

**1.2.6 `async_tool_calls`（异步工具调用）**

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `call_id` | TEXT PRIMARY KEY | 调用身份 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `event_id` | TEXT NOT NULL REFERENCES router_inbox(event_id) | 触发事件（复用统一主键） |
| `task_id` | TEXT REFERENCES tasks(id) | 关联任务，可空 |
| `agent_instance_id` | TEXT REFERENCES agent_instances(id) | 发起实例，可空 |
| `session_id` | TEXT REFERENCES agent_sessions(id) | 发起会话，可空 |
| `tool_name` | TEXT NOT NULL | 工具名 |
| `status` | TEXT NOT NULL DEFAULT 'pending' CHECK(IN ('pending','running','completed','cancelled','failed')) | 调用态 |
| `request_ref` / `request_sha256` | TEXT NOT NULL | 请求引用；`request_sha256` 非空且为 64 位小写十六进制摘要（与 `018` 摘要约束一致） |
| `result_ref` / `result_sha256` | TEXT | 结果引用与摘要；完成后 `result_sha256` 非空且为 64 位小写十六进制 |
| `cancel_requested_at` | TEXT | 取消受理时间 |
| `fencing_token` | INTEGER NOT NULL DEFAULT 1 CHECK(fencing_token >= 1) | 结果写回 fencing；发起初始化为 1，取消受理或超时收口递增 |
| `idempotency_key` | TEXT NOT NULL | 项目内去重 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1) | 乐观并发 |

唯一：`UNIQUE(project_id, idempotency_key)`。索引：`idx_async_tool_calls_event(event_id)`、`idx_async_tool_calls_status(status, project_id)`。

Fencing 语义：`start_async_tool_call` 初始化 `fencing_token=1`；每次取消受理或超时收口时递增 `fencing_token` 并使旧值失效；`complete_async_tool_call` 写回必须精确匹配当前 `fencing_token`，且调用态不得为 `cancelled`/`completed`/`failed`，否则 `async_tool_result_stale`(409) / `async_tool_cancelled`(409)，零写入。

事件复用：`tool.result` 与 `tool.cancelled` 各**新插入一条 `router_inbox` 行**（各自拥有新 `event_id`，沿用同一 `router_inbox` 事件表），通过 `event_references(relation='async_tool')` 连接 `call_id` 与原触发事件 `event_id`；**严禁 `UPDATE` 原触发行的 `event_type` 或覆写原触发事件**，不为工具结果单独建事件表。

### 1.3 索引与不可变触发器（纳入 `TR-P3-MIGRATION-ASSERTIONS-001`）

- **唯一约束/索引（与 §1.2 全部唯一约束 1:1 具名）**：`uq_event_threads_project_key`（`UNIQUE(project_id, thread_key)`）、`uq_event_subscriptions_thread_actor`（`UNIQUE(thread_id, subscriber_actor_id)`）、`uq_event_deliveries_subscription_event`（`UNIQUE(subscription_id, event_id)`）、`uq_event_references_edge`（`UNIQUE(project_id, source_object_type, source_object_id, target_object_type, target_object_id, relation)`）、`uq_async_tool_calls_project_idem`（`UNIQUE(project_id, idempotency_key)`）。
- **查询索引**：`idx_event_deliveries_claim(status, lease_expires_at, project_id)`、`idx_event_deliveries_event(event_id)`、`idx_event_references_source(source_object_type, source_object_id, created_at)`、`idx_event_references_target(target_object_type, target_object_id, created_at)`、`idx_async_tool_calls_event(event_id)`、`idx_async_tool_calls_status(status, project_id)`。
- **不可变触发器（BEFORE UPDATE 身份列）**：
  - `event_threads`：`thread_id`/`project_id`/`thread_key`/`created_at` 不可变。
  - `event_thread_events`：`event_id`/`thread_id`/`project_id`/`visibility_scope`/`linked_at` 及其余全列不可变（关联建立后不可改绑）。
  - `event_subscriptions`：`subscription_id`/`thread_id`/`subscriber_actor_id`/`project_id`/`visibility_scope`/`created_by`/`created_at` 不可变。
  - `event_deliveries`：`delivery_id`/`event_id`/`subscription_id`/`project_id`/`created_at` 不可变。
  - `async_tool_calls`：`call_id`/`event_id`/`project_id`/`created_at` 不可变。
- **append-only 触发器（`event_references`）**：
  - `BEFORE UPDATE`：`ref_id`/`project_id`/`source_event_id`/`source_object_type`/`source_object_id`/`target_object_type`/`target_object_id`/`relation`/`created_at` 全部不可变，任何 UPDATE 拒绝。
  - `BEFORE DELETE`：一律拒绝（禁止删除边，append-only）。
- **迁移断言（签署后写入）**：迁移数量 18→19；`001`–`018` 校验和零变化；上述表/索引/触发器存在；`PRAGMA foreign_keys=1`；`PRAGMA integrity_check` 为 `ok`。

### 1.4 Reference Graph 对象 ID 关联契约（冻结）

允许的 `object_type`（源/目标同枚举）：

```text
event | thread | task | revision | agent_instance | agent_session
| async_tool | delivery | evidence | audit | git_delivery
```

11 类 `object_type` 的精确主键（`001`–`018` / `019`）：

| `object_type` | 精确主键来源 |
| --- | --- |
| `event` | `router_inbox.event_id`（**非** `task_events.event_id`） |
| `thread` | `event_threads.thread_id`（`019`） |
| `task` | `tasks.id` |
| `revision` | `task_revisions.id` |
| `agent_instance` | `agent_instances.id` |
| `agent_session` | `agent_sessions.id` |
| `async_tool` | `async_tool_calls.call_id`（`019`） |
| `delivery` | `event_deliveries.delivery_id`（`019`） |
| `audit` | `audit_events.audit_id` |
| `git_delivery` | `git_deliveries.id` |
| `evidence` | `sha256:<64 位小写十六进制>`（`001`–`018` 无独立 `evidence` 表，以内容摘要标识） |

身份列口径：`event_subscriptions.subscriber_actor_id` 与 `event_deliveries.claim_owner` 均指 `agent_identities.id`，**非** `workers.id`。

硬规则：

1. **同项目（遵循 §5.3 统一铁律）**：边两端对象必须属于同一 `project_id`；调用方无权访问目标项目时先 `404`（不泄露存在性）、零落库；仅当调用方有权访问两端但跨项目写边时返回 `event_reference_scope_violation`(422)，零落库。
2. **因果可追溯**：`relation='causal'` 时沿源→目标方向可回溯；禁止自环与成环（`event_reference_cycle`(422)）。
3. **权限返回口径（遵循 §5.3 统一铁律，锁定）**：角色无权先 `403`（零读取）；有权角色按单对象 ID 定位不存在或归属另一项目统一 `404`；有权访问两端但跨项目写边 `event_reference_scope_violation`(422)；无权访问另一项目仍先 `404`。读取一律按 `project_id` 与 `visibility_scope` 过滤。
4. **不建行为审批链**：Reference Graph 只承载关联与追溯，不新增审批、状态机或派单权限；任何审批与门禁仍由既有权威模块裁决。
5. **证据引用**：`relation='evidence'` 可引用 `evidence`/`audit`/`git_delivery` 对象的摘要；不得以引用代替真实证据哈希。

### 1.5 迁移纪律

- `019` 只能由 **P3-S1** 引入；P3-S2..S4 零新增 `.sql`。
- 落盘前必须签署 `TR-P3-MIGRATION-ASSERTIONS-001`；未签署前可先实现模型/服务/路由与测试，但不得写入 `019`。
- 契约审查通过前，所有 Phase 3 能力维持 `[需开发]`。

---

## 2. Trigger Fast/Slow 路径与防误派

### 2.1 确定性 fast path（复用 `control_plane/intent.py`，冻结）

- 自然语言入口统一复用 `classify_intent(text)` 的确定性规则；其结果 `IntentDecision.kind ∈ {command, query, discussion, clarification, invalid}` 为路由首要依据。
- `submit_intent` 现有语义保持：仅 `kind='command'` 进入任务创建；`query` 走只读；`discussion`/`not_task` 返回不派发；`clarification` 返回澄清请求；`invalid` 返回 422。
- fast path 不调用模型、不依赖网络、不引入非确定性分支。

### 2.2 可替换 slow path（仅语义歧义，冻结）

- 仅当 fast path 返回 `clarification`（含歧义/混合意图/无法确定性归类）且策略允许时，才可走可替换的 `LLM / Model Client` slow path（Phase 1 `ModelClientProtocol` 静态装配）。
- slow path **只产出候选** `(kind, params, confidence, reason_code)`，不直接落状态、不直接派单、不直接写账本。
- 候选必须回到与 fast path **完全相同的**鉴权、幂等、状态校验与服务入口；slow path 失败/超时/不可用 → 回落 `clarification_required`，不得猜测补全。
- slow path 不得裁决权限冲突、越权请求或状态覆盖。

### 2.3 防误派硬规则（冻结）

1. **普通讨论绝不自动等同正式指令**：`discussion` / `not_task` / 无显式命令标记的文本一律不创建任务、不派发、不预留预算。
2. **不把疑问当命令**：`query` 只读；不因语义近似而转创建。
3. **歧义挂起**：存在歧义时返回 `clarification_required`，由人类澄清，不由模型自行决定。
4. **无隐含提权**：任何 slow path 或事件路由不得扩大 Task Mandate、工具、路径、预算、项目权限或审批权限。
5. **可追溯**：误派防护的判定与拒绝写入 `audit_events`（复用既有审计），不复用事件表伪造人类来源。

### 2.4 主动事件执行的归属与安全兜底（PRD §4.1 & `ADR-08_FINAL` §3.6，冻结）

- Agent 可基于已授权环境事件主动立案；人类发起绑定发起人，关联子任务/Bug 可继承已有主责，Agent 独立发现的任务允许 `current_owner_id` 暂时为空，人类可随时自然接手。
- **无人类主责时的硬约束**：Task Mandate 严格受限于项目级预授权自主策略（Project Autonomous Policy），默认仅限只读诊断、巡检与低风险修复；严禁自动触发高风险变更或绕过既定审批。
- **不新增「推测任务」类型、专项预算或优先级制度**；不新增常驻审批 Agent。阻塞、预算告警或需人工决策时统一推送至项目团队群聊 / 待认领队列；超时自动挂起并安全停止，释放可回收执行槽与未消耗预算；已消耗正常结算，未知消耗继续保守占用直至可靠对账。
- 事件触发只负责「唤醒与路由」，实际执行仍受 Phase 1/2 的六因子准入、Mandate、原子预算、Lease/Fencing 约束。

---

## 3. Thread、Subscription 与 Pass-through 确定性路由

### 3.1 Thread（环境事件流，冻结）

- Thread 是**环境事件流**的逻辑载体，用于归集某一环境/主题下的事件；**严格区别于** Session（对话轮转上下文）、Task（工作项）与群聊窗口（GUI 频道展示）。三者不得互相冒充或复用同一身份。
- Thread 必须绑定单一 `project_id` 与单一 `visibility_scope`；事件只能关联同项目、同可见性的 Thread。
- Thread 不持有执行权限、不持有预算、不构成任务；仅用于事件归类与订阅路由。

### 3.2 Subscription（Worker ↔ Thread 多对多，冻结）

- 订阅由 **Router 初次分派**建立；Worker 仅在**有效授权与 Mandate 范围内**可增删订阅或退回（unsubscribe/decline）。
- 同一 `(thread_id, subscriber_actor_id)` 至多一条有效订阅；重复建立幂等回放。
- **订阅不授予权限**：订阅者接收事件后仍按其自身 RBAC/Mandate/可见性独立鉴权；订阅不得作为越权访问的依据。
- 跨项目订阅按 §5.3 统一铁律：调用方无权访问目标项目 → `404`（不区分缺失与跨项目）；调用方有权访问本项目 Thread 但 `subscriber_actor_id` 无本项目成员资格或超出 `mandate_id` → `event_subscription_forbidden`(403)；均零落库。
- 订阅状态 `active` / `paused` / `revoked`；`revoked` 后不得再直投，新事件回流 Router。

### 3.3 Pass-through 确定性直投（冻结）

- 当事件满足「匹配有效订阅 + 订阅者当前授权有效 + 可见性匹配」时，可 **Pass-through 直投**，不再经 Router 重复推理。
- Pass-through 只做确定性匹配与鉴权，不做语义再解释；不得借直投绕过 Mandate、预算或审计。
- 未匹配、订阅已撤销/暂停、订阅者鉴权失败或被退回的事件 → **回流 Router**（`route_event` 返回 `route_outcome="fallback_to_router"`，冻结枚举 `pass_through` / `fallback_to_router`），由 Router 按 §2 处理；不创建 `event_deliveries` 行，不丢失事件身份与顺序。
- 直投目标必须与事件同 `project_id` 与兼容 `visibility_scope`；遵循 §5.3：调用方无权访问目标项目先 `404`（不泄露存在性）、零落库；仅当调用方有权访问两端但作用域不匹配时返回 `event_pass_through_scope_violation`(422)。

### 3.4 路由裁决顺序（冻结）

1. 先按 §5.3 顺序校验：`_precheck_actor_type` 角色无权先 `403`（零读取）；通过后单对象缺失或无权跨项目统一 `404`（不泄露存在性），零副作用。
2. 再按 `(event_id)` 幂等回放（重复入队/重复直投返回首次快照）。
3. 再匹配订阅与可见性；命中且授权有效 → Pass-through 直投；否则回流 Router。
4. 仅无法依规则解决的人类目标分歧才挂起澄清；**严禁 LLM 自行裁决权限冲突或状态覆盖**。

---

## 4. 持久投递、幂等消费、背压、异步工具与动态唤醒

### 4.1 至少一次投递 + 幂等消费 + Fencing / 版本校验（冻结）

- 投递语义为**至少一次**；消费者必须以 `(event_id, subscriber_actor_id)` 幂等（对应 `UNIQUE(subscription_id, event_id)`）；同一对键至多一条物化投递行，重复投递或不同 `idempotency_key` 均不得产生第二次业务副作用。
- 每次投递领取递增 `fencing_token`；旧 fencing 写回 → `event_delivery_stale_fencing`(409)，其结果不得进入账本或下游。
- 乱序/旧版本事件：按 `(scope_key, seq_id)` 与投递版本校验；旧版本 `event_delivery_stale_version`(409) 拒绝，不覆盖新状态。
- 取消后的迟到结果（`tool.result`/业务写回）：一律拒绝，零有效写入。

### 4.2 失败重试、死信与明确受阻（冻结）

- 失败按确定性退避重试；重试次数与间隔为**可调参数**（非冻结），但行为确定、可审计。
- 重试耗尽 → `status='dead_letter'` 且 `last_error_code` 必填，并在 `audit_events` 留痕；不得静默丢弃。
- 明确受阻（无权限、无合格执行环境、预算不可用）不进入无限重试，直接标记受阻/死信并回流 Router。

### 4.3 有界背压（冻结语义，参数可调）

- 背压作用于「作用域级」与「订阅级」，以有界队列/水位实现；超限 → `event_backpressure_exceeded`(429)，不丢弃已确认事实，不伪造成功。
- 背压阈值、批大小、领取租约时长均为可调参数；默认值可与 Phase 2 Router 一致（领取租约默认 60 秒、单批上限默认 10），但契约不冻结具体数值。
- 背压解除后按 `(scope_key, seq_id)` 顺序恢复投递；重启不改变已确认事件顺序。

### 4.4 长工具调用异步化（冻结）

- 长工具调用异步化：发起后立即返回 `call_id` 与 `pending/running` 状态，等待期间 Agent 可接收新事件。
- 结果通过 `tool.result` 事件投递；取消通过 `tool.cancelled` 事件投递；短调用可同步完成，但仍须落 `async_tool_calls` 身份与结果摘要。
- **取消优先**：取消受理后撤销执行资格，迟到结果 `event_delivery_stale_fencing`(409)/`async_tool_result_stale`(409) 拒绝，零写入；不可撤销外部副作用如实记录。
- 结果写回前复核 `call_id`/`fencing_token`/`version`/Mandate 仍有效。

### 4.5 动态唤醒与恢复（冻结）

- 兼容实例动态唤醒/恢复：无合适执行环境时持久化 `event_deliveries.status='waiting'`（不丢事件、不误计已执行；`async_tool_calls.status` 不承载挂起态）。
- Router/Worker 重启或断线后，从持久化事件、投递、订阅与工具调用恢复；未确认投递可重领，已确认不重复副作用。
- 恢复过程不得产生第二套正式状态；旧租约/旧 fencing 失效后方可由新实例写回。

---

## 5. 服务/HTTP 最小入口、错误码、切片规划与 TDD 验收矩阵

### 5.1 服务入口（冻结接口语义，`[需开发]`）

| 服务方法（候选签名） | 语义 |
| --- | --- |
| `create_event_thread(actor, project_id, *, thread_key, thread_kind, visibility_scope, idempotency_key)` | 创建环境事件流 |
| `link_event_thread(actor, event_id, thread_id, *, idempotency_key)` | 事件关联 Thread（同项目校验） |
| `subscribe_thread(actor, thread_id, *, subscriber_actor_id, mandate_id=None, idempotency_key)` | 建立订阅（不授予权限） |
| `unsubscribe_thread(actor, subscription_id, *, reason, idempotency_key)` | 撤销/暂停订阅 |
| `route_event(actor, event_id, *, idempotency_key)` | 确定性路由：Pass-through 或回流 |
| `claim_event_deliveries(actor, *, subscription_id, max_batch, lease_seconds)` | 领取投递（fencing 递增） |
| `ack_event_delivery(actor, delivery_id, *, fencing_token, idempotency_key)` | 确认消费（幂等） |
| `fail_event_delivery(actor, delivery_id, *, fencing_token, error_code, retryable)` | 失败/死信推进 |
| `start_async_tool_call(actor, event_id, *, tool_name, request_ref, request_sha256, task_id=None, idempotency_key)` | 异步工具发起 |
| `complete_async_tool_call(actor, call_id, *, fencing_token, result_ref, result_sha256, idempotency_key)` | 结果写回 |
| `cancel_async_tool_call(actor, call_id, *, reason, idempotency_key)` | 取消（优先） |
| `decline_event_delivery(actor, delivery_id, *, fencing_token, reason, idempotency_key)` | Worker 退回不适用事件（`declined`，回流 Router；须为当前 `claim_owner`） |
| `create_event_reference(actor, project_id, *, source_object_type, source_object_id, target_object_type, target_object_id, relation, idempotency_key)` | 建 Reference Graph 边（同项目） |
| `list_event_references(actor, project_id, *, object_type=None, object_id=None, relation=None)` | 只读查询引用图（权限过滤） |
| `get_event_thread(actor, thread_id)` | 只读查询 Thread |
| `get_async_tool_call(actor, call_id)` | 只读查询异步工具调用 |

复用既有：`enqueue_router_event` / `claim_router_inbox` / `authorize_router_batch` / `complete_router_event` / `get_router_inbox_event`（Phase 2 冻结，不重命名）。

### 5.2 最小 HTTP 路由（`[需开发]`）

沿用 `/api/v1` 前缀、既有鉴权头与 `Idempotency-Key`；错误包沿用统一结构。

| 方法 | 路径 | 服务入口 | 关键入参 |
| --- | --- | --- | --- |
| POST | `/projects/{project_id}/threads` | `create_event_thread` | `thread_key`, `thread_kind`, `visibility_scope` |
| POST | `/threads/{thread_id}/events` | `link_event_thread` | `event_id` |
| POST | `/threads/{thread_id}/subscriptions` | `subscribe_thread` | `subscriber_actor_id`, `mandate_id?` |
| DELETE | `/threads/{thread_id}/subscriptions/{subscription_id}` | `unsubscribe_thread` | `reason` |
| POST | `/projects/{project_id}/router/messages` | 既有 `enqueue_router_event`（Phase 2，不重命名） | 既有 + 可选 `thread_id` |
| POST | `/events/{event_id}/route` | `route_event` | — |
| POST | `/subscriptions/{subscription_id}/deliveries/claim` | `claim_event_deliveries` | `max_batch`, `lease_seconds` |
| POST | `/deliveries/{delivery_id}/ack` | `ack_event_delivery` | `fencing_token` |
| POST | `/deliveries/{delivery_id}/fail` | `fail_event_delivery` | `fencing_token`, `error_code`, `retryable` |
| POST | `/events/{event_id}/async-tools` | `start_async_tool_call` | `tool_name`, `request_ref`, `request_sha256` |
| POST | `/async-tools/{call_id}/complete` | `complete_async_tool_call` | `fencing_token`, `result_ref`, `result_sha256` |
| POST | `/async-tools/{call_id}/cancel` | `cancel_async_tool_call` | `reason` |
| POST | `/deliveries/{delivery_id}/decline` | `decline_event_delivery` | `fencing_token`, `reason` |
| POST | `/projects/{project_id}/references` | `create_event_reference` | `source_*`、`target_*`、`relation` |
| GET | `/projects/{project_id}/references` | `list_event_references` | 可选对象/关系过滤查询参数 |
| GET | `/threads/{thread_id}` | `get_event_thread` | — |
| GET | `/async-tools/{call_id}` | `get_async_tool_call` | — |

`POST /projects/{project_id}/router/messages` 新增可选 `thread_id` 必须 **100% 向后兼容** Phase 2：缺省 `thread_id=None` 时行为、状态机与响应结构零变化；仅显式传入时才追加 Thread 关联与路由，不得改变既有 Phase 2 调用语义。

### 5.3 统一先 `_precheck_actor_type` 后 `_require`（冻结）

- 所有 Phase 3 新服务入口在读取任何资源/对象前，先调用既有 `self._precheck_actor_type(actor, action)`；随后才允许 `_require` 读取对象。
- 目的：防止 WORKER 等受限身份对**不存在的** `thread_id`/`subscription_id`/`call_id` 做存在性探测——越权先 `403`，不得先 `404` 泄露存在性。
- **跨项目/越权统一铁律（消除存在性探测，冻结）**：
  1. 先 `_precheck_actor_type(actor, action)`：角色 `actor_type` 无该动作权限即 `403`（零读取）。
  2. 通过角色预检后，**无论读或写路径**，按单对象 ID 定位不存在或归属另一项目（调用方无权访问目标项目）的对象，**统一 `404`**，不区分缺失与跨项目。
  3. 调用方有权访问本项目 Thread，但 `subscriber_actor_id` 无本项目成员资格或超出 `mandate_id` → `event_subscription_forbidden`(403)。
  4. 调用方有权访问两端（或同上下文显式跨作用域绑定，如事件与 Thread 跨项目/跨可见性、Reference Graph 跨项目写边、Pass-through 跨项目直投）→ `422`；若调用方无权访问另一项目，仍先 `404`。
- 顺序固定：**身份预检（403）→ 项目/对象存在性与归属（404，跨项目同 404）→ 幂等回放 → 状态/版本校验（409/422）→ 写事务**。
- 失败拒绝写入 `audit_events`；不得以慢路径模型输出替代鉴权。

**Phase 3 新增 `ACTION_ROLES` 映射（冻结）**：以下 `action` 键接入既有 `ACTION_ROLES`；`_precheck_actor_type` 先按此判 `actor_type`，不在允许集合即 `403`（且先于任何对象存在性检查）。

| 服务入口 | `action` 键 | 允许 `actor_type` |
| --- | --- | --- |
| `create_event_thread` | `event.thread.create` | SUPREME / DEVELOPER / AGENT |
| `link_event_thread` | `event.thread.link` | SUPREME / DEVELOPER / AGENT |
| `get_event_thread` | `event.thread.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER（按项目与可见性过滤） |
| `subscribe_thread` | `event.subscription.create` | SUPREME / DEVELOPER / AGENT / WORKER |
| `unsubscribe_thread` | `event.subscription.manage` | SUPREME / DEVELOPER / AGENT / WORKER（WORKER 限自身订阅） |
| `route_event` | `event.route` | SUPREME / DEVELOPER / AGENT |
| `claim_event_deliveries` | `event.delivery.claim` | SUPREME / DEVELOPER / AGENT / WORKER |
| `ack_event_delivery` | `event.delivery.ack` | SUPREME / DEVELOPER / AGENT / WORKER（须为 `claim_owner` 或持有效 fencing） |
| `fail_event_delivery` | `event.delivery.fail` | SUPREME / DEVELOPER / AGENT / WORKER（同上） |
| `decline_event_delivery` | `event.delivery.decline` | SUPREME / DEVELOPER / AGENT / WORKER（须为当前 `claim_owner` 且持匹配 `fencing_token`） |
| `start_async_tool_call` | `event.async.start` | SUPREME / DEVELOPER / AGENT |
| `complete_async_tool_call` | `event.async.complete` | SUPREME / DEVELOPER / AGENT |
| `cancel_async_tool_call` | `event.async.cancel` | SUPREME / DEVELOPER / AGENT / TESTER |
| `get_async_tool_call` | `event.async.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER |
| `create_event_reference` | `event.reference.create` | SUPREME / DEVELOPER / AGENT |
| `list_event_references` | `event.reference.read` | SUPREME / DEVELOPER / AGENT / WORKER / TESTER |

约束：上表只声明 `actor_type` 准入，实际仍须叠加项目成员资格、Task Mandate、可见性与 `_require` 对象归属校验；`WORKER`/`TESTER` 不得创建 Thread、订阅他人 Thread、路由事件、发起或完成异步工具，越权统一 `403`。`SUPREME` 非越权豁免，仍受可见性与跨项目边界约束。

### 5.4 错误码与状态码（`[需开发]`，复用优先）

| 错误码 | HTTP | 触发条件 |
| --- | --- | --- |
| `thread_scope_invalid` | 422 | Thread 的 `project_id`/`visibility_scope`/`thread_kind` 非法 |
| `thread_key_conflict` | 409 | 同项目 `thread_key` 重复 |
| `thread_event_scope_violation` | 422 | 调用方有权访问两端（无权访问另一项目时先 `404`）的事件与 Thread 跨项目/跨可见性关联，零落库 |
| `event_subscription_forbidden` | 403 | 调用方有权访问 Thread 但订阅者无本项目成员资格或超出 Mandate |
| `event_subscription_not_found` | 404 | 订阅不存在；跨项目/无权访问目标项目亦统一 404（不泄露存在性） |
| `event_pass_through_scope_violation` | 422 | 调用方有权访问两端（无权访问另一项目时先 `404`）但直投目标与事件作用域不匹配 |
| `event_delivery_stale_fencing` | 409 | 旧 `fencing_token` 写回 |
| `event_delivery_stale_version` | 409 | 旧版本/乱序写回 |
| `event_delivery_lease_conflict` | 409 | 并发领取落败 |
| `event_backpressure_exceeded` | 429 | 作用域/订阅级队列超水位 |
| `event_reference_scope_violation` | 422 | 调用方有权访问两端（无权访问另一项目时先 `404`）但 Reference Graph 跨项目写边 |
| `event_reference_cycle` | 422 | 因果自环/成环 |
| `async_tool_not_found` | 404 | 工具调用不存在（含跨项目） |
| `async_tool_result_stale` | 409 | 旧 fencing/旧版本结果写回 |
| `async_tool_cancelled` | 409 | 已取消后的非法推进 |
| `forbidden` / `not_found` | 403 / 404 | 复用既有身份/对象拒绝 |
| `validation_error` | 422 | 入参非法（复用） |

死信/受阻不作为错误码返回，而是 `status='dead_letter'`/`blocked` 与 `last_error_code` 状态；查询可读。

### 5.5 切片规划（P3-S1..S4，冻结）

| 切片 | 主题 | 主要交付 | 依赖 | 迁移 |
| --- | --- | --- | --- | --- |
| P3-S1（P3-ENV） | 统一事件 Envelope + Thread/Subscription/Reference Graph 基础 | `019` 迁移 + 模型 + Thread/订阅/引用服务与路由 + 测试 | Phase 2 `018`/`router_runtime.py`；Phase 1 RBAC/Mandate | **仅本切片引入 `019`**（先签 `TR-P3-MIGRATION-ASSERTIONS-001`） |
| P3-S2（P3-ROUTE） | Trigger fast/slow + Pass-through + 回流 + 防误派 | 路由服务与 HTTP + fast/slow 编排 + 未匹配回流 + 测试 | P3-S1 | 零新增 `.sql` |
| P3-S3（P3-DELIV） | 持久投递、幂等消费、重试/死信、背压、动态唤醒 | 投递领取/确认/失败 + 背压 + 恢复 + 测试 | P3-S2 | 零新增 `.sql` |
| P3-S4（P3-ASYNC） | 异步工具调用 + 取消/结果 + 断线重启恢复 + E2E 收口 | `async_tool_calls` 服务/路由 + 取消 + 恢复 + TDD 验收矩阵 | P3-S1..S3 | 零新增 `.sql` |

纪律：每个切片先 TDD 红灯（可失败用例先行）再实现；切片完成须真实测试、静态必检与独立复核，不以模型自述或历史绿灯代替。`019` 未签署 `TR-P3-MIGRATION-ASSERTIONS-001` 前不得落盘。

### 5.6 用例编号与判定口径（冻结）

- Envelope/Thread/Subscription/Reference：`P3-ENV-POS-01..02` / `P3-ENV-NEG-01..04`（共 6 条）。
- Trigger/Pass-through/防误派：`P3-ROUTE-POS-01..03` / `P3-ROUTE-NEG-01..03`（共 6 条）。
- 投递/幂等/背压/恢复：`P3-DELIV-POS-01..02` / `P3-DELIV-NEG-01..04`（共 6 条）。
- 异步工具：`P3-ASYNC-POS-01..02` / `P3-ASYNC-NEG-01..03`（共 5 条）。
- 合计 **23 条**，与 §5.7 表格行严格 1:1。

判定：正向用例必须真实执行且断言账本/状态/证据一致；负向用例必须断言确定性错误码、零脏写/零越权；任一无真实运行证据即维持 `[需开发]`/`[待验证]`。

### 5.7 TDD 验收矩阵

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P3-ENV-POS-01 | 正向 | 创建 Thread，关联同项目事件，写 Reference Graph 边 | Thread/事件/边落库；引用双向可追溯；`event_id` 与 `router_inbox` 恒等 |
| P3-ENV-POS-02 | 正向 | 建立有效订阅后以低权限身份执行越权操作 | 订阅存在但不授予权限；越权仍 `403`，零状态变更 |
| P3-ENV-NEG-01 | 负向 | 事件与 Thread 跨项目/跨可见性关联（① 无权访问另一项目跨项目关联；② 有权访问两端或同项目内跨项目/跨可见性关联） | ① 无权访问另一项目先 `404`（不泄露存在性）、零落库；② 有权访问两端但跨项目/跨可见性返回 `thread_event_scope_violation`(422)、零落库 |
| P3-ENV-NEG-02 | 负向 | Reference Graph 自环/成环或非法 `object_type` | `event_reference_cycle`(422) / `validation_error`(422)，零落库 |
| P3-ENV-NEG-03 | 负向 | 无权 `actor_type` 探测不存在的 `thread_id`/`subscription_id`（P3-S1） | 身份预检先 `403`，不得先 `404` 泄露存在性，零读取 |
| P3-ENV-NEG-04 | 负向 | Reference Graph 跨项目写边，及无权/跨项目读取 | 无权 `actor_type` 先 `403`；无权访问另一项目跨项目写边亦先 `404`（不泄露存在性）、零落库；有权访问两端但跨项目写边 `event_reference_scope_violation`(422) 零落库；有权角色读跨项目/不存在统一 `404`，不泄露 |
| P3-ROUTE-POS-01 | 正向 | 已订阅且授权有效的匹配事件 | Pass-through 直投；Router 零二次推理；审计留痕 |
| P3-ROUTE-POS-02 | 正向 | 无匹配订阅的事件 | `route_event` 返回 `route_outcome="fallback_to_router"`（冻结枚举 `pass_through` / `fallback_to_router`）；不创建 `event_deliveries` 行；`router_inbox` 原 `event_id` 与 `(scope_key, seq_id)` 不变；写 `audit_events` 动作 `event.route.fallback` |
| P3-ROUTE-POS-03 | 正向 | 普通讨论/疑问文本（discussion/query） | 不创建任务、不派发、不预留预算；返回 `not_task`/只读 |
| P3-ROUTE-NEG-01 | 负向 | 跨项目订阅，及有权 Thread 上越权订阅 | 跨项目/无权访问目标项目 `404`；有权 Thread 但订阅者无资格或超 Mandate `event_subscription_forbidden`(403)，零落库 |
| P3-ROUTE-NEG-02 | 负向 | 订阅已 `revoked`/`paused` 后匹配 | 不直投，回流或拒绝，零越权投递 |
| P3-ROUTE-NEG-03 | 负向 | 歧义语义且 slow path 不可用/失败 | 回落 `clarification_required`，不误派、不猜测补全 |
| P3-DELIV-POS-01 | 正向 | 同一 `(subscription_id, event_id)` 重复领取/投递 | 至少一次投递下幂等消费；业务副作用零重复；fencing 递增；终态行不复活，同订阅再投递须新 `event_id` |
| P3-DELIV-POS-02 | 正向 | 乱序到达但按 `(scope_key, seq_id)` 恢复 | 顺序恢复；已确认事实不重复、不丢 |
| P3-DELIV-NEG-01 | 负向 | 作用域/订阅队列超水位 | `event_backpressure_exceeded`(429)，有界队列，不丢已确认事实 |
| P3-DELIV-NEG-02 | 负向 | 重试耗尽 | `dead_letter` + 非空 `last_error_code`，审计留痕，不静默丢弃 |
| P3-DELIV-NEG-03 | 负向 | 取消后迟到投递/旧 `fencing_token` 写回 | `event_delivery_stale_fencing`(409)，零写入 |
| P3-DELIV-NEG-04 | 负向 | Worker 退回不适用事件（`declined`） | `declined` 回流 Router，不产生越权消费；事件身份与顺序不变 |
| P3-ASYNC-POS-01 | 正向 | 长工具异步发起，等待期间接收新事件，结果以 `tool.result` 投递 | `call_id` 持久；期间事件可路由；结果摘要与状态一致 |
| P3-ASYNC-POS-02 | 正向 | 取消进行中的工具调用 | `tool.cancelled` 投递；状态 `cancelled`；结果不落地；副作用如实记录 |
| P3-ASYNC-NEG-01 | 负向 | 旧 fencing/旧版本结果写回 | `async_tool_result_stale`(409)，零写入账本 |
| P3-ASYNC-NEG-02 | 负向 | Router/Worker 断线或重启 | 无合适执行环境时持久化 `event_deliveries.status='waiting'`（非 `async_tool_calls.status`）；重启后从 `event_deliveries`/`async_tool_calls` 恢复幂等续投，不丢事实、不重复副作用 |
| P3-ASYNC-NEG-03 | 负向 | 同 `idempotency_key` 重复发起/完成；对已取消调用再次完成；无权 `actor_type` 探测不存在 `call_id`（P3-S4） | 幂等回放返回首次快照、零重复副作用；取消态非法推进 `async_tool_cancelled`(409)，零写入；无权探测不存在 `call_id` 身份预检先 `403`，不得先 `404` 泄露存在性，零读取 |

---

## 6. 冻结结论与后续门禁

1. **本轮落盘**：本文件仅冻结 Phase 3 五项核心接口与不变量（统一事件 Envelope、Thread/Subscription/Reference Graph、Trigger fast/slow 与防误派、持久投递与异步工具/唤醒、切片与验收口径），并绑定基线、继承约束与诚实边界。
2. **迁移门禁**：Phase 3 仅新增单份纯追加 `migrations/019_phase3_event_communication.sql`，且仅由 P3-S1 引入；落盘前须另签 `TR-P3-MIGRATION-ASSERTIONS-001`，`001`–`018` 零改写。
3. **编码准入**：本契约须经 grok 独立冻结审查通过后方可进入 P3-S1 编码；未通过前所有 Phase 3 能力维持 `[需开发]`。
4. **产品关闭**：Phase 3 完成不等于产品级关闭；真实在线执行器、真实跨物理机、外部分支保护与容器层隔离维持 `[暂不可行]`/`[待验证]`/`DEFERRED_TO_PHASE_6`。
