# 阶段 3 S1 子 PRD：多 Worker 并发防超售、租约 Fencing Token 与断线安全接力

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.4（Grok 第 3 轮放行后 CON-03 补注；已准入开发） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-005（主）；CORE-003 / 007 / 015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `main` `ebbdb8cb38125013888507f6ad04bb424614d2b3`（PR #10，阶段 2 S1–S5 已合入）；分支 `feat/stage3-s1-worker-fencing-handoff` |
| 创建时间 / 更新时间 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1/2 的证据纪律：`[实测]` 必须附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **v0.2 返工说明**：按 Grok 首轮复审结论，① 保留既有租约状态 `revoked`/`expired`，不新造 `reclaimed`；恢复并完整列出 `new_boot`、`task_transition` 等既有原因；② `FEN-06` 拆为两条可达路径，并写明 `epoch` 先于租约状态的判定顺序；③ `create_delivery` 严格沿用既有四步校验，fencing 三步后置；④ 三处迁移断言同步为 7 份（数量 + 文件名 + `schema_version`）；⑤ `lease.handoff.read` 角色集合与 `handoff_reason` 取值规则写死。

> **v0.3 返工说明**：按 Grok 第 2 轮复审结论，① 任务 `running → ready` 回写严格限定在白名单 `{worker_offline, worker_paused, resource_exceeded, lease_expired, new_boot, manual_revoke}`，`task_transition` 与 `revision_superseded` 只处置 Attempt、绝不改任务的 `lifecycle_status`/`execution_status`/`version`，并固定“先判定当前 active 租约、后改租约状态”的顺序；② 统一 `succeeded` Attempt 语义，`HOF-06` 只表示被接管后的 `attempt_superseded`，“handoff 写出前仍可交付 200”只由 `HOF-12` 承载；③ §2.3 三处迁移断言表述与文首/§7/任务计划完全对齐。

## 1. 目标与真实问题

- **用户问题**：阶段 1/2 已有租约的 `epoch` 单调计数与“单任务单活、单实例单活”唯一索引，但存在三个真实缺口：
  1. 旧 Worker 掉线后重新上线（僵尸复活）时，系统没有“旧 Attempt 的编辑/交付权已被永久吊销”的硬判据；理论上旧 Worker 仍可能用旧 Attempt 抢先交付；
  2. 心跳超时、暂停、资源超限、租约到期只把租约置 `revoked`/`expired`，**不处置 Attempt、不把任务放回可接力队列、不记录任何接力事实**，其他 Worker 无法证明“我是接谁的班”；
  3. `epoch` 虽已单调，但未作为显式 fencing token 对外承诺，也没有可审计、不可变的交接台账。
- **期望结果**：任务级单调递增 fencing token 成为唯一写权限凭证；被取代的租约与 Attempt 在任何写入口被硬拒绝；断线后任务进入可接力状态，新 Worker 接力时生成新 token/新 Attempt 并在不可变 `lease_handoffs` 留痕；并发争抢绝不超售。
- **为什么现在做**：阶段 3 的主题是“多 Worker 协作”，跨机/多实例并发与断电接力是其第一道硬门槛；不先立住 fencing 与接力账本，后续阶段 4 的多模块并发、阶段 6 的组织/资源治理都会建在流沙上。
- **不做的后果**：旧 Worker 复活可覆盖新成果；掉线任务只能人工干预，无法证明“谁接的班、接的是哪一次失败”；并发场景无判据，只能靠口头约定。

## 2. 范围与非目标

### 2.1 本次范围

1. **Fencing Token**：`execution_leases`、`execution_attempts` 新增 `fencing_token`（整数，任务级严格单调递增，与既有 `epoch` 同值同步），唯一索引与单调触发器硬保证不重不降；租约响应显式返回 `fencing_token`。
2. **旧凭证拒绝矩阵**：续约、释放、Attempt 状态上报、受控交付四处写入口的精确拒绝码与优先级（见 §5.3）。
3. **并发硬约束**：同任务并发争抢恰 1 胜者；实例级单活；Worker 级 `slots` 计数不超售（见 §5.4）。
4. **安全回收与接力**：心跳超时 / 实例暂停 / 实例离线 / 资源超限 / 租约到期触发回收；Attempt 处置、任务回可接力状态、`lease_handoffs` 不可变留痕、新租约接力（见 §5.5）。
5. **只读查询**：任务级接力历史列表、单对象直查、任务接力/等待状态投影（见 §5.6）。
6. **顺手技术债**：`control_plane/intent.py` 幂等并发恢复收紧为 `isinstance(exc.orig, sqlite3.IntegrityError)` + 精确约束名（见 §5.7）。
7. **迁移**：新增 `migrations/007_worker_fencing_handoff.sql`（唯一新增迁移），并同步三处既有迁移计数的测试断言。

