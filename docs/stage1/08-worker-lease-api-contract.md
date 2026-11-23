# Worker 实例与执行租约 API 契约（V0.2）

基线：`docs/stage1/03-api-contract.md`。本文件只描述 V0.2 增量；冲突时以本文件与代码测试为准，最终以治理者批准为准。

## 1. 通用约定

- 前缀：`/api/v1`；认证：`Authorization: Bearer <token>` 或 `X-Actor-Token`。
- 写操作需 `Idempotency-Key`（`POST /worker-instances/{id}/pause|resume|offline` 亦同）。
- 错误体：`{"error": {"code": "...", "message": "..."}}`。
- Attempt 推进需同时携带：
  - `X-Lease-Id: LSE-...`
  - `X-Lease-Epoch: <integer>`

## 2. Worker 实例

| 方法 | 路径 | 角色 | 说明 |
|---|---|---|---|
| POST | `/api/v1/workers/{worker_id}/instances` | supreme / worker_service | 注册实例；`boot_id` 幂等；新 boot 同事务下线旧实例并撤销其租约 |
| GET | `/api/v1/workers/{worker_id}/instances` | owner / 项目成员（只读） | 列出实例；可带 `project_id` 做项目隔离 |
| GET | `/api/v1/worker-instances/{instance_id}` | owner / 项目成员（只读） | 读取实例；可带 `project_id` |
| POST | `/api/v1/worker-instances/{instance_id}/heartbeats` | supreme / worker_service | 心跳，携带 `status`、`metrics` |
| POST | `/api/v1/worker-instances/{instance_id}/pause` | supreme / worker_service | 暂停；撤销活跃租约 |
| POST | `/api/v1/worker-instances/{instance_id}/resume` | supreme / worker_service | 恢复；仅 paused/resource_exceeded/offline 可恢复 |
| POST | `/api/v1/worker-instances/{instance_id}/offline` | supreme / worker_service | 优雅下线；撤销活跃租约 |
| POST | `/api/v1/workers/{worker_id}/heartbeats` | — | **已废止**，固定 `409 worker_heartbeat_deprecated` |

`GET /api/v1/workers` 与 `GET /api/v1/workers/{worker_id}` 支持 `project_id`：普通成员仅能看到其项目通过租约关联的 Worker；未提供 `project_id` 的非治理者读取被拒。

请求示例（注册）：

```json
{
  "worker_id": "WRK-...",
  "boot_id": "boot-uuid",
  "capabilities": ["python"],
  "resource_limits": {"memory_mb": 4096, "cpu_percent": 90}
}
```

实例状态：`starting`、`online`、`paused`、`resource_exceeded`、`offline`、`revoked`。online 只表示连接状态，不代表接单资格。

接管修订：获取租约必须具备 CPU、RAM、磁盘、slots 四维权威配置和有效的最近主机采样；历史或新建的不完整配置不能接单。实例可省略键以继承、可收紧已授权维度，不能新增 Worker 未授权的维度。slots 必须为整数，零槽禁止租约；服务端按活跃租约计数占用，不信任 daemon 自报占用。每个实例的单活跃租约唯一索引仍有效。首次 host CPU 使用 0.1 秒区间采样，process CPU 仅可观测。

权威资源上限：管理端 `Worker.resource_limits` 是权威值且必须完整：`memory_mb` 必填，`cpu_percent` 缺失时服务端补有限默认 100；`{}`、null、仅 CPU 均拒绝。实例上报的 `resource_limits` 只能继承或收紧，不能取消/抬高；缺省键继承 Worker。单位：`cpu_percent` 0–100，`memory_mb`/`disk_mb` 为 MB，`slots` 为非负计数；`0` 是合法硬上限。非法类型、负数、NaN/inf、越界和未知键在 Worker 创建/实例注册时返回 `422 invalid_resource_limit`，不落库并写 `worker.resource_limit.rejected` / `worker.instance.resource_limit.rejected` 审计。`slots` 在注册时夹紧到 Worker 总槽位。

心跳硬限（保守策略）：daemon 分开上报 **host** 指标（CPU、内存总量/已用/可用、临时分区已用/空闲）与 **process** 指标（RSS/CPU，仅可观测）；硬限比较对象是 host 已用/可用与临时分区，不使用轻量进程指标代替设备资源。对管理端声明了上限的键，若 `metrics` 缺失、非数值、负数、NaN/inf、越界或大于上限，即判 `resource_exceeded`：

- 实例状态置 `resource_exceeded`，Worker 状态置 `paused`；
- 该实例活跃租约撤销，`revoked_reason=resource_exceeded`；
- 后续心跳返回 `409 resource_exceeded`，需显式 `resume`；
- 心跳仅检查已声明维度；缺维度仍禁止获取租约。slots 若上报则检查其硬限，实际执行占用以账本为准。本实现不是 OS 级硬隔离。

## 3. 执行租约

