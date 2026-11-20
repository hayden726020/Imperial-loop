# 阶段 1 控制面 API 契约（V0.1）

| 项目 | 内容 |
|---|---|
| 版本 | V0.1（P0） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 绑定 | 默认 `127.0.0.1:8765`；不开放公网 |
| 认证 | Token；生产安全限制见 [子 PRD](06-sub-prd-ledger-v01.md) |
| 架构 | [中央控制面架构](02-architecture.md) |

## 1. 认证

```http
Authorization: Bearer <actor-token>
```

或：

```http
X-Actor-Token: <actor-token>
```

- 仅 `GET /health` 与 `POST /api/v1/auth/bootstrap` 不需要 Token。
- 缺失/无效/停用 Token：401 `unauthorized`，写 `auth.denied`。
- 角色越权/跨项目：403 `forbidden`，写 `auth.forbidden`，记录真实 `actor_id`。
- Token 只在 bootstrap/创建主体时返回一次；数据库仅保存 SHA-256 哈希。
- 客户端提交的 `created_by`/`actor_id` 不用于鉴权，操作主体由 Token 决定。

## 2. 错误体

```json
{"error": {"code": "revision_conflict", "message": "current revision changed before this request"}}
```

| HTTP | code | 含义 |
|---|---|---|
| 401 | `unauthorized` | 缺失/无效/停用 Token |
| 403 | `forbidden` | 角色或项目成员权限不足 |
| 404 | `not_found` | 对象不存在 |
| 409 | `already_bootstrapped` | 已有最高治理者 |
| 409 | `idempotency_conflict` | 同 key 不同 payload |
| 409 | `revision_conflict` | 旧 revision 写回/并发冲突 |
| 409 | `version_conflict` | Task 版本过期 |
| 409 | `invalid_transition` | 非法生命周期转换 |
| 409 | `invalid_attempt_transition` | 非法 Attempt 转换 |
| 409 | `conflict` | 数据库唯一约束冲突 |
| 422 | `idempotency_key_required` | 写请求缺少幂等键 |
| 422 | `validation_error` | 请求体非法 |
| 500 | `internal_error` | 数据库内部错误（不返回堆栈/路径） |

## 3. 健康与认证

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 公开；迁移数/版本/数据库 |
| POST | `/api/v1/auth/bootstrap` | 首次创建最高治理者；返回 `{actor, token}` |
| GET | `/api/v1/auth/me` | 当前主体 |

Bootstrap 示例：

```json
{"name": "Governor"}
```

Bootstrap 响应（Token 仅此一次）：

```json
{"actor": {"id": "AG-...", "actor_type": "supreme_governor"}, "token": "<one-time-token>"}
```

