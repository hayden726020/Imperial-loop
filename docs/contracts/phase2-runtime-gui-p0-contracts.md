# Phase 2 运行时 / Router / GUI-P0 最小契约冻结（P2 首批）

- **文档状态**：FROZEN（2026-12-07 经 Grok 独立冻结复审 PASS，审定原件 SHA-256 `95a20b7b2b37dc781f33b01c7b0607da9c2a56d3c9aefb627e2d601787c414a5`；本文件冻结接口契约，不代表 Phase 2 能力已实现或产品级关闭）
- **冻结基线与日期**：Master PRD V2.2 / Engineering Roadmap V2.2 / `ADR-08_FINAL` / `ADR-09_FINAL` / 阶段 2 起始 HEAD `82afe1e4554f0e9d39a8c67d40fa89a28087b2cd`；起草日 2026-12-06。
- **文件性质**：Phase 2 编码前接口先行契约。仅新增本文件，零代码、零迁移、零既有契约改动。

---

## 0. 文档控制、权威依据与诚实边界

### 0.1 权威顺序与基线绑定

发生冲突时按以下顺序裁决：① 合法治理者授权与已确认决议；② Master PRD V2.2；③ 经授权的项目策略与正式 TaskRevision；④ 子 PRD / 技术设计（含本契约与 ADR-08/ADR-09）；⑤ Agent 即时计划或模型自述。

本契约不覆盖 V2.2 原件、不重写无关章节、不变更 V3.1 自主研发授权。与 V2.2 冲突条款按 `ADR-08_FINAL` 执行，其余以 V2.2 为准。基线文件引用（只读，不改）：

- `docs/adr/ADR-08_FINAL.md`（架构收敛与协作体验补丁，ACTIVE 增量）
- `docs/adr/ADR-09_FINAL.md`（阶段门禁归属调整，ACTIVE 增量）
- `docs/contracts/phase1-core-d3d4-contracts.md`（对象身份 / RBAC-Mandate / 原子预算 / 生命周期 / 兼容迁移）
- `docs/contracts/phase1-adr08-increments-contracts.md`（T/P/DMR / 归属与授权分离 / 无主任务 / 5 类外部边界 / 共享事务）
- `evidence/phase0/capability-matrix.md`（Phase 0 真实运行记录只读汇总）
- `control_plane/adapters/boundaries.py`、`control_plane/models.py`、`control_plane/api.py`、`control_plane/web/`

### 0.2 继承约束（不可放宽）

1. **ADR-09 外部保护归属**：外部正式分支保护配置与真实正负向验收为 `DEFERRED_TO_PHASE_6`。Phase 2 任何交付、验收或 GUI 风险提示**不得**把外部分支保护标为 `PASS`；只允许如实标注 `[暂不可行]`（当前无权限/成本约束）或 `[文档依据·未实测]`（官方能力描述）。
2. **TD-P0-GIT-001**：容器内干净 `git init` 与 `worktree add` 未根治，宿主预写 `.git\HEAD` 后 reinit 为权宜路径。**首次实际依赖真实 Worktree 并行开发或真实 Runtime 验收前，须在合法执行环境验证完整 Worktree 隔离能力**；不可用时仅阻断相关依赖任务，不阻塞其他合法研发，不得把权宜路径标为根治。
3. **单份纯追加迁移草案**：Phase 2 只允许新增 **一份** 纯追加迁移草案 `migrations/018_phase2_runtime_router_gui.sql`；严禁修改 `001`–`017` 任何字节。落盘前须另签 `TR-P2-MIGRATION-ASSERTIONS-001`（迁移断言规格），未经签署不得写入迁移文件。
4. **五种证据标签**：`[实测]` / `[文档依据·未实测]` / `[需开发]` / `[暂不可行]` / `[待验证]`。`[实测]` 仅指当前可核的独立运行证据；读代码、读文档、历史绿灯均不得升级为 `[实测]`。本契约中 Phase 2 新能力默认 `[需开发]`。
5. **隔离与安全不变量**：身份认证、RBAC/Task Mandate、多维原子预算、Lease/Fencing、账本事务一致性、执行点鉴权、Merge Gate、审计为强制边界；任何适配器替换或 GUI 操作不得绕过、禁用或拆散核心原子事务。

### 0.3 本轮「冻结」与「非冻结」边界总表

| 范围 | 本轮处置 | 诚实标签 |
| --- | --- | --- |
| `scope_key` 格式、Router Session 强映射、`router_inbox` 表契约、领取/合批/重领 | **冻结**（接口与不变量） | `[需开发]`（落盘前无实现） |
| 控制快路径入口复用、三态取消语义、冲突裁决顺序、外部取消进程树终止 | **冻结**（接口与语义） | `[需开发]` |
| 首种真实执行器（Codex CLI `codex exec --json`）+ 六因子准入 + 原子预算 + 两阶段围栏 + 幂等结算 | **冻结**（协议无关接口与边界） | 通道能力 `[文档依据·未实测]`；无 Token 硬上界 `[暂不可行]`（该通道该项）；闭环 `[需开发]` |
| GUI-P0 五项最小入口 + `DeliverySummary` 权威投影 + 三层分离 | **冻结**（字段与 API 契约） | `[需开发]` |
| 切片 P2-S1..S5 与 P2-RTR/CTL/EXE/GUI、E2E-A/B/C 判定口径 | **冻结**（用例编号与判定） | `[需开发]` |
| 真实外部分支保护、真实多设备会话、真实计费金额、运行态并发热备 | **非冻结/后移** | `DEFERRED_TO_PHASE_6` / `[暂不可行]` / `[待验证]` |
| 动态插件微内核、Cordis/TS 迁移、热卸载、插件市场、自动发现 | **明确不引入** | — |

### 0.4 与 Phase 1 现件的复用与不触碰边界

