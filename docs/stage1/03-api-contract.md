# 阶段 1 控制面 API 契约

| 项目 | 内容 |
|---|---|
| 版本 | v0.1（第一批） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 绑定 | `127.0.0.1:8765`（默认；不开放公网） |
| 认证 | 本批未实现；仅本地开发 `[需开发]` |

## 1. 通用约定

- Base path：`/api/v1`
- 所有写 POST 必须带 `Idempotency-Key` 请求头；同一 key 同 payload 重放同一结果，不同 payload 返回 409。
- 时间格式：UTC ISO 8601。
- 错误体：

```json
{"error": {"code": "revision_conflict", "message": "current revision changed before this request"}}
```

错误码：

| HTTP | code | 含义 |
|---|---|---|
| 404 | `not_found` | 对象不存在 |
| 409 | `idempotency_conflict` | 同 key 不同 payload |
| 409 | `revision_conflict` | 旧 Revision 写回 |
| 409 | `version_conflict` | Task 版本过期 |
| 409 | `invalid_transition` | 非法生命周期转换 |
| 409 | `invalid_attempt_transition` | 非法 Attempt 转换 |
| 422 | `idempotency_key_required` | 写请求缺少幂等键 |

## 2. 健康与迁移

`GET /health`

```json
{"status":"ok","database":"ok","service":"control-plane","migrations":1,"schema_version":"001_initial"}
```

## 3. 身份与项目

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| POST | `/projects` | `{"name","description?"}` | 项目；幂等 |
| GET | `/projects/{id}` | — | 返回项目对象 |
| POST | `/agents` | `{"name","kind","role"}` | 身份；kind=human/agent/system；幂等 |
| GET | `/agents/{id}` | — | 返回身份对象 |

## 4. Worker

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| POST | `/workers` | `{"name","capabilities?","resource_limits?"}` | 注册 Worker；幂等 |
| GET | `/workers/{id}` | — | Worker 对象 |
| POST | `/workers/{id}/heartbeats` | `{"status","metrics?"}` | 心跳；幂等，同一 key 只一条 |
| GET | `/workers/{id}/heartbeats` | — | 心跳列表 |

## 5. 任务与修订

`POST /tasks`

```json
{
  "project_id": "PRJ-...",
  "title": "Persist the ledger",
  "goal": "Create a durable task",
  "priority": "P1",
  "difficulty": "D2",
  "acceptance_criteria": ["restart keeps state"],
  "constraints": ["no model call"],
  "created_by": "AG-..."
}
```

响应：

```json
{"task": {"id": "TASK-...", "lifecycle_status": "draft", "...": "..."},
 "revision": {"id": "REV-...", "revision_no": 1, "...": "..."}}
```

`GET /tasks/{id}` 返回 Task 对象（含 `current_revision_no`、`version` 与四个状态字段）。

`POST /tasks/{id}/revisions`：

```json
{
  "expected_revision_no": 1,
  "title": "Revision two",
  "goal": "Add restart evidence",
  "acceptance_criteria": ["restart"],
  "constraints": [],
  "created_by": "AG-..."
}
```

`expected_revision_no` 不匹配返回 409 `revision_conflict`。

## 6. 状态转换

`POST /tasks/{id}/transitions`

```json
{
  "transition": "ready",
  "expected_lifecycle_status": "draft",
  "expected_version": 1,
  "payload": {},
  "actor_id": null
}
```

转换：

`ready`、`start_execution`、`execution_succeeded`、`execution_failed`、`start_test`、`test_passed`、`test_failed`、`begin_merge`、`merge`、`begin_release`、`release`、`block`、`cancel`。

响应：`{"task": {...}, "event": {...}}`。

## 7. 执行尝试

| 方法 | 路径 | 请求 | 说明 |
|---|---|---|---|
| POST | `/tasks/{id}/attempts` | `{"revision_id","worker_id","agent_id","lease_id?"}` | 只允许当前 revision；任务需 ready/running；幂等 |
| GET | `/attempts/{id}` | — | Attempt 对象 |
| POST | `/attempts/{id}/transitions` | `{"expected_status","status","evidence?"}` | pending→running→succeeded/failed；pending→cancelled |

## 8. 只读中台

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/tasks/{id}/events` | 任务事件（含 transition、created、revision） |
| GET | `/audit?object_type=&object_id=&limit=` | 审计列表 |

## 9. 未来契约（未实现）

- `Authorization`/actor 鉴权、项目隔离、测试员受限；
- Worker 主租约、心跳超时、旧租约拒绝；
- GUI 分页/筛选与增量事件；
- DSH/CLI 适配事件；
- 发布/构建/复测对象。

这些问题在 P1 后续批次实现，不能由本批 API 冒充完成。