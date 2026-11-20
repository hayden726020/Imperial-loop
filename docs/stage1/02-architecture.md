# 阶段 1 中央控制面架构

| 项目 | 内容 |
|---|---|
| 版本 | v0.1（第一批） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 状态 | 最小持久化账本已实现；认证/GUI/调度未实现 |

## 1. 设计目标

- 中央账本是唯一逻辑事实源；
- 中央可单独运行，不依赖 DSH 安装包；
- 所有正式状态写入都经过事务、幂等键与版本前置；
- 数据模型可迁移，未来可替换数据库；
- 不把模型、CLI、Git 或 GUI 的私有状态写进账本。

## 2. 技术选型与论证

| 选择 | 理由 | 代价 |
|---|---|---|
| Python 3.14 | 本机已具备；FastAPI/FastAPI TestClient/Pydantic/SQLAlchemy 可用 `[实测]` | 需锁定运行版本 |
| FastAPI | JSON API、OpenAPI 契约、依赖注入；适合未来 GUI/Worker | 需认证与中间件补齐 |
| SQLAlchemy 2.0 | ORM/事务/迁移可替换数据库；避免手写 SQL 扩散 | 需维护模型与 SQL 迁移一致性 |
| SQLite | 单文件、ACID、无外部服务、便于阶段 1 本地验证与备份 | 单写者；高并发前需 PostgreSQL |
| 自定义 SQL migration | 可见、可审计、无额外 Alembic 依赖 | 需自行校验 checksum |

结论：阶段 1 用 SQLite 做最小持久化是合适的；在进入多 Worker 高并发前必须评估 PostgreSQL 与备份/RPO。

## 3. 组件

```text
GUI/Worker (future)
      │ JSON API (localhost now)
      ▼
FastAPI control_plane.api
      ▼
LedgerService (transactions, idempotency, state rules)
      ▼
SQLAlchemy Session → SQLite file
      ▲
      └── schema_migrations / audit_events / task_events
```

- `control_plane/api.py`：HTTP 路由、错误映射、默认 loopback。
- `control_plane/service.py`：事务、状态机、幂等、审计。
- `control_plane/models.py`：九类账本模型。
- `migrations/001_initial.sql`：可回放初始 schema。
- `control_plane/adapters/base.py`：未来 DSH/Worker 适配契约；核心不导入 DSH。
- `control_plane/__main__.py`：`uvicorn` 启动，默认 `127.0.0.1:8765`。

## 4. 数据模型

| 模型 | 关键字段 | 说明 |
|---|---|---|
| Project | id、name、status、version | 项目隔离起点 |
| AgentIdentity | id、name、kind、role、status | 人类/Agent/系统身份；不等于 Worker |
| Worker | id、name、status、capabilities、resource_limits | 设备/执行资源 |
| WorkerHeartbeat | worker_id、status、metrics、idempotency_key | 心跳证据 |
| Task | id、project_id、lifecycle_status、execution/test/merge/release_status、current_revision_no、version | 稳定任务主体 |
| TaskRevision | task_id、revision_no、content_hash | 不可变修订 |
| TaskEvent | task_id、event_type、actor_id、payload、idempotency_key | 任务事实事件 |
| ExecutionAttempt | task_id、revision_id、worker_id、lease_id、status、attempt_no | 一次执行记录 |
| AuditEvent | actor、action、object、payload | 全局审计 |
| IdempotencyKey | scope、key、request_hash、response_json | 写请求幂等记录 |

## 5. 状态模型

生命周期：`draft → ready → running → awaiting_test → testing → test_passed → merge_pending → merged → release_pending → released`；另有 `failed`、`blocked`、`cancelled`。

四个独立字段：

- `execution_status`：pending/running/succeeded/failed
- `test_status`：pending/running/passed/failed
- `merge_status`：not_applicable/pending/merged
- `release_status`：not_applicable/pending/released

`Task.version` 每次变化递增；转换必须同时匹配 `expected_version` 与 `expected_lifecycle_status`，`UPDATE` 行数不为 1 即返回 409。

## 6. 幂等与并发

- 每个写 POST 需要 `Idempotency-Key`；
- 计算规范化 payload 的 SHA-256；同 key 同 payload 返回已存响应；同 key 不同 payload 返回 409；
- 幂等记录与业务写入同一事务；
- Revision 使用 `expected_revision_no` + `UPDATE ... WHERE current_revision_no`，旧请求不能覆盖新修订；
- SQLite 单写者限制了并发上限；阶段 2 前评估 PostgreSQL。

## 7. 安全边界

- 默认只绑定 `127.0.0.1:8765`，不开放公网；
- 不存储模型密钥、Token、Cookie；
- 本批暂无认证/项目级授权；API 不得在非可信网络暴露；
- 所有关键写操作写 `AuditEvent`；
- DSH/Worker 适配层必须另行实现身份与授权，不得把本机 `danger-full-access` 当作安全边界。

## 8. DSH 适配层

`HostAdapter` 只定义 `status()`/`emit(event)`；核心账本不导入 DSH。当前只提供 `LocalOnlyAdapter`，明确返回“未连接”。真实 DSH 适配留到稳定接口验证后；详见 `05-dsh-interface-probe.md`。

## 9. 未来扩展

- 认证/项目隔离/测试员权限；
- Worker 守护进程、主租约、旧租约拒绝；
- 备份/RPO/RTO 与 PostgreSQL；
- GUI 读取任务/事件/审计；
- 推送/通知与幂等重试；
- 模型/执行器准入与额度读取。