- **直接复用（只读）**：`AdapterRegistry` 与 5 类 `Protocol`（`ExecutorAdapterProtocol` / `ToolMcpGatewayProtocol` / `SkillProviderProtocol` / `GitCiAdapterProtocol` / `ModelClientProtocol`）；`DomainError` 与统一错误包 `{"error": {"code", "message", "details?"}}`；`Authorization` / `X-Actor-Token` 鉴权与 `Idempotency-Key` 请求头；`_idempotent`、`_authorize`、`_audit`、`_record_rejection`、`_immediate_write_session`、Lease/Fencing、预算九项、`change_task_ownership`、`create_revision`/`patch_task`、`request_task_cancel`/`confirm_task_cancel_terminated`、`upsert_project_autonomous_policy` 等既有服务原语。
- **现件事实（只读核对 `[文档依据·未实测]`）**：`control_plane/service.py` 已具备 `pause_task`/`resume_task`/`request_task_cancel`/`confirm_task_cancel_terminated`/`change_task_ownership` 等服务方法；`control_plane/api.py` **尚无**任务暂停/恢复/取消/归属对应的 HTTP 路由（当前仅有 worker-instance 与 worker-queue 的 pause/resume/cancel）。Phase 2 须补齐这些 HTTP 契约，不得假设已存在。
- **严禁触碰**：`migrations/001`–`017`、`BASELINE_MANIFEST.json`、`docs/progress/PROJECT_STATE.md`、既有 Phase 1 契约、`Plan/` 原件、`control_plane/web/` 现件在未进入 P2-S4 编码前不得修改。

---

## 1. ① Router 轻量队列与作用域隔离（ADR-08 §2.1–2.4）

### 1.1 `scope_key` 确定性格式与 Router Session 最强映射

**1.1.1 `scope_key` 规范格式（冻结）**

采用命名空间 + 单斜杠分段的确定性字符串，保证同输入恒等、跨重启稳定、可读可审计：

```text
scope_key = "rk1/" + project_id + "/" + conversation_ref + "/" + visibility_scope
```

- **分段文法（冻结）**：`scope_key` 恰为 4 段，由单个 `/` 分隔，总长度 ≤ 512；段内一律不允许 `/`。
- `project_id`：既有 `projects.id`，由现件 `new_id(prefix)` 生成 `f"{prefix}-{uuid}"`（形如 `PRJ-<uuid>`，含连字符）。字符集 `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`（允许连字符，不含 `/` 与 `:`），并强制校验该 `projects.id` 在 `projects` 表存在。
- `conversation_ref`（三选一，冻结；**整段允许且仅允许 1 个冒号**，冒号后为 `<id>`，整段不含 `/`）：
  - `channel:<channel_id>`
  - `conversation:<conversation_id>`
  - `workbench:<actor_id>`
  - `<channel_id>`/`<conversation_id>`/`<actor_id>` 字符集均为 `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`（允许连字符，不含 `/` 与 `:`）。
- 注：`agent_identities` 同时存人类（`kind='human'`）与 Agent（`kind='agent'`）；`workbench:<actor_id>` 只约束格式与存在性，身份类型与后续操作权限一律按实际 `kind`/RBAC 判定，不得由前缀推断。
- **存在性校验边界（Phase 2 冻结）**：仅对既有权威表做数据库存在性校验——`projects.id`（校验 `project_id`）与 `agent_identities.id`（校验 `workbench:<actor_id>` 的 `<actor_id>`）。现件尚无团队群聊 `channels` 表或 `conversations` 表，故 `channel:<channel_id>` 与 `conversation:<conversation_id>` 在 Phase 2 为**格式合法、按 `project_id` 隔离的不透明作用域引用**，只做格式校验，不做外键存在性校验；**严禁**将其绑定到准入派发通道表 `execution_channels`（其 `new_id("CHN")` 语义不同）。待后续引入群聊/会话实体表后再叠加外键存在性校验。
- `visibility_scope`（冻结枚举）：`project_internal` | `channel_public` | `personal_private` | `restricted_test`，不含 `/` 与 `:`。
- 任一段非法/超出长度/应校验 ID 不存在 → `router_scope_invalid`(422)，不得截断或猜测补全。

**1.1.2 `scope_key -> Router Session ID` 最强映射（冻结）**

- 派生：`router_session_id = "RSESS-" + lower_hex( sha256( utf8("rk1|" + scope_key) ) )[:32]`，确定性 1:1，不引入随机数。
- 持久化：`router_scope_sessions(router_session_id TEXT PRIMARY KEY, scope_key TEXT NOT NULL UNIQUE, project_id TEXT NOT NULL, visibility_scope TEXT NOT NULL, created_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1)`；首次入队同事务插入；同一 `scope_key` 若派生 ID 与现存行不一致 → `router_scope_session_conflict`(409)。`router_session_id` 不可变。
- 隔离：一个逻辑 Router 可管理多个 `router_session_id`；不同 `scope_key` 严禁共享同一推理上下文、记忆召回、工具结果注入或历史加载。Phase 2 不建设多租户上下文容器框架。

### 1.2 `router_inbox` 表契约（`018`，复用 Phase 3 事件表 `event_id` 主键与基础字段）

Phase 2 不建设第二套消息系统。`router_inbox` 以 `event_id` 为主键，字段与未来 Phase 3 Event Engine 共享同一基础身份；Phase 3 只在此基础上增量演进 Subscription / Pass-through / 背压，**不得重命名或重建 `event_id`**。

