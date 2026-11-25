# 阶段 3 S2 子 PRD：Worker 守护进程 Fencing 自停、资源硬限退避与双 Daemon 安全接力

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
| 基线 | 本地 `feat/stage3-s1-worker-fencing-handoff` `a6782b5ad640a7e1cb8012091b6a84584c71f46d`（ST3-S1 已提交未合入 `main`）；分支 `feat/stage3-s2-worker-daemon-fencing` |
| 创建时间 / 更新时间 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1/2/3-S1 的证据纪律：`[实测]` 必须附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **v0.2 返工说明**：按 Grok 首轮复审结论，① `WorkerDaemon.finish_success` 不再调用 `submit_git_delivery`；受控交付由持有 `developer`/`agent_service` 令牌的 `WorkerClient` 提交（`git.delivery.create` 仅 `{SUPREME, DEVELOPER, AGENT}`，`worker_service` 403，不改 RBAC）；② 修正 `finish_success` 状态序为 `pending → running → succeeded`，终态转换后服务端已自动 `released`（`attempt_finished`），不得再调 `release_lease`；③ `beat()` 需按心跳 **200 + `status`** 与 409 码双向联动自停，`abort_event.clear()` 必须在 `acquire_lease` 之前；④ `transition_attempt` body 严格三键、租约只走 header；`submit_git_delivery` 必须显式带 `Idempotency-Key`。

> **v0.3 返工说明**：按 Grok 第 2 轮复审结论，① §3 交付规则旧句改为与 §5.3 一致：Daemon 不交付，交付由 `developer`/`agent_service` 客户端提交，409 `attempt_superseded`/`stale_fencing_token` 经 `notify_loss` 回传 Daemon 自停；② 固定不可重入锁协议：仅对外入口取 `_claim_lock`，内部 `_abort_locked` 假定已持锁且绝不再次取锁；执行器回调与用户 `on_abort` 一律在锁外，禁止持锁等待长 I/O 或用户回调，避免同线程死锁与心跳饥饿。

## 1. 目标与真实问题

- **用户问题**：ST3-S1 已在控制面立住 fencing token、旧凭证拒绝、断线回收与不可变接力台账，但 **Worker 进程侧仍是“哑心跳”**：
  1. `control_plane/worker/client.py` 的 `acquire_lease` 只透传原始响应，`renew/release` 不携带 `fencing_token`，也没有接力查询方法；
  2. `control_plane/worker/daemon.py` 只有心跳循环与 `paused/offline` 粘滞，**没有领单、执行回调、失租自停**——无法在收到 `lease_revoked`/`stale_epoch`/`attempt_superseded` 时立即中止本地执行；
  3. 资源超限只有控制面侧撤租，Worker 没有“停止领单 → 安全退避 → 恢复后重新参与”的本地闭环。
- **期望结果**：双 Daemon 在真实控制面（ASGI + SQLite WAL）下并发竞争时，失租方**立即自停、绝不覆写**，胜方完成执行与交付；资源超限/暂停时本地拒绝领单并可控恢复；接力事实由控制面 `lease_handoffs` 唯一留痕。
- **为什么现在做**：阶段 3 的“多 Worker 协作”若只有控制面纪律、没有 Worker 侧自停，脑裂与超限强跑仍会发生。本切片把控制面契约落实到执行端。
- **不做的后果**：旧 Worker 复活后仍可能继续上报/交付（被服务端拒绝但本地不知、持续重试）；资源超限 Worker 继续领单；双 Daemon 竞争时本地状态与账本不一致。

## 2. 范围与非目标

### 2.1 本次范围

1. **`WorkerClient` 传输适配与 fencing 透传**：可注入传输适配器（默认 urllib 行为不变）；`acquire_lease` 校验并保留 `fencing_token`；`renew/release` 透传；新增 `submit_git_delivery`、`get_execution_handoff_state`、`list_lease_handoffs`；结构化失租错误码集合（§5.2）。
2. **`WorkerDaemon` 领单、执行与自停**：`abort_event`、活跃租约句柄、`can_claim()`、`claim()`、`execute()`、`finish_success()`、`_abort_locked()`；心跳 200-status 与 409 码双向触发自停（§5.3）。**Daemon 不调用 `submit_git_delivery`**——受控 Git 交付由持有 `developer`/`agent_service` 令牌的 `WorkerClient` 提交。
3. **资源硬限守门与安全退避**：可注入 `metrics_provider`；本地超限/控制面 `paused`/`resource_exceeded`/`offline` 时停止领单并进入退避，恢复且 `online` 后重新参与（§5.4）。
4. **双 Daemon 真控制面测试套件** `tests/stage3_worker_daemon/`：ASGI 传输适配器驱动真实 `WorkerClient`/`WorkerDaemon`，覆盖 DAEMON-01~05（§6）。
5. **兼容守护**：`tests/stage1_worker/test_worker_daemon_unit.py` 5 项既有行为不变；阶段 1/2/3-S1 既有 128 项零退化。