### 2.2 明确非目标

- 不新增角色枚举，不改五角色 RBAC、不改 `PROJECT_ROLE_CAP`。
- 不改 `TaskRevision.content_hash` 算法与 `TaskRevision` 唯一约束。
- 不改 `migrations/001`–`006` 任何字节与校验和；不重建既有表。
- 不实现实例级多槽位 `N>1`（见 §7 待裁决项；本切片实例槽位恒为 1）。
- 不接真实远端 Git/GitHub、不推送、不发真实群聊、不发起付费模型调用。
- 不做跨物理机断电实验、不做 27 项 `tests/stage1_worker` TCP 用例的新增真实网络验证。
- 不改 `Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/007_worker_fencing_handoff.sql` | 新增（列、索引、触发器、`lease_handoffs` 表） |
| `control_plane/models.py` | 新增 `fencing_token` 字段映射与 `LeaseHandoff` 模型 |
| `control_plane/service.py` | 租约分配/续约/释放/回收/接力、`transition_attempt` 校验、状态投影、审计与 task_event |
| `control_plane/cabinet.py` | `create_delivery` 增加可选 `fencing_token` 与“被接管 Attempt”硬拒绝 |
| `control_plane/schemas.py` | 租约类请求新增可选 `fencing_token`；交付请求新增可选 `fencing_token` |
| `control_plane/api.py` | 三个只读端点；错误码透传（既有机制） |
| `control_plane/intent.py` | 幂等并发恢复收紧（§5.7） |
| `tests/stage3_worker_fencing/` | 新增测试包 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py`、`tests/stage2_cabinet/test_git_merge_cabinet.py`、`tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 三处同步改迁移断言：数量 6 → 7、显式七份文件名（含 `007_worker_fencing_handoff`）、`schema_version == "007_worker_fencing_handoff"`；不改业务断言 |

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、测试员受限 | 新增动作键 `lease.handoff.read`；任务级先 `_require` → 404，再 `_authorize` → 403；单对象不存在/跨项目统一 404；不新增角色 |
| 账本与状态语义 | 唯一事实源、TaskRevision 不可变、旧租约失效 | fencing 与 `epoch` 同值；旧凭据拒绝码沿用既有 `stale_epoch`/`lease_revoked`/`lease_expired`；`lease_handoffs` 追加不可变；不回写历史 Attempt 的成功结论 |
| Git 与合并 | 独立 Worktree/分支、基线 SHA、M 分级 | 本切片不触碰合并流程；交付入口仅增加 fencing 校验，不改 SHA/分支规则 |
| 独立验收 | 工部不得自批，刑部独立证据 | 本切片测试独立在 `tests/stage3_worker_fencing/`，由 Grok 独立复核；不自我认证 |
| 模型与额度 | D1–D4 准入、账号授权、未知额度不当无限 | 不改 `admission.py` 决策语义；仅复用其 Worker 候选/槽位口径 |
| GUI / 视觉 | 状态语义独立于品牌色 | 不改 `control_plane/web` |
| 安全与隐私 | 不记录长期密钥、最小权限、审计 | 不打印 token/凭据；新增审计只含 ID/原因码/计数 |
| 资源硬限 | CPU/RAM/磁盘/并发上限、可暂停共享 | Worker 级 `slots` 计数继续权威；实例级恒 1；新增 `resource_slot_exceeded` 保留原码 |
| 阶段 1 租约不变量 | owner 校验、资源完整性、host/process 指标分离、心跳 CAS、重启资格、旧写口 409 `lease_required` | 全部保留；fencing 只叠加，不替换 epoch 语义 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `epoch` 已按任务单调递增且绑定 attempt | `[实测]`：`service.py` `acquire_lease` 内 `MAX(epoch)+1` 并写入 attempt/lease | 若并发下仍可重号，退回 007 唯一索引 + `BEGIN IMMEDIATE` 双重保证 |
| 单任务/单实例 active 唯一由部分唯一索引保证 | `[实测]`：`003` 中 `uq_active_lease_per_task`、`uq_active_lease_per_instance` | 若索引被并发绕过，补 `BEGIN IMMEDIATE` 与重试 |
| SQLite WAL + `busy_timeout=5000` | `[实测]`：`db.py` PRAGMA | 并发测试若出现 `database is locked`，以短退避重试并如实记录 |
| SQLAlchemy 事务可用 `BEGIN IMMEDIATE` | `[待验证]`：需在 S1-02 以 `session.connection().exec_driver_sql` 或隔离级别实测 | 不可行则退化为重试 + 唯一索引兜底，并在交付说明标注 |
| 既有 108 项可零退化 | `[文档依据·未实测]`：PR #10 合入后主线回执 108/108 | 任何退化必须修复后重跑全套并给出命令与计数 |
| 三处迁移断言可安全 retrofit 为 7 | `[实测]`：`tests/stage2_xingbu`、`tests/stage2_cabinet`、`tests/stage2_mvp_e2e` 各一处 | 若还有其他硬编码计数，S1-02 全仓检索并统一，禁止漏改 |