| 列 | 类型 / 约束 | 语义 |
| --- | --- | --- |
| `event_id` | TEXT PRIMARY KEY | 事件全局唯一身份（Phase 3 共享基础） |
| `event_type` | TEXT NOT NULL | 事件类型（意图/控制/回奏/结果等），用于路由与投影，不因合批被覆盖 |
| `seq_id` | INTEGER NOT NULL UNIQUE | 全局单调序号；作用域内顺序按 `(scope_key, seq_id)` 升序 |
| `sender_actor_id` | TEXT NOT NULL REFERENCES agent_identities(id) | 单条事件发送者，禁止因合批被覆盖 |
| `permission_source` | TEXT NOT NULL | 发送者权限来源（角色/Mandate/授权的权威引用），执行时按此独立鉴权，禁止借用同批其他消息权限 |
| `project_id` | TEXT NOT NULL REFERENCES projects(id) | 项目作用域 |
| `task_id` | TEXT NULL REFERENCES tasks(id) | 关联任务（无关联时为空）；用于回奏与任务状态投影，不得跨项目 |
| `reference_refs_json` | TEXT NOT NULL DEFAULT '[]' | 引用关系（被回复/引用的 `event_id` 或证据引用 JSON 数组），与发送者、作用域同事务落盘 |
| `scope_key` | TEXT NOT NULL | §1.1 规范键 |
| `visibility_scope` | TEXT NOT NULL CHECK(...4 枚举) | 可见性边界（冗余便于鉴权与索引） |
| `conversation_ref` | TEXT NOT NULL | 频道/会话/工作台引用 |
| `idempotency_key` | TEXT NOT NULL | 与 `scope_key` 组合去重：`UNIQUE(scope_key, idempotency_key)` |
| `payload_ref` | TEXT NOT NULL | 内容引用（可指向 Inline/Spill 存储），不在此表存大对象 |
| `payload_sha256` | TEXT NOT NULL | 载荷摘要（64 位小写十六进制） |
| `status` | TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processing','done','failed','dead_letter')) | 生命周期 |
| `claim_owner` | TEXT NULL | 领取者（Router Session/Worker 标识） |
| `claim_at` | TEXT NULL | 领取时间 |
| `lease_expires_at` | TEXT NULL | 领取租约到期，过期可崩溃重领 |
| `fencing_token` | INTEGER NOT NULL DEFAULT 0 | 每次领取递增；旧领取写回须匹配否则拒绝 |
| `batch_id` | TEXT NULL | 同域合批分组标识（不为批次单独建表） |
| `attempt_count` | INTEGER NOT NULL DEFAULT 0 | 重领计数 |
| `last_error_code` | TEXT NULL | 最近确定性错误码 |
| `created_at` / `updated_at` | TEXT NOT NULL | 时间戳 |
| `version` | INTEGER NOT NULL DEFAULT 1 | 乐观并发 |

字段边界：`payload_ref` 只承载消息正文/大对象的外部引用，`payload_sha256` 为其摘要；`reference_refs_json` 只承载事件间引用与证据引用的小型 JSON。二者不互相替代，均随事件同事务落盘。ADR-08 §2.1 要求单条事件保留的独立事件身份、发送者、到达顺序、作用域、权限来源、关联任务与引用关系，分别由 `event_id`/`sender_actor_id`/`seq_id`/`scope_key`/`permission_source`/`task_id`/`reference_refs_json` 覆盖。

索引（`018`）：`idx_router_inbox_claim(scope_key, status, seq_id)`、`idx_router_inbox_lease(status, lease_expires_at)`、`idx_router_inbox_batch(batch_id)`。身份列（`event_id`/`scope_key`/`idempotency_key`/`created_at`）建议加 `BEFORE UPDATE` 触发器禁止改写（纳入 `TR-P2-MIGRATION-ASSERTIONS-001`）。

### 1.3 入队、原子领取、去重、崩溃重领与作用域顺序（冻结）

1. **入队**：单写事务 `BEGIN IMMEDIATE` 内，先按 `(scope_key, idempotency_key)` 查重；命中直接返回既有 `event_id`（幂等重放，不新增、不报错）；未命中则 `seq_id = COALESCE(MAX(seq_id),0)+1`、`status='pending'` 插入，并同事务确保 `router_scope_sessions` 派生行存在。提交后立即触发 Router 唤醒（空闲零固定延迟）。
2. **原子领取（仅从同域头节点起检）**：单写事务 `BEGIN IMMEDIATE` 内，先取同 `scope_key` 下 `status IN ('pending','processing')` 的**最小未终结 `seq_id` 头节点**；仅当头节点为 `pending`，或为 `processing` 且 `lease_expires_at < now` 时方可领取。领取成功置 `status='processing'`、`claim_owner`、`claim_at=now`、`lease_expires_at=now+claim_ttl`、`fencing_token += 1`、写入 `batch_id`。忙碌同域合批仅允许从该头节点起顺次连续吸收紧随其后的连续 `pending` 事件，不得跳号；若头节点仍为有效未过期 `processing`，**严禁越过头节点领取后续 `pending` 事件**，此时返回 `router_inbox_lease_conflict`(409)（或无可用候选）。并发领取由写事务串行化保证恰好一个成功，失败方 `router_inbox_lease_conflict`(409)。
3. **崩溃重领**：持有者崩溃后租约到期，同一事务重领并再次递增 `fencing_token`；旧持有者以旧 `fencing_token` 写回一律 `router_fencing_stale`(409)，其结果不得进入账本或下游。
4. **作用域内顺序**：同一 `scope_key` 严格按 `seq_id` 升序；前序未达 `done`/`failed`/`dead_letter` 前不得越过处理后续（头阻塞），死信须显式标记原因。
5. **幂等处理**：同一 `event_id` 重放不重复派单；业务效果以 `(event_id, fencing_token)` 绑定，重复提交返回首次快照。

### 1.4 空闲立即处理、忙碌同域合批、身份与权限保留（冻结）

- **空闲零固定延迟**：入队触发即时领取，不设人为 batch window、不 `sleep` 等窗口。
- **忙碌同域合批**：Router 正在推理时，新事件持久化入队；下一推理轮次仅将**同 `scope_key`** 的连续 `pending` 事件合入同一 `batch_id`。合批不等于任务合并：每条事件保留独立 `event_id`、`sender_actor_id`、`seq_id`、作用域、关联任务与引用关系。
- **严禁跨域合批**：不同 `project_id`、不同 `visibility_scope`（含 `channel_public` 与 `personal_private`、`restricted_test` 之间）一律不同批；违规尝试 `router_batch_scope_violation`(422)。
- **禁止借权提权**：批内每条消息在执行时按自身 `sender_actor_id` 的当前有效权限独立鉴权；低权限消息不得继承同批高权限消息的授权，也不得因合批扩大 Mandate/工具/路径/预算。任一消息鉴权失败仅该条 `403` 记录，不污染其余消息。

### 1.5 确定性拒绝错误码（`[需开发]`）

| 错误码 | HTTP | 触发条件 |
| --- | --- | --- |
| `router_scope_invalid` | 422 | `scope_key` 任一段非法、超长或枚举越界 |
| `router_scope_session_conflict` | 409 | 同 `scope_key` 派生 Session ID 与现存行冲突 |
| `router_batch_scope_violation` | 422 | 企图跨项目/跨可见性合批 |
| `router_inbox_lease_conflict` | 409 | 并发领取落败 |
| `router_fencing_stale` | 409 | 旧 `fencing_token` 写回 |
| `router_payload_ref_invalid` | 422 | `payload_ref` 缺失或 `payload_sha256` 非法 |
| `router_event_not_found` | 404 | 查询不存在的事件（含跨项目） |