### 2.2 明确非目标

- **不新增 SQL 迁移**：`001`–`007` 七份文件与校验和零改动，无迁移断言改动。
- 不新增角色、不改五角色 RBAC、不改 `PROJECT_ROLE_CAP`、不改 `TaskRevision.content_hash`。
- 不改 `Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot。
- 不实现真实 OS 子进程杀除/跨物理机断电切换（`[需开发]`/`[待验证]`）。
- 不依赖真实 TCP/端口；测试通过 ASGI 传输适配器在进程内跑真实 FastAPI + SQLite WAL。
- 不改控制面错误码语义；Worker 只消费既有码。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `control_plane/worker/client.py` | 传输适配器、fencing 透传与校验、3 个只读/交付方法、失租码集合（交付方法仅由 developer/agent 客户端使用） |
| `control_plane/worker/daemon.py` | 领单/执行/自停/资源退避；保持既有 `start/beat/run/stop` 语义；**不调用交付方法** |
| `control_plane/worker/resources.py` | 最多为“本地超限判定”提供纯函数（不改变 `collect_metrics` 既有输出与既有单测断言） |
| `tests/stage3_worker_daemon/` | 新增测试包（conftest/helpers/用例） |
| `docs/plans/stage3-s2-*` | 本子 PRD 与任务计划 |

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝 | Worker 仍以 `worker_service` 身份调用；`git.delivery.create` 仅 `{SUPREME, DEVELOPER, AGENT}`，**worker 交付必 403**；`lease.handoff.read` 含 worker，但任务级 GET 仍须项目成员（否则 403） |
| 账本与状态语义 | `fencing_token == epoch`、`revoked/expired`、白名单回退、handoff 不可变 | Worker 只读/透传 token；不自造状态；接力仅由控制面写 |
| 租约安全不变量 | owner 校验、资源上限服务端权威、心跳 CAS、旧写口 409 `lease_required` | 客户端不缓存/不重放旧 token；自停后清句柄 |
| 交付规则 | `create_delivery` 四步后判 `attempt_superseded`/`stale_fencing_token` | `WorkerDaemon.finish_success` **不调用** `submit_git_delivery`；受控交付由 `developer`/`agent_service` 客户端提交；其收到 409 `attempt_superseded`/`stale_fencing_token` 后经 `notify_loss` 回传 Daemon 触发自停 |
| 证据与诚实 | 五类证据标签、不把文档当实现 | 契约标注未验证项；测试用真实 ASGI |
| 零迁移 | `001`–`007` 冻结 | 本切片无 SQL 改动 |
| 既有单测 | `FakeClient` 只实现 `create_worker/register_instance/heartbeat/offline` | 新逻辑不得在既有调用路径强制新方法；`run()` 默认行为不变 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `acquire_lease` 响应已含 `lease.fencing_token`/`attempt.fencing_token` | `[实测]`：ST3-S1 服务层冒烟与 128 项回执 | 若缺失则 `fencing_mismatch` 并拒绝执行 |
| `renew/release` 接受可选 `fencing_token`（与 `epoch` 同值） | `[实测]`：ST3-S1 `schemas.py` 已加字段，服务端不等则 422 | 客户端仅在 `epoch` 已知时传同值；兼容缺省 |
| `attempt.transition` 的租约靠 header | `[实测]`：`api.py` 读 `X-Lease-Id`/`X-Lease-Epoch` | 继续用 header，body 不含租约键 |
| `SyncASGIClient` 可注入 `WorkerClient` | `[实测]`：`tests/stage1/asgi_client.py` 提供 `request(method, path, **kwargs)` | 适配器做 method/path/body/headers 映射 |
| 资源指标可注入以构造超限 | `[待验证]`：需新增 `metrics_provider` 参数 | 不注入时用 `collect_metrics`，既有行为不变 |
| 既有 128 项零退化 | `[文档依据·未实测]`：哈基米/Grok 回执 | 任一退化先修复并重跑全套 |

## 5. 功能与流程

### 5.1 传输适配器（无真实 TCP）

```text
Transport = Callable[[str, str, dict | None, dict[str, str]], tuple[int, dict]]
```
- `WorkerClient(base_url, token, *, timeout=10.0, transport=None)`。
- `transport is None`：**完全保留**现有 loopback 校验与 urllib 实现（27 TCP 用例与既有行为不变）。
- 提供 `transport`：跳过 loopback 校验（`base_url` 允许 `asgi://control-plane`）；`_request` 调用 `transport(method, path, body, headers)`；`status >= 400` 时按响应 `{"error": {"code","message"}}` 抛 `WorkerClientError`，与 urllib 分支同构；`2xx` 返回 payload dict。
- 适配器不得缓存或改写 `Authorization`；测试适配器把 header 原样交给 `SyncASGIClient`。