## 5. 功能与流程

### 5.1 数据模型（007 迁移）

新增列（均为 `ALTER TABLE ... ADD COLUMN`，不改旧表定义）：

- `execution_leases.fencing_token INTEGER`
- `execution_attempts.fencing_token INTEGER`

回填与约束：

1. `UPDATE execution_leases SET fencing_token = epoch WHERE fencing_token IS NULL;`
2. `UPDATE execution_attempts SET fencing_token = lease_epoch WHERE fencing_token IS NULL;`
3. `CREATE UNIQUE INDEX uq_lease_fencing_token ON execution_leases(task_id, fencing_token);`
4. `CREATE UNIQUE INDEX uq_attempt_fencing_token ON execution_attempts(task_id, fencing_token);`
5. 单调触发器：`BEFORE UPDATE OF fencing_token ON execution_leases WHEN NEW.fencing_token <= OLD.fencing_token` → `RAISE(ABORT, 'fencing_token must increase')`；attempt 表同理。
6. 新值与 `epoch`/`lease_epoch` 写入时保持相等；若实现需要分离，必须在 S1-02 明确并补一致性断言（默认不分离）。

新表 `lease_handoffs`（追加不可变）：

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT PK | `HOF-<uuid>` |
| `project_id` | TEXT NOT NULL | 项目隔离 |
| `task_id` | TEXT NOT NULL | 任务 |
| `revision_id` | TEXT NOT NULL | 交接时任务当前 Revision |
| `from_lease_id` | TEXT | 被回收租约（可能为空，表示从未持有） |
| `from_attempt_id` | TEXT | 被回收 Attempt（可空） |
| `from_fencing_token` | INTEGER | 旧凭证（可空） |
| `to_lease_id` | TEXT NOT NULL UNIQUE | 新租约 |
| `to_attempt_id` | TEXT NOT NULL UNIQUE | 新 Attempt |
| `to_fencing_token` | INTEGER NOT NULL | 新凭证 |
| `handoff_reason` | TEXT NOT NULL | 闭集原因码，见下 |
| `handoff_reason_detail` | TEXT | 原始原因文本；人工撤销时为 `lease.revoke` 传入的自由文本，系统自动原因为空 |
| `reclaimed_at` | TEXT | 旧租约回收时间（可空） |
| `handed_off_at` | TEXT NOT NULL | 新租约获取时间 |
| `created_by` | TEXT NOT NULL | 接力 Actor |

`handoff_reason` 闭集（与 `control_plane/service.py` 实际写入的 `revoked_reason`/过期原因逐一对照）：

| 来源（实测） | `handoff_reason` |
|---|---|
| `_sweep` 心跳超时、显式 offline | `worker_offline` |
| `_set_instance_status` 暂停 | `worker_paused` |
| 心跳资源超限 | `resource_exceeded` |
| `_sweep` TTL 到期（lease `expired`） | `lease_expired` |
| `register_worker_instance` 新 boot 接管旧实例 | `new_boot` |
| `block` / `cancel` 过渡撤租 | `task_transition` |
| 新 Revision 取代旧租约 | `revision_superseded` |
| 人工 `revoke_lease`（自由文本 reason） | `manual_revoke`（原文进 `handoff_reason_detail`） |

约束与触发器：