### 1.6 同事务边界（冻结）

入队、领取、重领、批次成形、状态推进均在单一 `BEGIN IMMEDIATE` 写事务内完成；外部 Router 推理/执行**不得持有写事务锁**。推理结果写回采用「T1 领取与冻结 → 锁外推理 → T2 复核 `fencing_token` 与状态后原子推进」两阶段围栏。

### 1.7 正负向验收矩阵（P2-RTR，`[需开发]`）

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P2-RTR-POS-01 | 正向 | 同 `scope_key` 连续入队 3 条（键 A/B/C），空闲领取 | 3 条 `seq_id` 单调；立即处理无固定等待；`router_session_id` 恒等派生 |
| P2-RTR-POS-02 | 正向 | Router 忙碌时同域入队 5 条 | 下一轮同 `batch_id` 合批；每条保留独立 `event_id`/`sender_actor_id` |
| P2-RTR-POS-03 | 正向 | 持有者崩溃、租约到期后重领 | 重领成功且 `fencing_token` 递增；旧写回被 `router_fencing_stale` 拒绝 |
| P2-RTR-NEG-01 | 负向 | 跨 `project_id` 或跨 `visibility_scope` 合批 | `router_batch_scope_violation`(422)，零合批落库 |
| P2-RTR-NEG-02 | 负向 | 低权限消息与高权限消息同批 | 低权限消息按自身权限 403；不得继承高权限 |
| P2-RTR-NEG-03 | 负向 | 同 `(scope_key, idempotency_key)` 重复入队 | 返回同一 `event_id`，不新增行、不重复派单 |
| P2-RTR-NEG-04 | 负向 | 非法 `scope_key`（越界枚举/超长/段非法） | `router_scope_invalid`(422) |

---

## 2. ② 确定性控制快路径与三态取消（ADR-08 §2.5–2.7 & §3.7）

### 2.1 同一套控制面入口（GUI 直调与自然语言复用，冻结）

- GUI 明确的暂停/恢复/取消/状态查询/接手/转接/目标修订，**直接调用** `LedgerService` 确定性方法（经 HTTP 路由），不等待 Router 推理。
- 自然语言控制请求经 Router 识别意图后，产出 `(action, params)` 并**调用完全相同的服务方法**；Router 只做意图识别，不自行改写状态、不另建工作流引擎。
- 所有入口顺序固定：先身份/作用域/权限校验，再幂等回放，再确定性状态校验与落盘；拒绝写 `audit_events`。

冻结复用入口（签名以现件为准，不改语义）：

- `pause_task(actor, task_id, *, expected_version, reason, idempotency_key)`
- `resume_task(actor, task_id, *, expected_version, mandate_id, idempotency_key)`
- `request_task_cancel(actor, task_id, *, expected_version, reason, idempotency_key)`
- `confirm_task_cancel_terminated(actor, task_id, *, expected_version, terminated_pids, residual_pids, irreversible_side_effects, idempotency_key)`
- `change_task_ownership(actor, task_id, *, mode, expected_owner_version, target_owner_id=None, reason="", idempotency_key)`（`mode ∈ {takeover, transfer}`；`idempotency_key` 为现件必填关键字参数，无默认值）
- `create_revision(..., claim_ownership: bool = False, expected_owner_version: int | None = None)`
- `patch_task(..., claim_ownership: bool = False, expected_owner_version: int | None = None)`
- `transition_task`、`list_tasks` 等既有查询/状态入口。

### 2.2 三态取消状态机（冻结）

沿用 `tasks.cancellation_state` 现有取值：`none` / `cancel_requested` / `stopping` / `terminated`（`[文档依据·未实测]` 现件枚举）。

| 状态 | 语义 | 允许进入方式 |
| --- | --- | --- |
| `none` | 未取消 | 初始态 |
| `cancel_requested` | 取消已受理，已撤销执行资格（撤租约、取消排队） | `request_task_cancel` 在存在活跃租约或 `dispatch_committed=1` 预留时 |
| `stopping` | 正在停止外部执行（进程树终止进行中/等待残留核验） | 外部取消派发点调用 P2-S2 新增确定性入口 `mark_task_cancel_stopping(actor, task_id, *, expected_version, turn_id, idempotency_key)` 后进入（`[需开发]`：现件仅接受该态，尚未显式写入） |
| `terminated` | 执行已终止并核验（无残留进程，副作用已记录） | 无活跃执行时 `request_task_cancel` 直达；否则仅 `confirm_task_cancel_terminated` 且 `residual_pids == []` |

硬规则：取消受理 ≠ 执行终止；未通过残留核验严禁标 `terminated`；`residual_pids` 非空 → `cancel_termination_unverified`(422) 且保持 `stopping`；不可撤销副作用写入 `tasks.cancel_side_effects_json`。

### 2.3 自然接手、自然转接、目标修订与主责解耦（冻结）

- 接手/转接统一走 `change_task_ownership`：乐观锁 `expected_owner_version`；仅项目内具研发主责资格的人类；**绝不中断活跃 Worker**；**绝不扩大** Task Mandate / 工具 / 数据范围 / 预算 / M3-R3 审批权限。
- 单纯目标修订（`create_revision`/`patch_task` 且 `claim_ownership=False`）只改修订，不改 `current_owner_id`/`owner_version`。
- 可选组合操作「修订并接手」：`claim_ownership=True` + `expected_owner_version`，同事务原子完成修订与接手；未提供版本 → `ownership_version_conflict`(409)。
- 无主任务阻塞/超时沿用 Phase 1 `escalate_unowned_task` / `suspend_timed_out_unowned_task`，不得另造审批链。

### 2.4 冲突策略与确定性裁决顺序（冻结）