## 4. 主体与项目

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/v1/actors` | supreme | 建主体；返回 `{actor, token}` |
| GET | `/api/v1/actors` | supreme | 主体列表 |
| GET | `/api/v1/actors/{id}` | supreme | 主体 |
| POST | `/api/v1/agents` | supreme | 兼容端点；创建 agent_service 主体 |
| GET | `/api/v1/agents` | supreme | 兼容主体列表 |
| GET | `/api/v1/agents/{id}` | supreme | 兼容主体 |
| POST | `/api/v1/projects` | supreme | 建项目 |
| GET | `/api/v1/projects` | 认证 | supreme 全部；其他仅成员项目 |
| GET | `/api/v1/projects/{id}` | 成员/ supreme | 项目 |
| POST | `/api/v1/projects/{id}/members` | supreme | 授权成员 |
| GET | `/api/v1/projects/{id}/members` | supreme | 成员列表 |

创建主体：

```json
{"name": "Development Lead", "actor_type": "developer"}
```

`actor_type`：`supreme_governor`、`developer`、`tester`、`agent_service`、`worker_service`。

## 5. 任务

### 5.1 创建

`POST /api/v1/tasks`（developer/supreme；需幂等键）

```json
{
  "project_id": "<project-id>",
  "title": "Persist the ledger",
  "goal": "Create a durable task",
  "priority": "P1",
  "difficulty": "D2",
  "acceptance_criteria": ["restart keeps state"],
  "constraints": ["no model call"]
}
```

响应：`{"task": {...}, "revision": {...}}`。

### 5.2 列表/读取

- `GET /api/v1/tasks?project_id=&lifecycle_status=&limit=&offset=`
- `GET /api/v1/tasks/{id}`：Task 字段 + `revision`（当前 Revision）。
- 非 supreme 仅返回授权项目任务。

### 5.3 修改/版本

`PATCH /api/v1/tasks/{id}`（developer/supreme；需幂等键）

```json
{"expected_revision_no": 1, "title": "Task v2", "goal": "Goal v2"}
```

`POST /api/v1/tasks/{id}/revisions`

```json
{
  "expected_revision_no": 1,
  "title": "Task v2",
  "goal": "Goal v2",
  "acceptance_criteria": [],
  "constraints": []
}
```

- 旧 revision -> 409 `revision_conflict`；
- 任务主表 `title`/`goal`/`priority`/`difficulty` 同步到最新 Revision；
- `GET /api/v1/tasks/{id}/revisions`、`GET /api/v1/tasks/{id}/revisions/{revision_no}`。

## 6. 六维状态与转换

`POST /api/v1/tasks/{id}/transitions`（角色受限；需幂等键）

```json
{
  "transition": "ready",
  "expected_lifecycle_status": "draft",
  "expected_version": 1,
  "payload": {}
}
```

合法转换：

```text
ready
start_execution -> execution_succeeded | execution_failed
start_test -> test_passed | test_failed
begin_merge -> merge
begin_build -> build_succeeded | build_failed
begin_release -> release
begin_acceptance -> user_accepted | user_rejected
reopen / block / cancel
```

六维字段：

- execution_status：pending/running/succeeded/failed
- test_status：pending/running/passed/failed
- merge_status：not_applicable/pending/merged
- build_status：not_applicable/pending/succeeded/failed
- release_status：not_applicable/pending/released
- acceptance_status：pending/in_review/accepted/rejected

角色：tester 仅测试/验收类；agent_service 执行/测试类并允许 block；worker_service 不推进任务；developer/supreme 可研发管理类。项目角色与 actor_type 取交集：project_lead 映射 developer，tester 不能因 project_role 提权。

`/api/v1/auth/bootstrap` 与 `/api/v1/actors`（含 `/agents`）返回一次性明文 Token，因数据库禁止持久化明文且一次性 Token 不适合响应缓存，**不走 `idempotency_keys`**；调用方不能靠幂等重放再次取得 Token。

## 7. 事件与 Attempt

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/tasks/{id}/events` | 成员 | 任务事件 |
| POST | `/api/v1/tasks/{id}/attempts` | agent/worker/supreme | 当前 revision；任务 ready/running；需幂等键 |
| GET | `/api/v1/attempts/{id}` | 成员 | Attempt |
| POST | `/api/v1/attempts/{id}/transitions` | agent/worker/supreme | pending→running→succeeded/failed；需幂等键 |

## 8. Worker

| 方法 | 路径 | 权限 |
|---|---|---|
| POST | `/api/v1/workers` | supreme/worker_service；需幂等键 |
| GET | `/api/v1/workers` | supreme/worker_service |
| GET | `/api/v1/workers/{id}` | supreme/worker_service |
| POST | `/api/v1/workers/{id}/heartbeats` | supreme/worker_service；需幂等键 |
| GET | `/api/v1/workers/{id}/heartbeats` | supreme/worker_service |

## 9. 审计

`GET /api/v1/audit?project_id=&object_type=&object_id=&actor_id=&limit=`

- supreme：全部；
- 其他：仅授权项目；无授权项目返回空；
- 审计包含 `auth.denied`/`auth.forbidden` 与真实主体。

## 10. 生产限制

- 本批 Token 无过期/轮换/限流/TLS/集中密钥管理；仅限 loopback `[需开发]`；
- 不得在非可信网络暴露；
- 不记录 Token 明文；测试 Token 运行时生成 `[实测]`。