### 5.2 `WorkerClient` 方法契约

| 方法 | 契约 |
|---|---|
| `acquire_lease(...)` | 现有签名不变；返回后校验 `lease["fencing_token"] == lease["epoch"]` 且 `attempt["fencing_token"] == attempt["lease_epoch"]`；不满足抛 `WorkerClientError(0, "fencing_mismatch")`（本地契约错误，`status_code=0`） |
| `renew_lease(..., fencing_token=None)` | 提供时 body 含 `fencing_token`；缺省保持旧 body（兼容） |
| `release_lease(..., fencing_token=None)` | 同上 |
| `transition_attempt(...)` | body **严格只含** `{expected_status, status, evidence}`（Schema `extra="forbid"`）；Header 只带 `X-Lease-Id`、`X-Lease-Epoch`、`Idempotency-Key`；新增可选 `fencing_token` **仅用于本地校验**（必须等于 `lease_epoch`，否则 `fencing_mismatch`），**严禁写入 body** |
| `submit_git_delivery(task_id, *, ..., fencing_token, idempotency_key)` | `POST /api/v1/tasks/{id}/git-deliveries`，必须显式带 `Idempotency-Key`（缺失 → 422 `idempotency_key_required`）；body 含 `revision_id/revision_no/attempt_id/base_sha/head_sha/branch_name/worktree_ref/changed_files/diff_summary/fencing_token`；**仅由持有 `developer`/`agent_service` 令牌的客户端调用** |
| `get_execution_handoff_state(task_id)` | `GET /api/v1/tasks/{id}/execution-handoff-state` |
| `list_lease_handoffs(task_id)` | `GET /api/v1/tasks/{id}/lease-handoffs` |

失租与冲突码集合（模块常量 `LOSS_CODES`）：

```text
stale_epoch, stale_fencing_token, lease_revoked, lease_expired,
attempt_superseded, lease_conflict, resource_slot_exceeded
```

`WorkerClientError.is_lease_loss`：`self.code in LOSS_CODES`。其中 `lease_conflict`/`resource_slot_exceeded` 属于“未拿到租约”的竞争失败，Daemon 侧**安全退避但不自停**（无活跃租约可中止）。

### 5.3 `WorkerDaemon` 领单与自停

新增字段（全部为新增，不移除既有字段）：

| 字段 | 语义 |
|---|---|
| `abort_event: threading.Event` | 失租/撤销信号；执行器必须轮询 |
| `active_lease: dict \| None` | `{"task_id","revision_id","lease_id","attempt_id","epoch","fencing_token"}` |
| `last_abort: dict \| None` | `{"code","lease_id","fencing_token","at"}` 仅用于本地可观测 |
| `abort_count: int` | 自停次数 |
| `on_abort: Callable[[dict], None] \| None` | 可选回调（构造参数） |
| `metrics_provider: Callable[[dict], dict] \| None` | 构造参数，默认 `collect_metrics` |
| `_claim_lock: threading.Lock` | 进程内单领单 |

**不可重入锁协议（`threading.Lock` 无所有权重入）**：

