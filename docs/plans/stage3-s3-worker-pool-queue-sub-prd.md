# 阶段 3 S3 子 PRD：多 Worker 池、离线安全排队与恢复续排

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-005（主）；CORE-003 / 007 / 015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `feat/stage3-s2-worker-daemon-fencing` `3fd48ed458a66aa1180cece0973216ef7ab765df`（ST3-S2 已提交未合入 `main`）；分支 `feat/stage3-s3-worker-pool-queue` |
| 创建时间 / 更新时间 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1/2/3-S1/S2 的证据纪律：`[实测]` 必须附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **v0.2 返工说明**：按 Grok 首轮复审结论，① 容量视图继续用 `_worker_project_ids`，但 `claim-next` 的候选资格改为“请求 `project_id` + actor 为该项目有效 `worker_service`（或 supreme）成员”，不复用租约历史，确保新 Worker 能领第一单；② `claim-next` 先 404/403 再抢写锁，持锁后不调 `_deny`/`_record_rejection`；③ 内核不做 `_idempotent`（外层单独幂等）、跳过集合含 `invalid_lease`、队列路径额外拒非 `ready`、`worker_paused`/`worker_resource_limit_exceeded` 仅作领取前置；④ 入队先角色 403、再幂等回放、再缺键 422，且回放先于重复入队判断；⑤ `poll_once` 持锁只调 `_can_claim_locked()`，禁调 `can_claim()`/`notify_loss()`；⑥ 动作键统一；⑦ 重入队已有活跃 `queued` 则跳过；⑧ 迁移断言为 5 文件 14 行。

## 1. 目标与真实问题

- **用户问题**：ST3-S1 已立住 Fencing Token、单胜者与不可变接力台账，ST3-S2 已立住 Worker 侧自停、锁协议与资源退避，但阶段 3 还剩三个拼图：
  1. 没有**持久化安全等待队列**：全池离线/暂停/超限时，`ready` 任务只能停在原地，缺少“谁先谁后、优先级如何”的可审计顺序；
  2. 没有**成员机容量视图**：无法只读回答“当前哪些 Worker 在线、哪些超限/暂停、还剩多少槽位”；
  3. 没有**恢复续排与自动重入队**：Worker 恢复后不会自动领取；断线回收后任务虽回 `ready`，但队列（若曾排队）不会自动重建。
- **期望结果**：队列是控制面账本（`worker_pool_queue`），优先级 + FIFO 确定性排序；`claim-next` 与既有 `acquire_lease` 共用 Fencing/槽位/单胜者路径；全离线时任务安全留在队列；恢复后自动领取；白名单回收自动重入队并留痕；并发领取不重复派发、不超售。
- **为什么现在做**：这是路线图阶段 3 退出条件“多机并发不超售；旧租约不可覆盖；断线恢复或安全等待”的最后一块可复现工程闭环。
- **不做的后果**：多 Worker 池无确定顺序；恢复后靠人工触发；断线任务无法证明“曾经排队、为何重排”。

## 2. 范围与非目标

### 2.1 本次范围

1. **008 迁移**：新增 `migrations/008_worker_pool_queue.sql`（队列表、部分唯一索引、排序索引、CHECK），同步 5 个既有测试文件的迁移断言（§5.1）；`001`–`007` 原文与校验和零改动。
2. **容量视图**：`GET /api/v1/projects/{project_id}/worker-pool`（在线/暂停/超限/槽位/可领性，只读投影）。
3. **排队账本**：`POST /api/v1/tasks/{task_id}/worker-queue`（入队）、`POST /api/v1/task-worker-queue/{entry_id}/cancel`（取消）、`GET /api/v1/projects/{project_id}/worker-queue`（排队视图）。
4. **任务状态联动**：仅合法 `ready` 任务可入队；任务离开 `ready`（`blocked`/`cancelled`/后续状态）时自动取消活跃排队项，绝不派发非 `ready` 任务。
5. **原子领取**：`POST /api/v1/worker-instances/{instance_id}/claim-next`，复用 `acquire_lease` 内核（Fencing、单胜者、槽位、审计；幂等由 `claim-next` 外层单独处理），并发下同任务至多一个胜者。
6. **自动重入队**：`_reclaim_lease` 白名单路径回写 `ready` 后，若该任务曾由队列派发/排队，自动重建 `queued` 并留痕；非白名单路径不动。
7. **Worker 侧集成**：`WorkerClient.claim_next_queued_task(...)` 与 `WorkerDaemon.poll_once(...)`，严格遵守 ST3-S2 不可重入 `_claim_lock` 协议，既有 `FakeClient` 6 条单测零退化。
8. **测试**：新增 `tests/stage3_worker_pool/`（覆盖 §6）。