- `CHECK (from_fencing_token IS NULL OR from_fencing_token < to_fencing_token)`
- `CHECK (handoff_reason IN ('worker_offline','worker_paused','resource_exceeded','lease_expired','new_boot','task_transition','revision_superseded','manual_revoke'))`
- `CHECK (handoff_reason_detail IS NULL OR length(handoff_reason_detail) <= 200)`
- `UNIQUE(task_id, to_fencing_token)`、`UNIQUE(task_id, to_lease_id)`
- `BEFORE UPDATE` / `BEFORE DELETE` → `RAISE(ABORT, 'lease_handoffs is append-only')`
- 索引：`(task_id, handed_off_at)`、`(project_id, handed_off_at)`

说明：`lease.revoke` 的 `reason` 是 API 自由文本（`LeaseRevoke.reason` 仅要求 `min_length=2`），闭集无法穷举，故以 `manual_revoke` 归类并把原文写入 `handoff_reason_detail`，避免接力落表被 CHECK 拒绝，同时保留完整溯源。

迁移断言：`/health` 返回 `migrations == 7`、`schema_version == "007_worker_fencing_handoff"`；动态目录断言排序后正好 `001`–`007` 七份。

### 5.2 正常路径（Fencing 分配）

1. Worker 通过调度门禁后调用 `POST /api/v1/tasks/{task_id}/leases`。
2. 事务内（`BEGIN IMMEDIATE`）校验：任务当前 Revision、实例在线且未被取代、无同任务 active 租约、无同实例 active 租约、资源上限完整、`slots` 未用尽、指标未超限。
3. 取 `MAX(fencing_token)+1`（同时作为 `epoch`），创建 Attempt（`pending`）与 Lease（`active`），写 `lease.acquired` 审计（载荷含 `fencing_token`）。
4. 响应：`{"lease": {... "epoch": k, "fencing_token": k ...}, "attempt": {... "lease_epoch": k, "fencing_token": k ...}}`。
5. 若任务存在“上一次已被回收的 Attempt/Lease”，同事务写 `lease_handoffs`（`from_*` 取最近一次回收事实，`to_*` 取本次），并按上表映射 `handoff_reason`（人工撤销的原文写入 `handoff_reason_detail`），同时写 `lease.handoff` 审计与 `lease.handoff.recorded` task_event。首次领取（无被回收前序）不写 handoff。

### 5.3 旧凭证拒绝矩阵（写死，无歧义）

**统一判定顺序（`_active_lease` 既有实现，`[实测]`）**：

1. `lease.epoch != epoch` → 409 `stale_epoch`（**先判凭证**）
2. `lease.status == "revoked"` → 409 `lease_revoked`
3. `lease.status != "active"`（含 `expired`、`released`）→ 409 `lease_expired`
4. `expires_at <= now` → 409 `lease_expired`

因此“撤租后携带正确 `epoch` 续约/释放”必须返回 `lease_revoked`，不会被 `stale_epoch` 抢先；只有 `epoch` 确实不匹配时才返回 `stale_epoch`。

| 写入口 | 请求携带 | 判定顺序 | 拒绝码 | HTTP |
|---|---|---|---|---|
| `renew` / `release` | `epoch`（= fencing） | 上表 1 → 2 → 3 → 4 | `stale_epoch` / `lease_revoked` / `lease_expired` | 409 |
| `renew` / `release` | 可选 `fencing_token` | 先校验可选 token 若与 `epoch` 不同 → 422；之后同上 | `validation_error` + 既有码 | 422 / 409 |
| `transition_attempt` | `lease_id` + `lease_epoch` | 缺租约参数 → `lease_required`；`_active_lease` 1 → 2 → 3 → 4；随后 Attempt 状态机不接受（已 `failed`）→ `invalid_attempt_transition` | 见左 | 409 |
| `POST /tasks/{id}/git-deliveries` | 未传 `fencing_token` | ① `revision_id/revision_no` 非当前 → `stale_revision`；② attempt 不存在或不属于本任务 → `not_found`；③ attempt 所属 Revision 非当前 → `attempt_mismatch`；④ `attempt.status != "succeeded"` → `attempt_not_ready`；⑤ 存在 `lease_handoffs.from_attempt_id = attempt.id` → `attempt_superseded` | 见左 | 409 / 404 |
| 同上 | 传了 `fencing_token` | ①–④ 与左列完全相同；⑤ 被接管 → `attempt_superseded`；⑥ token 与 `attempt.fencing_token` 不等 → `stale_fencing_token` | 见左 | 409 / 404 |

**兼容与阻断的硬边界**：