1. **先拒越权**：跨项目、受限测试员、禁用账号、非研发主责角色 → 先 `403`/`404`，不做任何状态变更。
2. **取消优先于未生效修订**：任务处于 `cancel_requested`/`stopping`/`terminated` 或 `lifecycle_status ∈ {cancelling, cancelled}` 时，任何尚未生效的普通修订/补丁确定性拒绝 `task_cancel_preempts_revision`(409)（`[需开发]`），不得先落修订再取消。
3. **其余按确定性键裁决**：`task.version` 不符 → `version_conflict`(409)；`owner_version` 不符 → `ownership_version_conflict`(409)；`lease_epoch`/`fencing_token` 过期 → `stale_fencing_token`/`lease_revoked`(409)；`idempotency_key` 相同载荷 → 回放首次快照，不同载荷 → `idempotency_conflict`(409)。
4. **仅无法依规则解决的人类目标分歧**才局部挂起确认；**严禁 LLM 自行裁决权限冲突或状态覆盖**。

### 2.5 外部执行器取消：进程树终止 + 残留核验 + 副作用记录（冻结）

- 取消受理后立即撤销执行资格（撤活跃租约、取消排队、阻断旧写回）。
- 对外部 CLI 执行器：发起**进程树终止**（Windows 语义等价 `taskkill /PID <pid> /T /F`，协议无关抽象为 `cancel_turn`），随后执行残留进程核验。
- 核验通过（`residual_pids` 为空）才允许 `confirm_task_cancel_terminated` 转 `terminated`；残留非空保持 `stopping` 并 `422`。
- 如实记录不可撤销外部副作用（已写文件、已发出外部请求等）到 `irreversible_side_effects`；不得把取消受理冒充执行终止。
- `ExecutorAdapterProtocol.cancel_turn` 返回 `CancelTerminationReceipt(turn_id, terminated, terminated_pids, residual_pids, external_side_effects)`；核心按回执判定，不信任模型自述。

### 2.6 HTTP API 契约（控制快路径，`[需开发]`）

沿用 `/api/v1` 前缀、既有鉴权头与 `Idempotency-Key`；错误包沿用 `{"error":{"code","message","details?"}}`。

| 方法 | 路径 | 服务入口 | 关键入参 |
| --- | --- | --- | --- |
| POST | `/tasks/{task_id}/pause` | `pause_task` | `expected_version`, `reason` |
| POST | `/tasks/{task_id}/resume` | `resume_task` | `expected_version`, `mandate_id` |
| POST | `/tasks/{task_id}/cancel` | `request_task_cancel` | `expected_version`, `reason` |
| POST | `/tasks/{task_id}/cancel/terminated` | `confirm_task_cancel_terminated` | `expected_version`, `terminated_pids`, `residual_pids`, `irreversible_side_effects?` |
| POST | `/tasks/{task_id}/ownership` | `change_task_ownership` | `mode`, `expected_owner_version`, `target_owner_id?`, `reason?` |
| POST | `/tasks/{task_id}/revisions` | `create_revision`（既有，扩展可选 `claim_ownership`/`expected_owner_version`） | 既有 + 可选接手参数 |
| PATCH | `/tasks/{task_id}` | `patch_task`（既有，扩展可选接手参数） | 既有 + 可选接手参数 |
| GET | `/tasks/{task_id}` | 状态查询（既有） | — |

（`GET /tasks/{task_id}` 已存在；其余任务级控制路由当前 `[需开发]`。）

### 2.7 错误码、事务与验收矩阵（P2-CTL，`[需开发]`）

新增/复用错误码：`task_cancel_preempts_revision`(409)、`cancel_termination_unverified`(422，复用)、`ownership_version_conflict`(409，复用)、`version_conflict`(409，复用)、`stale_fencing_token`(409，复用)、`lease_revoked`(409，复用)、`forbidden`(403，复用)、`not_found`(404，复用)。

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P2-CTL-POS-01 | 正向 | 活跃任务 `request_task_cancel` → 进程树终止 → `confirm...terminated` | 三态 `cancel_requested → stopping → terminated`；残留为空方可终止 |
| P2-CTL-POS-02 | 正向 | 项目内人类 `takeover` / `transfer` | 乐观锁原子更新；不中断 Worker；Mandate 不扩大 |
| P2-CTL-POS-03 | 正向 | `create_revision(claim_ownership=True, expected_owner_version=当前)` | 同事务修订 + 接手；`claim_ownership=False` 不改归属 |
| P2-CTL-NEG-01 | 负向 | 取消受理后提交普通修订 | `task_cancel_preempts_revision`(409)，修订零落库 |
| P2-CTL-NEG-02 | 负向 | 残留进程非空即 `confirm...terminated` | `cancel_termination_unverified`(422)，保持 `stopping` |
| P2-CTL-NEG-03 | 负向 | 并发双接手 / 旧 `expected_owner_version` | 恰好 1 胜；败者 `ownership_version_conflict`(409) |
| P2-CTL-NEG-04 | 负向 | 跨项目/受限测试员/非人类发起控制 | 先 `403`/`404`，零状态变更 |

---

## 3. ③ 首种真实合法 CLI/API 执行器与原子预算对账（Roadmap Phase 2 & ADR-08 §5）

### 3.1 执行器选型与能力诚实边界

- **首选实现**：Codex CLI `codex exec --json`（协议无关，经 `ExecutorAdapterProtocol` 适配）。选择依据：Phase 0 能力矩阵中**唯一**同时具备 `[实测]` 登录态（`Logged in`）、真实调用成功（exit 0）与精确 Token 可观测（`turn.completed` 的 `input_tokens`/`output_tokens` 等）的通道。
- **诚实限制**：该通道无显式输出 Token 硬上界配置面（`[暂不可行]`，范围仅限该通道该项）；真实计费金额不可观测（`[实测]` 无记录的事实）；持续多调用稳定性与完整 Session 轮转仍 `[待验证]`。不得把单次/两次调用外推为稳定生产能力。
- `ExecutorCapabilityDescriptor` 冻结：`executor_kind="codex_cli"`、`bound_enforcement_mode="unenforceable"`、`supports_cancel=True`、`supports_usage_actual=True`、`supports_usage_estimated=True`。

### 3.2 基于 Phase 1 `AdapterRegistry` 与 5 类 `Protocol` 静态装配（冻结）