- `_claim_lock` 是**不可重入** `threading.Lock`；**只有对外入口方法**获取它：`claim`、`beat`、`finish_success`、`abandon`、`notify_loss`、`reset_abort`。
- 内部辅助 **`_abort_locked(code)`** 假定调用方**已持有** `_claim_lock`：只做本地状态写入并**返回**事件 dict；**自身绝不再获取 `_claim_lock`**（否则同线程立即死锁）。
- 用户回调（执行器回调、`on_abort`）与长 I/O **一律在锁外**执行：`_abort_locked` 不调用 `on_abort`，入口方法在释放锁后用返回的事件调用 `on_abort`；`execute` 不取锁。
- 锁内只允许：句柄读写、`abort_event.set/clear`、本地标志更新，以及 `claim` 必要的短 `acquire_lease`；禁止在锁内 join 线程、等待事件、调用交付或用户回调。
- `beat()` 的 HTTP 心跳在锁外；仅在拿到 200-status/409 后短暂持锁更新状态并调用 `_abort_locked`，避免心跳被长持锁饿死。

流程：

1. `can_claim()`：`not _stop`、`not _paused`、`not _offline`、`active_lease is None`、本地资源未超限。仅在锁内判读。
2. `claim(task_id, revision_id, *, ttl_seconds=None, idempotency_key=...)`（`with _claim_lock`）：
   - 判 `can_claim()`，否则返回 `{"ok": False, "code": "not_ready"}`；
   - **先 `abort_event.clear()`，再 `client.acquire_lease(...)`**；禁止先 acquire 成功、再在锁外 clear（会抹掉期间已到达的失租信号）；
   - 成功：校验 token、写 `active_lease`（Attempt 处于 `pending`）；
   - `WorkerClientError`：`lease_conflict`/`resource_slot_exceeded` → 返回 `{"ok": False, "code": code}`（**不** set abort、不崩溃）；其它失租码 → `event = _abort_locked(code)`，释放锁后调用 `on_abort(event)`。
3. `execute(executor, *, evidence=None)`（**不取锁**）：无 `active_lease` → `{"ok": False, "code": "not_ready"}`；先 `transition_attempt(expected_status="pending", status="running")`；再 `executor(self.abort_event)`；返回后若 `abort_event.is_set()` → 丢弃结果、不提交。
4. `finish_success(evidence)`：锁内快照并校验 abort/句柄后**立即释放锁**；锁外 `transition_attempt(expected_status="running", status="succeeded")`（**严格 `pending → running → succeeded`**）；成功后再短暂持锁清 `active_lease`；失租 → 持锁取 `_abort_locked` 事件、锁外回调。终态成功后服务端已自动把租约置 `released`（`attempt_finished`），**严禁再调用 `release_lease`**；**本方法不调用 `submit_git_delivery`**（worker 无交付权限）。
5. `abandon()`（非终态主动放弃的唯一场景）：锁内取句柄快照并清空，锁外 `release_lease(..., fencing_token=...)`；终态路径不得调用。
6. `_abort_locked(code)`（**调用方必须已持锁**）：`abort_event.set()`；`last_abort` 记录 `{code, lease_id, fencing_token, at}`；`abort_count += 1`；`active_lease = None`；**返回事件 dict**。不取锁、不调用 `on_abort`。
7. `notify_loss(code)`（`with _claim_lock`）：供**有交付权限的 developer/agent 客户端**在收到 409 失租码时回传；`code in LOSS_CODES` → `_abort_locked(code)`，锁外回调；否则忽略。
8. `beat()`：`self.metrics_provider(...)`（默认 `collect_metrics`），HTTP 心跳在锁外；**HTTP 200 且 `instance.status ∈ {paused, resource_exceeded, offline, revoked}`** → 短暂持锁置对应不可领单态，若 `active_lease` 存在则 `_abort_locked(<对应码>)`，锁外回调。409 `worker_paused`/`resource_exceeded` → 同上；409 `worker_offline` → `_offline` + 既有重新注册；其它失租码 → `_abort_locked` + 锁外回调；其余保持既有退避。
9. `reset_abort()`（`with _claim_lock`）：仅当 `active_lease is None` 时 `abort_event.clear()`，供执行器确认后重启本地循环。

### 5.4 资源硬限与安全退避