### 2.2 明确非目标

- 不改 `001`–`007` 任何字节与校验和；不新增角色枚举、不改五角色 RBAC、不改 `PROJECT_ROLE_CAP`。
- 不改 `TaskRevision.content_hash`、`Task` 既有状态机条目（不新增 lifecycle 值）；排队状态只存在于新表。
- 不改 `acquire_lease` 对外契约（错误码、审计、响应、幂等）；只抽取内部共享内核。
- 不改 `Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot。
- 不实现真实消息推送/长轮询唤醒（`[需开发]`）；`claim-next` 为显式轮询入口。
- 不做跨物理机断电/网络分区实验（`[待验证]`）；不接入真实远端 Git/付费模型。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/008_worker_pool_queue.sql` | 新增（唯一新增迁移） |
| `control_plane/models.py` | 新增 `WorkerPoolQueue` 映射 |
| `control_plane/service.py` | 队列内核、容量视图、领取内核抽取、回收自动重入队、过渡自动出队、权限与审计 |
| `control_plane/schemas.py` | 入队/领取/取消请求模型 |
| `control_plane/api.py` | 5 个新端点 |
| `control_plane/worker/client.py` | `claim_next_queued_task` |
| `control_plane/worker/daemon.py` | `poll_once`（不改变既有 `start/beat/run/stop`） |
| `tests/stage3_worker_pool/` | 新增测试包 |
| 5 个既有测试文件 | 仅迁移断言 7→8 + 文件名 + `schema_version`（§5.1） |

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝 | 视图复用 `worker.discover`（五角色，**不引入新的读取动作键**）；入队/取消新增 `worker.queue.manage` = `{supreme_governor, developer, agent_service}`；领取新增 `worker.pool.claim` = `{supreme_governor, worker_service}`；任务级 404、跨项目 403、单对象统一 404 |
| 租约安全 | `fencing_token == epoch`、单任务/单实例唯一、白名单回收、旧凭证拒绝 | 领取复用 `acquire_lease` 内核，不另起字段/状态；不绕过 003/007 索引 |
| 账本语义 | `revoked`/`expired`、终态自动 `released`、`lease_handoffs` 不可变 | 不新增租约状态；队列行只记 `queued/claimed/cancelled` |
| 状态机 | `TASK_TRANSITIONS` 既有条目、`block`/`cancel` 撤租 reason=`task_transition` | 不新增状态；队列跟随既有过渡自动取消 |
| 迁移纪律 | `001`–`007` 冻结、动态目录断言 | 新增 008；5 个硬断言文件同步 7→8（§5.1）；动态计算文件绝不改回硬编码 |
| 既有单测 | `test_worker_daemon_unit.py` 6 条、FakeClient 仅 4 方法 | `poll_once` 只在显式调用时用；`run()` 与 `beat()` 行为不变 |
| 诚实证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]`；不预填阶段关闭 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `acquire_lease` 已含 Fencing/单胜者/槽位/审计 | `[实测]`：ST3-S1/S2 代码与回执 | 抽取 `_acquire_lease_locked` 内核，保持对外行为逐字一致 |
| `worker_instances` 有 `status`/`last_metrics`/`last_heartbeat_at` | `[实测]` | 容量视图只读这些真实列，不虚构状态 |
| `_worker_project_ids` 以租约历史定义项目可见性 | `[实测]` | **仅容量视图沿用**该可见性；`claim-next` 候选资格不复用它（见 §5.5） |
| `RECLAIM_TASK_RESET_REASONS` 白名单与 `task_transition` 撤租 | `[实测]` | 重入队只在白名单且 `task.lifecycle_status` 回写 `ready` 时触发 |
| 任务 `priority` 默认 `P2` | `[实测]`：`schemas.py` | 入队校验 `{P0,P1,P2,P3}`；非法 422 `invalid_queue_priority` |
| SQLite 写锁可用“首条写语句”抢锁 | `[实测]`：ST3-S2 并发冒烟 | `claim-next` 在 **404/403 与归属校验完成之后**，才由事务里的首条写语句抢锁；**持锁后不调用 `_deny`/`_record_rejection`**；`database is locked` 映射 409 `lease_conflict` |
| 既有 5 个迁移断言文件可同步 | `[实测]`：§5.1 已逐行定位 | S3-02 全仓再检索一次，漏改即回归失败 |

## 5. 功能与流程

### 5.1 数据模型（008）

`worker_pool_queue`：

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT PK | `WPQ-<uuid>` |
| `project_id` | TEXT NOT NULL | 项目隔离 |
| `task_id` | TEXT NOT NULL | 任务 |
| `revision_id` / `revision_no` | TEXT / INTEGER NOT NULL | 入队时的当前 Revision |
| `priority` | TEXT NOT NULL | `P0`–`P3`（来自 `task.priority`） |
| `status` | TEXT NOT NULL | `queued` / `claimed` / `cancelled` |
| `enqueued_at` | TEXT NOT NULL | 首次入队时间（重入队保留原时间？见 §5.6：**保留原 `enqueued_at` 以维持 FIFO 公平**，另记 `last_requeue_at`） |
| `claimed_lease_id` / `claimed_by_worker_id` | TEXT | 领取事实 |
| `cancel_reason` | TEXT | `task_transition:<transition>` / `manual_cancel` |
| `requeue_count` | INTEGER NOT NULL DEFAULT 0 | 重入队次数 |
| `last_requeue_reason` / `last_requeue_at` | TEXT | 最近一次重入队原因/时间 |
| `created_by` | TEXT NOT NULL | 入队 Actor |
| `version` | INTEGER NOT NULL DEFAULT 1 | CAS |

约束与索引：

- `CHECK (status IN ('queued','claimed','cancelled'))`
- `CHECK (priority IN ('P0','P1','P2','P3'))`
- **部分唯一索引**：`CREATE UNIQUE INDEX uq_pool_queue_queued_task ON worker_pool_queue(task_id) WHERE status='queued';`（同任务至多一条活跃 `queued`）
- 排序索引：`(status, priority, enqueued_at, id)`
- 追加不可变：`claimed`/`cancelled` 行不允许改回 `queued`；重入队一律**新增行**（保留完整历史），由应用层保证（不新增触发器，避免与 ST3-S1 handoff 触发器风格混淆；S3-03 复核若有滥用风险再评估）。

迁移断言同步（**7→8，5 个文件共 14 行**，逐文件逐行）：

| 文件 | 需改内容 |
|---|---|
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | `== 7`→`8`；文件名列表加 `008_worker_pool_queue`；`schema_version == "008_worker_pool_queue"` |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 同上（列表 + 数量 + schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 同上（列表 + 数量 + schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 仅数量 `== 7`→`8` 与 `schema_version`（无列表） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 列表 + 数量 + schema |

- `tests/stage1/test_migrations.py`、`test_restart.py`、`test_worker_service.py`、`test_admission_dispatch.py`、`scripts/stage1_checks.py` 保持动态，绝不改回硬编码。
- `/health`：`migrations == 8`、`schema_version == "008_worker_pool_queue"`。

### 5.2 容量视图（只读）

`GET /api/v1/projects/{project_id}/worker-pool`，动作键 `worker.discover`；项目不存在 404，非成员/无权 403；`supreme_governor` 免成员但结果仍按该项目过滤。

返回 `items`（每个 worker 仅当 `project_id ∈ _worker_project_ids(worker.id)` 时出现；`supreme_governor` 亦按该过滤，不凭空列出无租约历史 Worker）：

```text
worker_id, name, status(online/offline), owner_actor_id, capabilities,
resource_limits, active_leases, slots_total, slots_remaining,
instances: [{instance_id, status, online, paused, resource_exceeded,
             last_heartbeat_at, effective_limits}],