- **顺序不可前移**：`create_delivery` 既有四步（`stale_revision` → `not_found` → `attempt_mismatch` → `attempt_not_ready`）永远先执行，fencing 两步（`attempt_superseded` → `stale_fencing_token`）只在四步全部通过后才可能触发；不存在“用 fencing 抢先改变既有 404/409 语义”的情况。
- **未传 `fencing_token` 的兼容**：未被接管且 `succeeded` 的 attempt 继续 200（既有 108 项与阶段 2 交付用例零退化）。
- **被接管的旧 Attempt**：即使 `status == "succeeded"`，也一律 409 `attempt_superseded`，与是否传 token 无关。
- **已回收但未被接管的 Attempt**：`pending`/`running` 在回收处置时已置 `failed`，由第 ④ 步拦截为 409 `attempt_not_ready`（不会走到 `attempt_superseded`/`stale_fencing_token`）；已 `succeeded` 的 Attempt **不被改写**，若尚未被接管仍可交付，见 `HOF-12`。
- **`HOF-06` 与 `HOF-12` 分工**：`HOF-06` **只表示**「已被新 Worker 接管（`lease_handoffs.from_attempt_id` 已写出）之后，旧 Attempt 调用 `deliver` → 409 `attempt_superseded`」；「回收后、下一次 `acquire_lease` 写出 handoff 之前，已 `succeeded` 的旧 Attempt 仍可交付 200」**只在 `HOF-12`** 定义，不得在 `HOF-06` 中表述。

### 5.4 并发硬约束

| 约束 | 机制 | 失败码 |
|---|---|---|
| 同任务单活租约 | 事务内查 active + `uq_active_lease_per_task` + `BEGIN IMMEDIATE` | 409 `lease_conflict` |
| 实例级单活（槽位恒 1） | 事务内查实例 active + `uq_active_lease_per_instance` | 409 `lease_conflict` |
| Worker 级并发上限 `slots` | `COUNT(active leases by worker_id) >= worker.resource_limits.slots` | 409 `resource_slot_exceeded` |
| fencing 不重不降 | `MAX+1` in 写事务 + `uq_lease_fencing_token` + 单调触发器 | 唯一冲突转 409 `lease_conflict`；触发器异常转 409 `stale_fencing_token` |

并发语义声明：**实例槽位在本切片冻结为 1**（继承阶段 1“单实例单在线/单活”不变量）。需求中“实例 `max_concurrent_slots = N`”的 N>1 形态属 M2 语义变更（需删除 003 的唯一索引），列为 `[待裁决]`，本切片不实现；worker 级 `slots` 仍支持 N>1（多实例合计）。

**CON-03 实证口径**：在既有 `new_boot` 单在线实例不变量下，`slots > 1` 的触顶拒绝**无法通过“同 Worker 多同时在线实例”复现**；`CON-03` 实证的是新 boot 接管旧实例后该 Worker `active == 1 <= slots`。`acquire_lease` 内的 `resource_slot_exceeded` 判断继续保留（当前为不可达分支，不删除、不弱化）。

### 5.5 回收与安全接力

**状态与原因沿用既有语义，不新造 `reclaimed`**：租约撤销保持 `status = "revoked"` 并写 `revoked_at`/`revoked_reason`；TTL 到期保持 `status = "expired"` 并写 `revoked_reason = "lease_expired"`。既有 `lease.revoked` / `lease.expired` 审计动作名与载荷不变（阶段 1 用例 `test_sweep_persists_offline_and_renew_rejects_after_reopen`、`test_new_boot_offlines_old_instance_and_revokes_lease` 的硬断言必须继续成立）。新增的 `lease.handoff_reclaimed` 仅为**事件/审计动作名**，不是租约状态值；租约状态列取值仍只有既有 `active`/`released`/`revoked`/`expired`。

触发源与 `handoff_reason`：

