# 阶段 1 中央控制面架构（V0.1 / P1）

| 项目 | 内容 |
|---|---|
| 版本 | V0.1（P0 账本 + P1 基础 GUI） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 状态 | 持久化账本、Token 鉴权/RBAC、六维状态与基础 GUI 已实现；真实 Worker 调度/完整阶段 2 未实现 |

## 1. 设计目标

- 中央账本是唯一逻辑事实源；
- 中央可单独运行，不依赖 DSH 安装包；
- 所有正式状态写入都经过事务、幂等键、版本前置与执行点鉴权；
- 数据模型可迁移，未来可替换数据库；
- GUI 不自己保存第二套任务状态，只调用真实 API；
- 不把模型、CLI、Git 或 Worker 的私有状态写进账本。

## 2. 技术选型与论证

| 选择 | 理由 | 代价 |
|---|---|---|
| Python 3.14 | 本机已具备；FastAPI/Pydantic/SQLAlchemy 可用 `[实测]` | 需锁定运行版本 |
| FastAPI | JSON API、静态文件托管、依赖注入；GUI 同源 | 需继续补生产认证/限流 |
| SQLAlchemy 2.0 | ORM/事务/迁移可替换数据库 | 需维护模型与 SQL 迁移一致性 |
| SQLite | 单文件、ACID、便于本地验证与备份 | 单写者；多 Worker 前评估 PostgreSQL |
| 自定义 SQL migration | 可见、可审计、无额外 Alembic 依赖 | 需自行校验 checksum |
| 零 Node 静态 GUI | 无构建链、同源、部署简单 | 前端工程化能力有限 |

结论：阶段 1 用 SQLite 做最小持久化、用同源静态 GUI 做验收入口是合适的；多 Worker 高并发前必须评估 PostgreSQL、备份/RPO 与前端工程化。

## 3. 组件

```text
Browser (Imperial Minimal GUI)
      │ same-origin JSON API + X-Actor-Token
      ▼
FastAPI control_plane.api
      ├── auth/RBAC + idempotency + state rules
      ├── static control_plane/web/index.html/styles.css/app.js
      ▼
SQLAlchemy Session → SQLite file (WAL)
      ▲
      └── schema_migrations / audit_events / task_events
```

- `control_plane/api.py`：HTTP 路由、鉴权依赖、静态托管、错误映射、loopback。
- `control_plane/service.py`：事务、五角色 RBAC、项目权限交集、六维状态机、幂等、审计。
- `control_plane/models.py`：账本模型；`ActorIdentity` 兼容 `AgentIdentity` 表。
- `control_plane/web/`：零构建静态 GUI；只使用真实 API。
- `migrations/001_initial.sql`、`002_ledger_v01.sql`：可回放迁移；001 保持校验和不变。
- `control_plane/adapters/base.py`：未来 DSH/Worker 适配契约；核心不导入 DSH。
- `control_plane/__main__.py`：`uvicorn` 启动，默认 `127.0.0.1:8765`。

## 4. 数据模型

| 模型 | 关键字段 | 说明 |
|---|---|---|
| Project | id、name、status、version | 项目隔离起点 |
| AgentIdentity / ActorIdentity | id、name、kind、role、actor_type、token_hash、status | 人类/Agent/系统身份；Token 只存哈希 |
| ProjectMembership | project_id、actor_id、project_role、granted_by | 项目内角色 |
| Worker | id、name、status、capabilities、resource_limits | 设备/执行资源 |
| WorkerHeartbeat | worker_id、status、metrics、idempotency_key | 心跳证据 |
| Task | id、project_id、created_by、owner_actor_id、生命周期、六维字段、current_revision_no、version | 稳定任务主体 |
| TaskRevision | task_id、revision_no、content_hash | 不可变修订 |
| TaskEvent | task_id、event_type、actor_id、payload、idempotency_key | 任务事实事件 |
| ExecutionAttempt | task_id、revision_id、worker_id、lease_id、status、attempt_no | 一次执行记录 |
| AuditEvent | actor、action、object、project_id、payload | 全局审计 |
| IdempotencyKey | scope、key、request_hash、response_json | 写请求幂等记录 |

## 5. 状态模型

生命周期：`draft → ready → running → awaiting_test → testing → test_passed → merge_pending → merged → build_pending → built → release_pending → released → awaiting_acceptance → accepted`；另有 `failed`、`test_failed`、`build_failed`、`acceptance_rejected`、`blocked`、`cancelled`。

六个独立字段：

- `execution_status`：pending/running/succeeded/failed
- `test_status`：pending/running/passed/failed
- `merge_status`：not_applicable/pending/merged
- `build_status`：not_applicable/pending/succeeded/failed
- `release_status`：not_applicable/pending/released
- `acceptance_status`：pending/in_review/accepted/rejected

`Task.version` 每次变化递增；转换必须同时匹配 `expected_version` 与 `expected_lifecycle_status`，`UPDATE` 行数不为 1 返回 409。支持 `reopen`、`block`、`cancel`；未测试合并、未构建发布、未发布验收一律 409。

## 6. 鉴权、RBAC 与并发

- 支持 `Authorization: Bearer <actor-token>` 与 `X-Actor-Token: <actor-token>`；数据库仅存 SHA-256。
- 五角色：supreme_governor、developer、tester、agent_service、worker_service。
- 项目内权限取 `actor_type` 与 `project_role` 交集；`project_lead` 映射 developer；tester 不能因 project_role 提权。
- 所有带幂等键的写在查/写 `idempotency_keys` 前先鉴权；未授权返回 403，不探测 key。
- bootstrap/actors 返回一次性明文 Token，因不持久化明文，**不进入幂等响应缓存**。
- 每个写 POST 需要 `Idempotency-Key`；Revision/状态转换用条件 `UPDATE` 与 rowcount 校验。
- Attempt 状态转换使用 `UPDATE ... WHERE status=expected_status`，并发仅 1 个成功。
- SQLite 文件型启用 WAL、`synchronous=NORMAL`、外键、busy timeout 5000ms。

## 7. 安全边界与 GUI

- 默认只绑定 `127.0.0.1:8765`，不开放公网；
- `/health` 公开并返回 `bootstrapped`；其他 `/api/v1/*` 需要真实 Token；
- 页面 Token 存 `sessionStorage`，通过 `X-Actor-Token` 发送；退出即清除；
- 401/403/404/409/422/500 统一显示后端 `error.code`/`error.message`；
- 前端只用 `textContent`/DOM 节点渲染 API 文本，不使用 `innerHTML` 拼接；
- 本实现仍缺 Token 过期/轮换/撤销/限流/TLS/集中密钥管理，不得在非可信网络暴露 `[需开发]`；
- 所有关键写操作写 `AuditEvent`；DSH/Worker 适配层必须另行鉴权，不得把 `danger-full-access` 当安全边界。

## 8. 未来扩展

- Token 生命周期、限流、TLS、集中密钥管理；
- Worker 守护进程、主租约、旧租约拒绝、断电恢复；
- PostgreSQL、备份/RPO/RTO；
- 通知/推送与队列；
- 模型/执行器准入与额度读取；
- 更完整的 GUI 工程化与视觉验收。