eligible: bool, unavailable_reason: worker_offline|worker_paused|
             worker_resource_limit_exceeded|slot_exhausted|no_instances|null
```

判定完全复用真实列与既有函数语义（`_effective_limits`、`_limit_violations`、心跳新鲜度）；不写入、不注册、不心跳。**冷启动可见性**：仅列 `project_id ∈ _worker_project_ids(worker.id)` 的 Worker；新注册、尚无租约历史的 Worker 不出现在容量视图（由 QUEUE-01 覆盖）。

### 5.3 入队

`POST /api/v1/tasks/{task_id}/worker-queue`，动作键 `worker.queue.manage`（`developer`/`agent_service`/`supreme_governor`）。

请求：`{"expected_revision_no": n, "idempotency_key"（Header 必填）, "priority" 可选（默认 `task.priority`）}`。

校验顺序（全部失败均不落库）：

1. 任务不存在 → 404 `not_found`；
2. `actor` 非成员/无 `worker.queue.manage` → 403 `forbidden`（**角色 403 必须先于缺键 422**，保证 worker 不带键也是 403）；
3. 若请求带 `Idempotency-Key`：**先命中 `_idempotent`**——同键同体回放 200（即使任务已不可入队，也回放原响应）；同键不同体 409 `idempotency_conflict`；
4. 缺 `Idempotency-Key` → 422 `idempotency_key_required`（仅在角色已通过后判定）；
5. `expected_revision_no != task.current_revision_no` → 409 `stale_revision`；
6. `task.lifecycle_status != "ready"` 或 `execution_status != "pending"` → 409 `task_not_queueable`；
7. 存在活跃租约 → 409 `active_lease_exists`；
8. 当前 Revision 无 admitted 准入或无子 PRD → 409 `dispatch_not_ready`（复用 gate 语义）；
9. `priority ∉ {P0,P1,P2,P3}` → 422 `invalid_queue_priority`；
10. 已有 `queued` 记录 → 409 `duplicate_queue_entry`（**必须在幂等回放之后判定**，成功回放不得变成 409）。

成功：新增 `queued` 行，写 `worker.pool.enqueued` 审计与 task_event；响应 `{"entry": {...}}`。

### 5.4 任务状态联动（自动出队）

在 `_transition_task_core` 更新任务成功之后、审计之前：

- 若 `transition ∈ {block, cancel}`，或结果 `lifecycle_status != "ready"`：把该任务所有 `status='queued'` 行置 `cancelled`，`cancel_reason="task_transition:<transition>"`，写 `worker.pool.cancelled` 审计与 task_event。
- 幂等：无活跃排队项则跳过；不影响既有 `lease.revoked`（`task_transition`）与任务三字段更新顺序（回收仍只处置 Attempt）。
- `reopen`（回到 `ready`）**不自动入队**（需显式入队，避免隐式派单）；如需恢复续排，由 `reopen` 后人工/规划器入队。

### 5.5 原子领取 `claim-next`

`POST /api/v1/worker-instances/{instance_id}/claim-next`，动作键 `worker.pool.claim`（`{supreme_governor, worker_service}`），body：`{"project_id", "ttl_seconds" 可选, "max_candidates" 可选（1–10，默认 5）}`，Header `Idempotency-Key` 必填。

**候选资格（冷启动可达）**：候选范围由请求的 `project_id` 决定，要求当前 actor 是该项目的有效 `worker_service` 成员（或 `supreme_governor`）；**严禁复用 `_worker_project_ids`（租约历史）**，否则新注册、尚未领过租约的 Worker 无法领到第一单（QUEUE-02 必须可达）。

**写锁顺序（防跨项目 403 自锁）**：

1. 先完成只读校验：`_require(WorkerInstance)` → 404；`_authorize("worker.pool.claim", project_id)` → 403；actor 项目成员、Worker 与实例归属校验 → 403；
2. 全部通过后，事务首条写语句抢写锁（沿用 ST3-S2 等价 `BEGIN IMMEDIATE` 机制）；
3. **持写锁之后严禁调用 `_deny` 或 `_record_rejection`**（二者另开会话写审计，会与主 session 写锁自锁）；后续拒绝一律直接抛 `DomainError`，由外层统一记录拒绝。

**幂等分层**：`claim-next` 在入口处用自身 `Idempotency-Key`（scope：`worker.pool.claim:<project_id>:<worker_id>:<instance_id>`）做一次 `_idempotent`；**`_acquire_lease_locked` 内核绝不再用同一 key 做第二次幂等**（否则多候选扫描会变成 `idempotency_conflict`）。同键同体回放原响应，不同体 409。

**领取流程**：

1. 实例校验：不存在/不属于该 Worker/非 online/心跳过期 → 409 `worker_unavailable`；实例或 Worker 暂停 → 409 `worker_paused`；指标超限 → 409 `worker_resource_limit_exceeded`；槽位用尽 → 409 `resource_slot_exceeded`。以上四类仅用于 `claim-next` 前置，**不改变 `acquire_lease` 既有的 `worker_offline`/`resource_exceeded`**。
2. 选候选：`status='queued'` 且 `project_id == 请求 project_id`，按 `priority, enqueued_at, id` 升序取前 `max_candidates`。
3. 逐条尝试 `_acquire_lease_locked(session, ...)`：与 `acquire_lease` 同一内核（Fencing、单胜者、槽位、审计、响应），但**队列路径额外要求 `task.lifecycle_status == "ready"`**（非 ready 仅跳过、不派发；不改 `acquire_lease` 允许 `running` 的既有语义）。
4. 成功：队列行置 `claimed`（`claimed_lease_id`/`claimed_by_worker_id`/`version+1`），写 `worker.pool.claimed` 审计与 task_event，返回 `{"claimed": {lease, attempt, entry}}`。
5. 跳过集合（继续下一条）：`lease_conflict`、`invalid_lease`、`stale_epoch`、`stale_fencing_token`、`task_not_queueable`、`not_found`（任务/Revision 已失效）。
6. 全部失败 → 200 `{"claimed": null, "reason": "empty"}`；`database is locked` → 409 `lease_conflict`（不 500）。

并发保证：同任务唯一 active 租约（003/007 索引）+ 队列行 CAS + 显式写锁；每个排队任务至多一个 Worker 赢得。

### 5.6 断线回收自动重入队

在 `_reclaim_lease` 内、任务回写 `ready` 之后（仅白名单 `RECLAIM_TASK_RESET_REASONS` 且回收前 `lifecycle_status == "running"`）：

- 查找该任务最近一条 `status='claimed'` 且 `claimed_lease_id == lease.lease_id` 的队列行；
- 存在则新增一条 `queued` 行：`priority` 继承原行、`enqueued_at` **继承原行**（保持 FIFO 公平）、`requeue_count = 原行 + 1`、`last_requeue_reason = reason`、`last_requeue_at = now()`；
- **幂等保护**：若该任务已存在活跃 `queued` 行（重入队竞态），**跳过插入**，绝不触发部分唯一索引冲突导致 `_reclaim_lease` 整笔回滚；`requeue_count` 不递增。
- 写 `worker.pool.requeued` 审计与 task_event；原 `claimed` 行保留不改（历史）。
- `task_transition`/`revision_superseded` 等非白名单路径：**不重入队**、不改任务三字段、不改队列。

### 5.7 WorkerClient / WorkerDaemon

- `WorkerClient.claim_next_queued_task(instance_id, *, project_id, ttl_seconds=None, max_candidates=None, idempotency_key)`：`POST /api/v1/worker-instances/{id}/claim-next`；返回 `{"claimed": ... | None, "reason": ...}`；错误沿用 `WorkerClientError`。
- `WorkerDaemon.poll_once(*, project_id, ttl_seconds=None, max_candidates=None)`：持有 `_claim_lock` 时**只调用内部 `_can_claim_locked()`**，**禁止调用会再次取锁的 `can_claim()` 或 `notify_loss()`**；调用 `client.claim_next_queued_task`；成功写 `active_lease`（结构同 `claim`）；`lease_conflict`/`resource_slot_exceeded`/空队列 → 结构化返回、不置 abort；失租码 → 锁内 `_abort_locked(...)`，`on_abort` 在**释放锁之后**执行；`worker_paused` 等非 `LOSS_CODES` 不置 abort。**`start`/`beat`/`run`/`stop` 不调用 `poll_once`**，保持既有 `FakeClient` 6 条单测零退化。
- `run()` 不自动 poll（保持既有行为）；调用方显式 `poll_once`。

### 5.8 取消与排队视图

- `POST /api/v1/task-worker-queue/{entry_id}/cancel`：`worker.queue.manage`；仅 `queued` 行可取消（`claimed` → 409 `entry_not_cancellable`）；项目隔离同任务级（单对象跨项目 404）；写 `worker.pool.cancelled` 审计（`manual_cancel`）。
- `GET /api/v1/projects/{project_id}/worker-queue`：`worker.discover`；只返回 `queued` 行，按 `priority, enqueued_at, id`；只读投影（含 `requeue_count`/`last_requeue_reason`）。

## 6. 验收标准

### 6.1 功能验收

- [ ] MIG-01：8 份迁移、`008_worker_pool_queue`、`schema_version` 正确；5 个硬断言文件同步；动态文件仍动态。
- [ ] QUEUE-01：容量视图准确反映在线/暂停/超限/槽位；无租约历史 Worker 不出现；跨项目 403。
- [ ] QUEUE-02：全池离线时入队成功且任务保持 `ready`；**新注册、无租约历史的 Worker** 上线后 `claim-next` 可领取（候选资格基于项目成员而非 `_worker_project_ids`）并按 Fencing 执行。
- [ ] QUEUE-03：同优先级按 `enqueued_at,id` FIFO；不同优先级 `P0` 先于 `P3`。
- [ ] QUEUE-04：断线回收后自动重入队（`requeue_count+1`、`last_requeue_reason`、审计、task_event），新 Worker 接力 `fencing_token` 递增且 `lease_handoffs` 1 条；**已有活跃 `queued` 时跳过插入、不重复递增**。
- [ ] QUEUE-05：双 Daemon 并发 `claim-next`：每个任务恰 1 个胜者、另一 Worker 取到不同任务或空队列；DB 无重复 active、无超售。

### 6.2 负向验收

- [ ] 跨项目/非成员：入队/取消/视图 403 或 404（单对象统一 404）。
- [ ] 非法角色：worker **不带 `Idempotency-Key`** 入队 → 403（角色 403 先于缺键 422）；developer 领取 → 403。
- [ ] 重复入队 409 `duplicate_queue_entry`；同键不同体 409 `idempotency_conflict`；幂等回放 200（回放先于重复判断）。
- [ ] 非 `ready`/有活跃租约/无准入/无子 PRD → 对应 409；非法 priority → 422。
- [ ] 领取候选跳过：`invalid_lease`/`lease_conflict`/`stale_*` 仅跳过继续；非 `ready` 候选不被派发。
- [ ] `block`/`cancel` 后活跃排队项变 `cancelled`，且不会被任何 Worker 领取。
- [ ] 暂停/超限/槽位用尽 Worker 调 `claim-next` → 对应 409，不产生租约。
- [ ] 空队列 → 200 `{"claimed": null}`，不崩溃、不置 abort。

### 6.3 工程证据标准

```text
入队 → worker_pool_queue(queued) → claim-next → acquire_lease(Fencing)
→ task_event/audit(worker.pool.*) → lease_handoffs（接力时）→ 执行/验收交付
```

- 测试命令：`python -B -m pytest -p no:cacheprovider tests/stage3_worker_pool -v`；回归见任务计划 §3。
- 审查者：Grok（只读、独立实例）。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| 008 迁移会打破 5 个迁移断言文件 | 既有 154 项回归失败 | 哦鲸鲸 | S3-02 逐行同步并全仓复查；动态文件不动 |
| `claim-next` 与 `acquire_lease` 内核抽取 | 可能改变既有错误码/审计 | 哦鲸鲸 | 抽取后对 `acquire_lease` 做原契约回归（128/154 既有用例） |
| 队列重入队保留原 `enqueued_at` | FIFO 公平 vs 新时间戳 | 哦鲸鲸 | 契约取“保留原时间 + `last_requeue_at`”，Grok 已确认；已有活跃 `queued` 时跳过插入 |
| `claim-next` 候选资格 | 若误用租约历史，新 Worker 永远领不到第一单 | 哦鲸鲸 | 候选基于请求 `project_id` 的 `worker_service` 成员；QUEUE-02 守护 |
| 写锁后审计 | `_deny`/`_record_rejection` 另开会话会与主 session 自锁 | 哦鲸鲸 | 先 404/403 再抢锁；锁内只抛 `DomainError` |
| 队列无 push 通知 | 恢复领取依赖显式 `poll_once` | 团队 | `[需开发]`；本切片不实现真实推送 |
| 跨物理机断电/网络分区 | 队列恢复真实验证受限 | 环境 | `[待验证]` |
| 既有 `FakeClient` 6 条单测 | 若 `poll_once` 侵入 `run()` 会退化 | 哦鲸鲸 | `run()` 不变；`poll_once` 显式调用 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST3-S3-01）；代码与迁移在 S3-02 起执行 |
| 测试与结果 | 本批未跑 pytest；仅文档检查（见任务计划 §6） |
| 合并链接 / SHA | 无（未提交、未推送） |
| 未完成项 | 全部实现、迁移、测试与 Grok 复核 |
| 阻塞原因 | 无（等待 ST3-S3-01 契约准入） |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：008 队列模型、容量视图、入队/取消、状态联动、claim-next、回收重入队、Worker 侧集成与用例 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：claim-next 冷启动候选资格、写锁顺序、内核幂等分层与 `invalid_lease`、入队顺序、poll_once 锁协议、动作键统一、重入队幂等、迁移断言 14 行 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：§4 假设表写锁句改为 404/403 后抢锁且持锁禁审计；文首第③点前置码改 `worker_resource_limit_exceeded`；全文悬空节号引用统一为 `§5.1` | 待三次准入；不改变现有实现 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE（CORE-005 主；003/007/015 支撑）与阶段 3 路线
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、资源与租约边界已确认（新增两个动作键，不新增角色）
- [x] 非目标明确（不新增 lifecycle、不绕过 Fencing、无推送）
- [x] 正常、失败、异常路径均有可执行验收（§5–§6）
- [x] 工程证据链可采集（队列行 + worker.pool.* 审计/task_event + handoff）
- [x] 迁移断言 5 文件清单与源码行号需 Grok 复核确认（§5.1，共 14 行）

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S3-01 评审 | — |
| 治理批准（如需要） | 所有者 | 无额外产品取舍 | — |