| 触发 | 既有行为（`[实测]`） | 本切片新增 |
|---|---|---|
| 心跳超时（`_sweep`） | 实例 `offline`；租约 `revoked`，`revoked_reason=worker_offline`；审计 `worker.instance.offline` + `lease.revoked` | Attempt 处置 + 任务回 `ready`（**原因在白名单**；仅回收前 `running`）+ `lease.handoff_reclaimed` task_event |
| 实例离线（显式） | 租约 `revoked`，`worker_offline` | 同上 |
| 实例暂停 | 租约 `revoked`，`worker_paused` | 同上 |
| 资源超限心跳 | 租约 `revoked`，`resource_exceeded` | 同上 |
| 租约 TTL 到期 | 租约 `expired`，`lease_expired` | 同上 |
| 新 boot 接管旧实例（`register_worker_instance`） | 旧实例 `offline`；租约 `revoked`，`new_boot` | Attempt 处置 + 任务回 `ready`（**白名单内**；仅 running） |
| `block` / `cancel` 过渡 | 租约 `revoked`，`task_transition` | **只处置 Attempt**；绝不改任务的 `lifecycle_status`/`execution_status`/`version`（避免 `transition_task` 的 `version_conflict`） |
| 新 Revision 取代 | 租约 `revoked`，`revision_superseded` | **只处置 Attempt**；绝不改任务三字段（避免 `_new_revision` 的乐观锁冲突） |
| 人工 `revoke_lease` | 租约 `revoked`，reason 为自由文本 | Attempt 处置 + 任务回 `ready`（**白名单内**；仅 running）；`handoff_reason=manual_revoke`，原文写 `handoff_reason_detail` |

**白名单（唯一允许任务回写的集合）**：`{worker_offline, worker_paused, resource_exceeded, lease_expired, new_boot, manual_revoke}`。`task_transition` 与 `revision_superseded` 不在白名单，**只处置 Attempt**。

**判定顺序（防乐观锁冲突）**：必须先从任务读取 `lifecycle_status`/`version` 并判定「该租约是否为任务当前 active 租约」，**之后**才把租约状态改为 `revoked`/`expired`；禁止先改租约状态再判定。原因：`transition_task`（置 `blocked`/`cancelled` 前）与 `_new_revision`（更新 Revision 前）会在任务仍为 `running` 时调用 `_revoke_active_leases`，若此时把任务回写为 `ready` 且 `version+1`，它们随后的 `WHERE version AND lifecycle_status` 更新会匹配 0 行并退化为 `version_conflict`。

统一回收逻辑（系统路径，不走 `transition_task` 状态机）：

1. Lease：**保持既有 `revoked` / `expired` 状态不变**，只补 `revoked_at`/`revoked_reason`/`version+1`；CAS 失败重取。
2. Attempt：若 `status IN ('pending','running')` → `failed`，填充 `finished_at`，`evidence` 合并 `{"interrupted": true, "reclaim_reason": <code>, "reclaimed_at": <ts>, "fencing_token": <k>}`；**若 `succeeded` 则保持 `succeeded` 不变**（历史成功不可改写），其后续交付由 handoff 台账阻断。
3. Task（**仅白名单**）：只有 `handoff_reason ∈ {worker_offline, worker_paused, resource_exceeded, lease_expired, new_boot, manual_revoke}`、回收前 `lifecycle_status == "running"`、且该租约是任务当前 active 租约时，才置 `lifecycle_status='ready'`、`execution_status='pending'`、`version+1`，并写 `lease.handoff_reclaimed` task_event（载荷含 lease/attempt/token/reason）。`task_transition`/`revision_superseded` 以及 `blocked`、`cancelled`、`test_passed`、`merged`、`built`、`released`、`awaiting_acceptance` 等状态一律不回写，且**不改 `version`**。
4. 审计：新增 `lease.handoff_reclaimed`（system actor，载荷含 `task_id`、`lease_id`、`attempt_id`、`fencing_token`、`reason`）；既有 `lease.revoked`/`lease.expired` 保留，不删除、不改名。

接力：新 Worker 调用 acquire 成功且任务存在“最近一次被回收且无后继 handoff”的记录时，写 `lease_handoffs`；`from_*` 取该记录，`to_*` 取本次；`handoff_reason` 按 §5.1 映射表写入（人工撤销取 `manual_revoke` + detail）；不允许重复写同一 `to_lease_id`/`to_fencing_token`（唯一约束兜底）。若不存在被回收前序，则不写 handoff（首次领取不是接力）。

“绝不中央偷跑”：回收只改变账本状态并留下 task_event，不创建任何 Executor/本地执行；任务只能由新 Worker 重新 acquire。

### 5.6 只读查询

新增动作键 `lease.handoff.read`，角色集合与既有读动作键 `lease.read` 完全一致（`[实测]`：`control_plane/service.py::ACTION_ROLES["lease.read"]`）：

```text
lease.handoff.read = {supreme_governor, developer, tester, agent_service, worker_service}
```

`supreme_governor` 继续免项目成员检查（`_authorize` 既有语义）；其余角色必须 actor_type 与 `PROJECT_ROLE_CAP` 映射均在集合内且为项目成员，否则 403 `forbidden`。