- 执行器槽：`executors={"codex_cli": CodexCliExecutorAdapter(...)}`；不得新增第二套执行协议，不得动态插件/自动发现/热卸载。
- 复用 Phase 1 数据载体：`AuthorizedTurnRequest` / `TurnHandle` / `CancelTerminationReceipt` / `UsageReceipt` / `AuthorizedModelRequest` / `ModelCompletionReceipt`。
- 启动时 `build_adapter_registry(...)` + `MandatoryKernelGuard.verify_ready()`；任一槽位缺失/签名不兼容/强制边界异常 → `invalid_adapter_contract` 或 `mandatory_service_unavailable`，启动阻断（Fail-Closed）。
- 默认本地确定性适配器（零网络/零付费）保留，供离线模拟与单元测试；真实 Codex 适配器仅在显式配置并具备合法授权时装配。

### 3.3 执行前六因子准入 + 原子预留（冻结）

1. **六因子准入**：复用 Phase 1 §① 的 `RuntimeCapabilityAdmission`（Profile / 当前模型能力 / 可用工具 / 执行环境 / 已验证能力证据 / 当前任务授权）。缺能力证据 → `capability_evidence_missing`(403) 拒绝放行；`T` 旧等级不参与准入。
2. **Mandate 有效**：`TaskMandate` 必须有效且覆盖请求的 actions/tools/executors/path_prefixes/budget；`expected_mandate_version` 不符 → 拒绝。
3. **原子预留**：调用 `reserve_budget(slots, calls, bound_tokens, bound_cost_micros, executor_kind, bound_enforcement_mode, ...)`，单事务四维同成同败；槽位/次数可强制。
4. **无法强制则拒派**：Codex 通道 `bound_enforcement_mode="unenforceable"`。硬上界标志只存在于预算池（`budget_pools`）的 `enforce_token_cap`/`enforce_cost_cap` 列；`task_budget_envelopes` **无此二列**（与现件 `reserve_budget` 一致）。若 `budget_pools.enforce_token_cap=1` 或 `budget_pools.enforce_cost_cap=1` → **发起任何外部调用前**确定性 `budget_bound_unenforceable`(409)，零派发。Phase 2 真实执行器池（`budget_pools`）据此**必须**显式设 `enforce_token_cap=0`、`enforce_cost_cap=0`；Token/金额按执行后实际回执结算，不预称硬上界。外层进程超时 + 进程树终止作为可强制的**时间**保守界限；若策略要求 Token 硬上界，则本通道确定性拒派，不得假装已强制。
5. **派发临界点**：真正派生进程前持久化 `mark_reservation_dispatched`（`dispatch_committed=1`），此后无对账证据不得直接 `release`。

### 3.4 执行中隔离、JSONL 采集、超时/取消树杀与 Fencing 绑定（冻结）

- **Worktree 隔离**：在允许根内创建独立 Worktree，复用 Phase 1 ST4-S2 `git_adapter` 的 `forbidden_roots` + `--git-common-dir` 比对，禁止写到宿主主工作区/其他 Worktree。**首次真实依赖前须按 TD-P0-GIT-001 验证完整 Worktree 隔离**；不可用则仅阻断依赖任务并如实标注，不得以权宜路径冒充根治。
- **JSONL 采集**：`codex exec --json` 的事件流逐行落盘为隔离证据 `events.jsonl`；从 `turn.completed` 提取真实用量（按 Phase 1 §③ 的有效计费分量求和口径）。
- **超时/取消树杀**：外层超时或取消触发进程树终止（§2.5），残留核验；未确认终止保持 `active_slot_held=1` 并冻结槽位。
- **Fencing 绑定**：预留/租约/Attempt 绑定 `lease_epoch` 与 `fencing_token`；外部执行期间不持写事务锁，写回事务 T2 复核 `revision_id`/`lease_epoch`/`fencing_token`/`expected_base_sha`/Mandate 仍有效后才原子结算。

### 3.5 执行后 actual（精确）/ estimated（估算）/ unknown（未知）幂等结算与未知保守占用（冻结）

- 成功且获 `actual`：`settle_budget_reservation(usage_kind="actual", actual_calls/actual_tokens/actual_cost_micros, evidence_ref, idempotency_key)`；释放 `active_slot_held`，退还预留差额；超支如实记账并阻断后续。
- 仅估算：`usage_kind="estimated"` 保守高估，不写 `actual_*`。
- 已派发但无精确回执：确认进程终止后调用 `hold_unknown_usage(actor, reservation_id, *, process_terminated_verified=True, reason=<必填 str>, evidence_ref=None, idempotency_key=...)`（现件 `reason: str` 为必填关键字参数，`evidence_ref` 可选）→ `conservative_held_*` 持续占用，**严禁记 0 释放**。
- 对账：仅凭哈希证据 `reconcile_conservative_hold` 转 `reconciled_settled` / `reconciled_released`；缺失证据 `reconciliation_evidence_required`(422)。
- 唯一有效：T2 复核通过的结算才写账本；旧 `fencing_token`/过期修订结果一律 `stale_fencing_token`/`revision_mismatch` 拒绝。

### 3.6 规划/编码与独立验证审查双角色闭环（冻结）

- **角色 A（规划 + 编码）**：在隔离 Worktree 内完成规划与实现，产出 delivery（`git_deliveries`）与 `DeliverySummary` 原始证据。
- **角色 B（独立验证审查）**：必须为**不同** actor 身份执行独立测试/审查并产出证据哈希；与角色 A 同一身份 → `self_acceptance_forbidden`(403)（复用 Phase 1 规则）。
- 闭环：实现 → 独立测试/审查（真实执行，非模型自述）→ 通过方可进入受控合并登记；失败进入返工（E2E-B），证据缺失不得放行。

### 3.7 错误码、两阶段围栏与验收矩阵（P2-EXE，`[需开发]`）