- 本地守门纯函数 `host_limits_exceeded(metrics, limits) -> bool`（`resources.py`）：只读比较 `cpu_percent`/`memory_mb`/`disk_mb`（缺失键不判定超限，交由控制面保守拒绝），不改变 `collect_metrics` 输出与既有断言。
- `beat()` 上报真实指标；**心跳成功（HTTP 200）但 `status` 为 `paused`/`resource_exceeded`/`offline`/`revoked` 时**，立即置不可领单态，并在**短暂持锁**下对现存 `active_lease` 调 `_abort_locked`、锁外回调（第一次超限心跳即撤租，不得等到下一次 409）；后续 409 `worker_paused`/`resource_exceeded` 仍走同一路径。
- 本地采样超限 → `self._resource_blocked = True`，`can_claim()` False，但**仍如实上报指标**（让控制面置 `resource_exceeded` 并撤租）；指标恢复后清除 `_resource_blocked`。
- 恢复路径：`resume` 后实例 `online`，`_paused.clear()`、`_resource_blocked=False`，`can_claim()` True；`_offline` 由 `worker_offline` 触发，重新 `start()` 成功即清。
- 既有 `run(max_iterations=...)` 语义、退避序列（`interval → ×2 → 30s`）与 `stop()` 优雅下线不变。

### 5.5 双 Daemon 安全接力（协议级）

1. Worker A `claim` → 控制面 token=1；A `execute` 中。
2. A 断线（心跳超时/暂停/资源超限）→ 控制面撤租、Attempt 处置、任务按白名单回 `ready`（若 `running`）。
3. Worker B `claim` → token=2，控制面写 `lease_handoffs`（`from_*`=A 租约/Attempt，`handoff_reason`=对应原因）。
4. A 复活：`beat/renew/transition` 任一步收到 409 失租码 → A 入口持锁 `_abort_locked`、锁外回调（`abort_event` set、句柄清空、计数+1），**不再提交**；A 所持旧 Attempt 的交付由 `developer`/`agent_service` 客户端尝试 → 409 `attempt_superseded`，并回传 `notify_loss` 触发 A 自停；worker 令牌直接交付必 403 `forbidden`。
5. B 完成执行 → `finish_success`（`running → succeeded`，服务端自动 `released`）；**受控 Git 交付由持有 `developer`/`agent_service` 令牌的客户端**以 `fencing_token=2` 提交 → 成功；账本零覆写，`lease_handoffs` 一条。

## 6. 验收标准

### 6.1 功能验收

- [ ] DAEMON-01：领单 → 续约（带 `fencing_token`）→ `execute`（`pending → running`）→ `finish_success`（`running → succeeded`；服务端已自动 `released`，**不再调用 `release_lease`**）→ 由 `<developer|agent_service>` 客户端受控交付（带 `fencing_token`）200；控制面 attempt `succeeded`、lease `released`。
- [ ] DAEMON-02：A 被回收后 B 接力 token=2，B `finish_success` 后由 `<developer|agent_service>` 客户端交付成功；A 复活 `renew`/`transition` 均 409 且本地 `abort_event` set、`last_abort.code` 为失租码；A 的旧 Attempt 交付（developer/agent 客户端）→ 409 `attempt_superseded` 并 `notify_loss`；worker 令牌直接交付 → 403；`lease_handoffs` 恰 1 条且零覆写。
- [ ] DAEMON-03：A 注入超限 metrics → **首次心跳 HTTP 200 且 `status=resource_exceeded`** → 控制面撤租、任务回 `ready`；A 自停且 `can_claim()` False；资源恢复后 B（或 A）接力完成并由 developer/agent 客户端交付。
- [ ] DAEMON-04：A/B 并发 `claim` 同一任务 → 恰 1 个 `ok=True`，另 1 个 `lease_conflict` 安全返回；DB active=1；无崩溃、**不误置 `abort_event`**。
- [ ] DAEMON-05：`tests/stage1_worker/test_worker_daemon_unit.py` 5 项全过；既有 128 项零退化；`007` 迁移与 `schema_version` 不变。

### 6.2 异常 / 边界 / 负向验收