| 端点 | 语义 | 项目隔离 |
|---|---|---|
| `GET /api/v1/tasks/{task_id}/lease-handoffs` | 任务级接力历史，按 `handed_off_at,id` 升序 | 任务不存在 → 404 `not_found`；存在但非成员/无权 → 403 `forbidden` |
| `GET /api/v1/lease-handoffs/{handoff_id}` | 单对象直查 | 不存在与跨项目统一 404 `not_found`（同形响应体，不泄露存在性；不先走 `_authorize` 的 403 分支） |
| `GET /api/v1/tasks/{task_id}/execution-handoff-state` | 等待/接力投影：`lifecycle_status`、`execution_status`、`waiting_reason`、`active_lease_id`、`latest_fencing_token`、`last_recovered_lease_id`、`last_handoff_id`、`relay_ready` | 同任务级 |

`relay_ready` 为只读派生：任务存在可接力空间（无 active 租约、`lifecycle_status ∈ {ready, running}`、当前 Revision 有 Admission 与 SubPrd）时 `true`；不新增任何持久状态列。

### 5.7 顺手技术债

`control_plane/intent.py::_command_result` 的并发恢复收紧为：

```python
except IntegrityError as exc:
    if not isinstance(exc.orig, sqlite3.IntegrityError):
        raise
    if str(exc.orig) != "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key":
        raise
    # 之后按既有逻辑取行；行缺失原样重抛
```

与 S2/S3/S4 的 `_recover_idempotency` 完全一致；不改变对外响应。

## 6. 验收标准

### 6.1 功能验收

- [ ] 任务级 fencing token 从 1 起严格单调递增，租约/Attempt 响应均返回该值，DB 唯一索引拒绝重复。
- [ ] 同一任务多线程并发 acquire：恰 1 成功，其余 409 `lease_conflict`，DB active 计数恒为 1。
- [ ] 同一实例并发 acquire 多任务：仅 1 成功，其余 409；Worker `slots` 用尽返回 409 `resource_slot_exceeded`（受单在线实例不变量约束，实证为 `new_boot` 接管后 `active == 1 <= slots`，见 §5.4）。
- [ ] 白名单原因（`worker_offline`/`worker_paused`/`resource_exceeded`/`lease_expired`/`new_boot`/`manual_revoke`）触发回收时，Attempt 正确、任务回 `ready`（仅当回收前为 `running`）、审计与 task_event 完整。
- [ ] `task_transition`/`revision_superseded` 回收**只处置 Attempt**，任务 `lifecycle_status`/`execution_status`/`version` 不变；既有 `block`/`cancel`/新 Revision 流程不出现 `version_conflict`。
- [ ] 回收后租约状态仍为既有的 `revoked` / `expired`，`lease.revoked` / `lease.expired` 审计继续存在；`blocked`/`cancelled` 不被回写为 `ready`。
- [ ] 新 Worker 接力生成新 token/新 Attempt，`lease_handoffs` 字段齐全且 `from_fencing_token < to_fencing_token`。
- [ ] 三个只读端点返回结构稳定，任务级 404/403 与单对象统一 404 均实测；`lease.handoff.read` 五角色集合与 `lease.read` 一致。

### 6.2 异常 / 边界 / 负向验收

- [ ] 旧 token 续约/释放 → 409 `stale_epoch`；已撤销且 `epoch` 正确 → `lease_revoked`；已过期 → `lease_expired`（严格按 §5.3 判定顺序）。
- [ ] `FEN-06a`：租约已撤/已过期且 `epoch` 正确时调用 `transition_attempt` → 409 `lease_revoked` / `lease_expired`。
- [ ] `FEN-06b`：租约仍 `active` 但 attempt 已是 `failed` 时调用 `transition_attempt` → 409 `invalid_attempt_transition`。
- [ ] 被接管旧 Attempt 交付（`succeeded`）无论是否传 token → 409 `attempt_superseded`；传错 token 且未被接管 → 409 `stale_fencing_token`；已 `failed` 的 attempt → 先命中 409 `attempt_not_ready`。
- [ ] 正常流不传 `fencing_token` 的交付仍 200（108 项兼容）；`HOF-12` 成立（回收后、handoff 写出前，已 `succeeded` 的旧 attempt 仍 200）；`HOF-06` 只覆盖已接管后的 `attempt_superseded`。
- [ ] `lease_handoffs` UPDATE/DELETE 抛 `IntegrityError`（不可变）。
- [ ] 旧 Worker 复活后 `renew`/`transition`/`deliver` 全部被拒，且不产生新租约/新交付记录。
- [ ] 跨项目读取接力记录 403/404；不存在 404。
- [ ] 007 迁移后 `/health` 为 7 份、`schema_version` 为 `007_worker_fencing_handoff`，`001`–`006` 校验和不变。