复用/新增：`budget_bound_unenforceable`(409)、`budget_exceeded`(409)、`reservation_already_dispatched`(409)、`reconciliation_evidence_required`(422)、`capability_evidence_missing`(403)、`self_acceptance_forbidden`(403)、`stale_fencing_token`(409)、`revision_mismatch`(409)、`mandatory_service_unavailable`(503)。

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P2-EXE-POS-01 | 正向 | 合规六因子 + 池 `enforce_token_cap=0`；真实 Codex 最小调用 | 预留→派发→`turn.completed` 精确结算；槽位释放；账本与审计一致 |
| P2-EXE-POS-02 | 正向 | 隔离 Worktree 内改码 + JSONL 采集 + 独立测试 | 改动仅落隔离 Worktree；events.jsonl 完整；独立审查通过 |
| P2-EXE-POS-03 | 正向 | 同 `settlement_idempotency_key` 重放结算 | 返回首次快照，池计数零变化 |
| P2-EXE-NEG-01 | 负向 | 预算池 `budget_pools.enforce_token_cap=1`（或 `enforce_cost_cap=1`）+ Codex `unenforceable` | 派发前 `budget_bound_unenforceable`(409)，零外部调用、零预留残留 |
| P2-EXE-NEG-02 | 负向 | 已派发后无精确回执、崩溃/超时 | `hold_unknown_usage` → `conservative_held`；后续请求受保守占用阻断；缺证据对账 422 |
| P2-EXE-NEG-03 | 负向 | 同身份自审 / 缺能力证据 | `self_acceptance_forbidden`(403) / `capability_evidence_missing`(403) |
| P2-EXE-NEG-04 | 负向 | 旧 `fencing_token` 或过期修订写回 | `stale_fencing_token`(409) / `revision_mismatch`(409)，账本零脏写 |

---

## 4. ④ GUI-P0 最小子集与 `DeliverySummary`（PRD §GUI-P0 & ADR-08 §4.1–4.5）

### 4.1 单套事实源与渐进披露（冻结）

- 坚持单套 GUI、单套权限体系、单套事实源；GUI 只读 Harness 权威数据，不建第二套账本。
- 普通成员无需理解 Profile/Instance/Session/Attempt/Mandate/D-M-R/Worktree/SHA/CI/Merge Gate 即可完成日常操作；工程对象与证据按权限在「工程详情」按需展开。
- 延续既有 FastAPI 直托管静态页面与 `Imperial Minimal` 视觉，不引入 Node 构建链。

### 4.2 五项最小闭环入口（冻结）

1. **对话入口与原界面回奏**：既有工作台对话区接收自然语言 → Router 意图识别 → 复用确定性控制入口；结果回到同一对话区，保留原导航与主视觉，不改造成新界面。
2. **任务状态 + P 三档直白标签 + 自然协作**：展示 `加急(urgent)` / `普通(normal)` / `后台(background)` 直白标签与六维状态直白化；提供「接手 / 转接」操作；工程细节按需展开。
3. **Agent 直白活动与按需工程详情**：默认展示「正在做什么 / 进展 / 失败原因 / 下一步 / 成果」；失败原因与下一步取自权威事件，不由模型编造。
4. **`DeliverySummary` 权威投影**：见 §4.3；成果卡片默认展示并排 1 行客观机器状态角标，防报喜不报忧。
5. **风险提示 / 操作确认 / 硬阻断三层分离**：见 §4.4。

### 4.3 `DeliverySummary` 字段与权威来源（冻结）

`DeliverySummary` 为交付对象的结构化投影（不建第二套事实源），字段冻结：

| 字段 | 语义 | 权威来源（只读） |
| --- | --- | --- |
| `delivery_id` | 交付身份 | `git_deliveries.id` |
| `artifact_ref` / `build_ref` | 可试用产物/构建引用 | delivery `branch_name`/`worktree_ref` 与构建记录 |
| `source_revision` | 源修订（`revision_no`/`head_sha`） | `git_deliveries.revision_no`/`head_sha` |
| `plain_summary` | 直白摘要（必须绑定真实 `diff_stat` 与 `evidence_refs`） | 由真实变更与证据生成，禁止模型自称 |
| `diff_stat` | 变更文件数/行数摘要 | `git_deliveries.changed_files`/`diff_summary` |
| `machine_status_badge` | **1 行客观机器状态角标**（变更文件数 + 自动检查/门禁通过状态） | `ci_check_results.status`/`merge_records`/任务门禁状态 |
| `try_entry` | 可试用入口（存在才给） | 真实部署/预览权威数据 |
| `unavailable_reason` | 不可用原因（不可用时必填，禁止伪造链接） | 门禁/权限/构建权威状态 |
| `risk_plain_warning` | 直白风险提示（M3/R3 待批、外部分支保护缺失等） | 权威风险与审批状态 |
| `evidence_refs` | 证据引用与哈希 | `evidence_sha256`/审计/CI/审查记录 |

硬规则：可用性、权限、门禁、风险状态强制取权威数据；`try_entry` 与 `unavailable_reason` 互斥；不得生成虚假预览链接；`plain_summary` 不得脱离 `diff_stat`/`evidence_refs`；机器状态角标始终与文字摘要并排展示。

### 4.4 风险提示、操作确认与硬阻断三层分离（冻结）

- **风险提示**：展示当前风险、审批状态与限制（如 M3/R3 待批、外部分支保护缺失/后移 Phase 6），查看不要求重复确认，但不得仅藏于高级详情。
- **操作确认**：仅在有权用户实际发起高风险/不可逆审批操作时展示影响范围并要求确认。
- **硬阻断**：无权、强制门禁未过、安全条件不满足 → 确定性拒绝（`403`/`409`），不可通过普通确认绕过。

### 4.5 HTTP API 契约（GUI-P0，`[需开发]`）

| 方法 | 路径 | 返回/语义 |
| --- | --- | --- |
| GET | `/tasks/{task_id}` | 既有：任务六维状态 + `priority_band`（映射三档直白标签） |
| POST | `/tasks/{task_id}/pause` / `/resume` / `/cancel` / `/cancel/terminated` | 控制快路径（§2.6） |
| POST | `/tasks/{task_id}/ownership` | 接手/转接 |
| GET | `/tasks/{task_id}/delivery-summary` | `DeliverySummary` 权威投影（新） |
| GET | `/projects/{project_id}/agent-activity` | Agent 直白活动（新，取权威事件投影） |
| POST | `/projects/{project_id}/router/messages` | Router 入队（新，返回 `event_id`/`scope_key`/`status`） |
| GET | `/router/inbox/{event_id}` | 入队事件状态查询（新） |
| POST | `/intents` | 既有确定性意图入口，保持不变 |

所有新端点沿用 `/api/v1` 前缀、既有鉴权与 `Idempotency-Key`、统一错误包；新端点对 WORKER 等受限身份的访问按既有 RBAC 拒绝。