- [ ] `fencing_mismatch`：伪造 acquire 响应（token≠epoch）→ 客户端拒绝，Daemon 不执行。
- [ ] `attempt_superseded`：旧 Attempt 交付（developer/agent 客户端）→ 409 → `notify_loss` → 自停。
- [ ] `stale_epoch` / `stale_fencing_token`：旧 token 续约（worker）或交付（developer/agent）→ 409 → 自停。
- [ ] `lease_expired`：TTL 到期后 A 续约 → 409 → 自停。
- [ ] `resource_slot_exceeded`：Worker `slots` 用尽 → `claim` 返回结构化失败，**不**置 abort。
- [ ] `not_ready`：`_paused`/`_offline`/已有活跃租约时 `claim` 拒绝；`reset_abort` 在持有活跃租约时不清信号。
- [ ] **worker 令牌调用 `submit_git_delivery` → 403 `forbidden`**（不改 RBAC）。
- [ ] 适配器：`transport` 注入时不要求 loopback；不注入时仍拒绝非 loopback。

### 6.3 工程证据标准

```text
Daemon claim → fencing_token → execute(pending→running) → transition(succeeded; server auto-released)
→ developer/agent delivery(fencing) → lease_handoffs
失租 → abort_event/last_abort/abort_count（worker 经 notify_loss 同步）
```

- 测试命令：`python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon -v`；回归命令见任务计划 §3。
- 证据路径：本子 PRD、任务计划、Grok 回执、临时 SQLite 断言与 `/health` 输出（脱敏）。
- 审查者：Grok（只读、独立实例）。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| 既有 `FakeClient` 未实现新方法 | 若 `run()/beat()` 强制调用会破坏 5 项单测 | 哦鲸鲸 | 新方法只在 claim/execute/finish 路径调用；`beat()` 仅用 `heartbeat` |
| `collect_metrics` 真实采样不可控 | 资源超限用例不稳定 | 哦鲸鲸 | 注入 `metrics_provider`，默认行为不变 |
| `worker_service` 无 `git.delivery.create` 权限 | Daemon 自行交付必 403 | 哦鲸鲸 | 交付由 developer/agent 客户端负责；worker 仅经 `notify_loss` 同步自停 |
| 并发 `claim` 的线程安全 | 双 Daemon 断言不稳 | 哦鲸鲸 | `_claim_lock` + 控制面唯一索引双保险 |
| `_claim_lock` 不可重入 | 持锁后再调 `_abort` 会同线程死锁、回调长 I/O 会饿死心跳 | 哦鲸鲸 | 仅入口取锁；`_abort_locked` 假定已持锁；执行器与 `on_abort` 一律锁外 |
| 真实 OS 子进程杀除/跨机断电 | 本切片不覆盖 | 团队/环境 | `[待验证]`/`[需开发]` |
| 27 项 TCP 受代理拦截 | 不能以真实端口验证 | 环境 | 用 ASGI 适配器替代；TCP 仍 `[待验证]` |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST3-S2-01）；代码与测试在 S2-02 起执行 |
| 测试与结果 | 本批未跑 pytest；仅文档检查（见任务计划 §6） |
| 合并链接 / SHA | 无（未提交、未推送） |
| 未完成项 | 全部实现、测试与 Grok 复核 |
| 阻塞原因 | 无（等待 ST3-S2-01 契约准入） |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：传输适配器、fencing 透传、Daemon 领单/自停、资源退避、双 Daemon 用例 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：交付改由 developer/agent 客户端承担（worker 403）；`finish_success` 走 `pending→running→succeeded` 且终态后不再 release；`beat()` 200-status 与 409 双向 abort、`_claim_lock` 统一且 clear 前置；`transition` body 严格三键；`submit_git_delivery` 必带 Idempotency-Key | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：§3 交付规则与 §5.3 对齐（Daemon 不交付、`notify_loss` 回传自停）；固定不可重入锁协议（仅入口取锁、`_abort_locked` 不重取、回调与长 I/O 锁外） | 待三次准入；不改变现有实现 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE（CORE-005 主；003/007/015 支撑）与阶段 3 路线
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、资源边界已确认（不新增角色/动作键；只消费既有 409）
- [x] 非目标明确（零迁移、不做真实进程杀除/跨机断电）
- [x] 正常、失败、异常路径均有可执行验收（§5.1–§5.5、§6）
- [x] 工程证据链可采集（abort_event/last_abort + 控制面 handoff + 测试）
- [ ] 与生效 Master PRD 无硬约束冲突（零迁移与既有 128 项兼容需 Grok 确认）

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S2-01 评审 | — |
| 治理批准（如需要） | 所有者 | 无额外产品取舍 | — |