### 6.3 工程证据标准

```text
Task ID → TaskRevision → ExecutionAttempt(fencing_token)/Lease(fencing_token)
→ 回收事件(lease.handoff_reclaimed) → lease_handoffs → 新 Attempt/新 Lease → Git 交付
```

- 测试命令：`python -B -m pytest -p no:cacheprovider tests/stage3_worker_fencing -v`；回归命令见任务计划 §3。
- 证据路径：本子 PRD、任务计划、Grok 回执、`/health` 与 DB 断言输出（脱敏）。
- 审查者：Grok（只读、独立实例）。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| 实例级 `max_concurrent_slots > 1` 与阶段 1 唯一索引冲突 | 若强行支持会削弱“单实例单活”不变量并破坏既有用例 | 哈基米/所有者 | `[待裁决]`；本切片恒为 1，worker 级 `slots` 支持 N |
| SQLite `BEGIN IMMEDIATE` 在 SQLAlchemy 的落地方式 | 并发正确性依赖显式写锁 | 哦鲸鲸 | S1-02 `[待验证]`，失败则重试 + 唯一索引兜底 |
| 新增迁移 007 会打破既有 6 份断言 | 108 项会失败 | 哦鲸鲸 | S1-02 三处同步改为 7（数量 + 七份文件名 + `schema_version`），S1-06 全量验证 |
| `lease.revoke` 的 reason 为自由文本，闭集 CHECK 可能拒绝落表 | 接力写入失败 | 哦鲸鲸 | 以 `manual_revoke` 归类 + `handoff_reason_detail` 留原文；闭集覆盖全部系统自动原因 |
| 回收置 `task.ready` 的语义 | 可能被误解为“中央自动重派” | 哦鲸鲸 | 契约明确只改账本、不创建执行；测试断言无新 Attempt 产生 |
| 跨物理机断电/远端 Git/真实 TCP | 阶段 3 真实目标未闭环 | 团队/环境 | `[待验证]`/`[需开发]`，不在本切片冒充 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST3-S1-01）；代码与迁移在 S1-02 起执行 |
| 测试与结果 | 本批未跑 pytest；仅文档检查（见任务计划 §6） |
| 合并链接 / SHA | 无（未提交、未推送） |
| 未完成项 | 全部实现、迁移、测试与 Grok 复核 |
| 阻塞原因 | 无（等待 ST3-S1-01 契约准入） |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：fencing、拒绝矩阵、并发约束、回收接力、只读端点、intent 加固 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：保留 `revoked`/`expired` 并补 `new_boot`/`task_transition`；`FEN-06` 拆 a/b 并固定判定顺序；`create_delivery` 四步前置 + fencing 三步后置；三处迁移断言 6→7；写死 `lease.handoff.read` 角色与 `handoff_reason` 闭集 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：任务回写限定原因白名单并固定“先判定 active 租约、后改租约状态”；`task_transition`/`revision_superseded` 只处置 Attempt、不改任务三字段；统一 `succeeded` 语义并拆分 HOF-06/HOF-12；§2.3 三处迁移断言表述对齐 | 待三次准入；不改变现有实现 |
| v0.4 | 2026-11-24 | 哦鲸鲸 | Grok 第 3 轮放行后补注 `CON-03` 客观边界：单在线实例不变量下 `slots>1` 触顶不可复现，实证为 `new_boot` 接管后 `active==1<=slots`，`resource_slot_exceeded` 判断保留 | 已准入开发；不改变现有实现 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE（CORE-005 主；003/007/015 支撑）与阶段 3 路线
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、预算与资源边界已确认（不新增角色；新增动作键；不改额度语义）
- [x] 非目标明确，未自行扩大产品范围（实例 N>1、远端 Git、跨机断电均排除）
- [x] 正常、失败、异常路径均有可执行验收（§5.2–§5.6、§6）
- [x] 工程证据链可采集（task_event + audit + handoff 表 + 测试）
- [ ] 与生效 Master PRD 无硬约束冲突；实例 N>1 与单实例单活的取舍已提交裁决（§7）

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S1-01 评审 | — |
| 治理批准（如需要） | 所有者 | 实例槽位 N>1 待裁决 | — |