### 4.6 验收矩阵（P2-GUI，`[需开发]`）

| 用例 | 类型 | 输入 | 期望 |
| --- | --- | --- | --- |
| P2-GUI-POS-01 | 正向 | 对话输入自然语言控制 | 意图识别后调用同一控制入口；回奏到原对话区 |
| P2-GUI-POS-02 | 正向 | 任务卡片展示 | 三档直白标签 + 六维状态；接手/转接可用 |
| P2-GUI-POS-03 | 正向 | 成果卡片 | `DeliverySummary` 含 `diff_stat` + 1 行机器状态角标 + `evidence_refs` |
| P2-GUI-POS-04 | 正向 | 可试用交付 | `try_entry` 来自权威数据；不可用时 `unavailable_reason` 必填 |
| P2-GUI-NEG-01 | 负向 | 模型自述「可用」但权威门禁未过 | 不得显示可用；按权威显示不可用/风险 |
| P2-GUI-NEG-02 | 负向 | 无权限发起高风险操作 | 硬阻断 `403`，确认不可绕过 |
| P2-GUI-NEG-03 | 负向 | 外部分支保护缺失 | 显示为后移/限制，不得标 `PASS` |

---

## 5. ⑤ 切片拆解（P2-S1..S5）与 TDD/E2E-A/B/C 验收矩阵

### 5.1 切片与依赖（冻结）

| 切片 | 主题 | 主要交付 | 依赖 |
| --- | --- | --- | --- |
| P2-S1（P2-RTR） | Router 轻量队列与作用域隔离 | `018` 迁移（`router_scope_sessions`/`router_inbox`）+ 模型 + 入队/领取/合批/重领/隔离 + 服务与路由 + 测试 | Phase 1 基线；**先签署 `TR-P2-MIGRATION-ASSERTIONS-001`，前置于 `018` 迁移文件落盘** |
| P2-S2（P2-CTL） | 确定性控制快路径 + 三态取消 | 任务控制 HTTP 路由 + 三态取消 + 冲突裁决 + 外部取消语义 + 测试 | P2-S1（作用域/领取接口） |
| P2-S3（P2-EXE） | 首种真实执行器 + 原子预算对账 | Codex `ExecutorAdapter` + AdapterRegistry 装配 + 六因子 + 预留/派发/结算 + Worktree 隔离 + JSONL + 双角色 + 测试 | P2-S2（取消/控制接口） |
| P2-S4（P2-GUI） | GUI-P0 + `DeliverySummary` | 五项最小入口 + DeliverySummary 投影与 API + 渐进披露 + 三层分离 + 测试 | P2-S3（真实成果） |
| P2-S5（E2E） | E2E-A/B/C 收口与证据冻结 | 真实闭环 + 失败返工 + 离线/越权负向 + 证据冻结 + 文档 | P2-S1..S4 |

纪律：每个切片先 TDD 红灯（可失败用例先行）再实现；切片完成须真实测试、静态必检与独立复核，不以模型自述或历史绿灯代替。**迁移前置依赖**：P2-S1 的 `018` 迁移文件落盘前必须先签署 `TR-P2-MIGRATION-ASSERTIONS-001`；未签署前不得写入迁移文件（可先实现模型/服务/路由与测试，但不落 `018`）。

### 5.2 用例编号与判定口径（冻结）

- Router：`P2-RTR-POS-01..03` / `P2-RTR-NEG-01..04`（§1.7）。
- 控制：`P2-CTL-POS-01..03` / `P2-CTL-NEG-01..04`（§2.7）。
- 执行器：`P2-EXE-POS-01..03` / `P2-EXE-NEG-01..04`（§3.7）。
- GUI：`P2-GUI-POS-01..04` / `P2-GUI-NEG-01..03`（§4.6）。

判定：正向用例必须真实执行且断言账本/状态/证据一致；负向用例必须断言确定性错误码、零脏写/零越权；任一无真实运行证据即维持 `[需开发]`/`[待验证]`。

### 5.3 E2E-A / B / C 判定口径（冻结）

- **E2E-A（真实成功闭环）**：GUI-P0 → Router（真实入队/领取/回奏）→ 真实执行器（Codex）→ 隔离 Worktree 改码 → 独立测试/审查 → 合法受控合并 → 回奏 `DeliverySummary`。要求全链真实（真实调用、真实 Worktree、真实测试/门禁），仅模拟不得判 A 通过。
- **E2E-B（失败→证据返工）**：注入失败（测试失败/CI 失败/审查不通过）→ 不得放行或伪 PASS → 进入返工并补齐证据 → 复验通过。要求失败可复现、返工证据可核。
- **E2E-C（离线/额度不足或未知/越权不偷跑）**：离线或额度不足/未知消耗 → 确定性拒派或保守占用；越权请求 → 403 且不偷跑；恢复后按规则对账。要求不把未知当 0、不把越权当放行。
- **严格区隔**：离线确定性模拟（`local_deterministic`/fake）与真实 E2E 分别记录；模拟 PASS 不得写为真实 E2E PASS；真实 E2E 未执行须标 `[待验证]`/`[需开发]`。

---

## 6. 冻结结论与后续门禁

1. **本轮落盘**：本文件仅冻结 Phase 2 六项核心接口与不变量（Router 队列/隔离、控制快路径/三态取消、首种真实执行器/原子预算、GUI-P0/DeliverySummary、切片与 E2E 口径），并绑定基线、继承约束与诚实边界。
2. **迁移门禁**：Phase 2 仅新增单份纯追加 `migrations/018_phase2_runtime_router_gui.sql`；落盘前须另签 `TR-P2-MIGRATION-ASSERTIONS-001`，断言覆盖迁移数量 17→18、`001`–`017` 校验和零变化、`router_scope_sessions`/`router_inbox` 表与索引/触发器、`PRAGMA foreign_keys=1` 与 `integrity_check`。
3. **编码准入**：本契约须经 Grok 独立冻结审查通过后方可进入 P2-S1 编码；未通过前所有 Phase 2 能力维持 `[需开发]`。
4. **产品关闭**：Phase 2 完成不等于产品级关闭；真实外部分支保护仍 `DEFERRED_TO_PHASE_6`，真实多设备/计费/热备等维持 `[暂不可行]`/`[待验证]`。