| 方法 | 路径 | 角色 | 说明 |
|---|---|---|---|
| POST | `/api/v1/tasks/{task_id}/leases` | supreme / worker_service | 获取租约；自动创建 Attempt |
| GET | `/api/v1/leases/{lease_id}` | 项目成员 | 读取租约 |
| POST | `/api/v1/leases/{lease_id}/renew` | 租约 owner / supreme | 续约，需 `epoch` |
| POST | `/api/v1/leases/{lease_id}/release` | 租约 owner / supreme | 释放，需 `epoch` |
| POST | `/api/v1/leases/{lease_id}/revoke` | supreme / developer | 撤销，需 `reason` |
| POST | `/api/v1/attempts/{attempt_id}/transitions` | 租约所属 Worker owner（worker_service） | 需 `X-Lease-Id` 与 `X-Lease-Epoch`；校验实例在线且未被新 boot 替换；supreme/developer/agent 不得代写 |
| POST | `/api/v1/tasks/{task_id}/transitions`（`start_execution` / `execution_succeeded` / `execution_failed`） | 当前活跃租约所属 Worker owner（worker_service） | 必须有当前 Revision 的活跃租约；同步推进 Attempt；人工治理覆盖不在本批范围 |
| POST | `/api/v1/tasks/{task_id}/attempts` | — | 已关闭，固定返回 `409 lease_required` |

获取租约请求：

```json
{
  "worker_id": "WRK-...",
  "worker_instance_id": "INS-...",
  "revision_id": "REV-...",
  "ttl_seconds": 60
}
```

响应：

```json
{
  "attempt": {"id": "ATT-...", "status": "pending", "lease_epoch": 1},
  "lease": {"lease_id": "LSE-...", "epoch": 1, "status": "active", "expires_at": "..."}
}
```

约束：

- 任务必须处于 `ready` 或 `running`；
- `revision_id` 必须是任务当前修订；
- 实例必须 `online` 且属于该 Worker；
- 同一任务最多一个 `active` 租约（部分唯一索引）；
- 同一实例最多一个 `active` 租约（部分唯一索引）；
- `epoch = max(epoch)+1`。

## 4. 错误码

| code | HTTP | 触发 |
|---|---|---|
| `lease_required` | 409 | 缺租约/旧 Attempt 入口 |
| `lease_conflict` | 409 | 任务或实例已有活跃租约 |
| `invalid_lease` | 409 | 任务状态/租约头格式/租约与 Attempt 不匹配 |
| `stale_epoch` | 409 | epoch 过期或实例不匹配 |
| `lease_revoked` | 409 | 租约已撤销 |
| `lease_expired` | 409 | 租约过期或非 active |
| `worker_offline` | 409 | 实例离线/撤销，或旧 boot 心跳 |
| `instance_superseded` | 409 | 已被新 boot 替换的旧实例尝试 resume/写入 |
| `worker_paused` | 409 | 实例暂停 |
| `worker_heartbeat_deprecated` | 409 | 使用已废止的 Worker 级心跳 |
| `invalid_resource_limit` | 422 | Worker/实例资源限制非法：类型、负数、NaN/inf、越界、未知键 |
| `resource_slot_exceeded` | 409 | 实例槽位超过 Worker 总槽位（防御检查） |
| `resource_exceeded` | 409 | 实例超硬限或指标缺失/非法，需 resume |
| `revision_mismatch` | 409 | 租约/修订与任务当前修订不一致 |
| `revision_superseded` | 审计字段 | 修订更新时撤销旧租约 |
| `invalid_worker_owner` | 422 | owner 不是 worker_service |
| `worker.owner` 拒绝 | 403 | 非 owner 操作实例 |
| `execution.owner` 拒绝 | 403 | 非租约持有 Worker 写执行事实（含 supreme/developer/agent） |

## 5. 审计动作

- `worker.instance.registered`
- `worker.instance.heartbeat`
- `worker.instance.paused` / `resumed` / `offline`
- `lease.acquired` / `renewed` / `released` / `revoked`
- `lease.expired`（扫描）
- `lease.renew.rejected` / `lease.release.rejected` / `lease.acquire.rejected`（拒绝审计）
- `attempt.transition.rejected` / `task.transition.rejected`（拒绝审计）
- `worker.resource_limit.rejected` / `worker.instance.resource_limit.rejected`（配置拒绝）
- `worker.instance.offline`（心跳超时/新 boot 替换）
- `attempt.*` 沿用既有审计；`task.transition` 触发执行类转换时同步记录 `attempt.transition` 与 `lease.released`

## 6. 限制

- 本批仅 loopback；无 TLS、无限流、无 Token 轮换。
- 租约到期/实例离线由写入路径先独立提交扫描事实，再在写事务内重新校验；`list/get` 也在独立事务内持久化。
- 新 boot 注册会下线同 Worker 旧实例并撤销其租约，旧实例不能 heartbeat/resume/续租/写执行事实。
- 同机双进程不等同跨物理机断电接力。
