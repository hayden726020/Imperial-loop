# 阶段 1 子 PRD：中央任务账本 V0.1（P0）

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.1（P0 里程碑） |
| 状态 | 已准入 / 实现与本地验证中 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 分支 | `feat/stage1-control-plane`（基点 `6e81364`） |
| 主责 | 大肥龙规划师；执行：哦鲸鲸 |
| 依据 | `Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx`、[阶段 1 架构](02-architecture.md)、[API 契约](03-api-contract.md) |

## 1. 目标与真实问题

阶段 1 必须先解决“任务事实只有一个逻辑源”。V0.1 在批次 1 的账本之上补齐：

- 真实 Token 身份认证与五角色 RBAC；
- 项目成员隔离；
- 六维交付状态分离（执行/测试/合并/构建/发布/用户验收）；
- 完整任务/版本/事件/尝试/Worker/审计 API；
- 并发写入与幂等重放的稳定错误语义；
- 可复现的 TEST-01—TEST-09 证据。

没有这些能力，阶段 2 的正常、返工、受阻闭环都会把“Agent 完成”“测试通过”“合并”“构建”“发布”“用户验收”混成一个“完成”。

## 2. 范围与非目标

### 2.1 范围

- `migrations/002_ledger_v01.sql` 增量迁移；`001_initial.sql` 保持校验和不变；
- `ActorIdentity`（兼容 `AgentIdentity` 表）、`ProjectMembership`；
- Token 哈希认证、bootstrap、五角色授权；
- 项目/成员/任务/版本/事件/Attempt/Worker/审计 API；
- 六维状态机与 `reopen`、`block`、`cancel`；
- 并发 Revision 保护与幂等重放修复；
- TEST-01—TEST-09 服务层/API 目标测试；
- 本 PRD 与 API 契约文档。

### 2.2 非目标

- 不实现完整阶段 2 的 CLI/Git/PR/CI/刑部闭环；
- 不实现 Worker 守护进程、主租约抢占、断电接力；
- 不实现 GUI 页面、WebSocket、通知；
- 不实现模型/额度调度或任何付费模型调用；
- 不修改 `Plan/`、DSH 安装包、远端 `main`；
- 不提交 Git；等待自测通过后独立审查再提交。

## 3. 五角色权限矩阵

| 动作 | supreme_governor | developer | tester | agent_service | worker_service |
|---|---|---|---|---|---|
| 建项目/建主体/授权成员 | 允许 | 禁止 | 禁止 | 禁止 | 禁止 |
| 项目列表/读取 | 全部 | 仅授权项目 | 仅授权项目 | 仅授权项目 | 仅授权项目 |
| 建任务/改任务/建 Revision | 允许 | 授权项目 | 禁止 | 禁止 | 禁止 |
| 读任务/版本/事件 | 全部 | 授权项目 | 授权项目 | 授权项目 | 授权项目 |
| 研发流转（ready/execution/merge/build/release） | 允许 | 授权项目 | 仅测试/验收流转 | 执行/测试类，含 block | 禁止 |
| 测试流转（start_test/test_passed/test_failed） | 允许 | 授权项目 | 授权项目 | 允许 | 禁止 |
| 验收流转（begin_acceptance/user_accepted/user_rejected） | 允许 | 授权项目 | 授权项目 | 禁止 | 禁止 |
| 创建/推进 ExecutionAttempt | 允许 | 禁止 | 禁止 | 授权项目 | 授权项目 |
| 注册 Worker/心跳/查询 Worker | 允许 | 禁止 | 禁止 | 禁止 | 允许 |
| 审计查询 | 全部 | 授权项目 | 授权项目 | 授权项目 | 授权项目 |
| 跨项目读写 | 禁止（supreme 除外） | 禁止 | 禁止 | 禁止 | 禁止 |

所有拒绝写 `AuditEvent(action="auth.forbidden")`，无效/停用 Token 写 `auth.denied`；操作主体来自真实认证上下文，禁止客户端伪造 `actor_id`。

项目内权限取 `actor_type` 与 `project_role` 的交集：`project_lead` 在 V0.1 映射为 developer 能力；developer 以 tester 加入某项目时只拥有 tester 权限；tester 即使以 developer/project_lead 加入，也不能获得 developer 提权。`project_role` 仅允许 `project_lead | developer | tester | agent_service | worker_service`，非法值返回 422 `invalid_project_role`。

## 4. 六维状态分离

| 维度 | 取值 |
|---|---|
| execution_status | pending / running / succeeded / failed |
| test_status | pending / running / passed / failed |
| merge_status | not_applicable / pending / merged |
| build_status | not_applicable / pending / succeeded / failed |
| release_status | not_applicable / pending / released |
| acceptance_status | pending / in_review / accepted / rejected |

生命周期：

```text
draft -> ready -> running -> awaiting_test -> testing -> test_passed
-> merge_pending -> merged -> build_pending -> built
-> release_pending -> released -> awaiting_acceptance -> accepted
```

- `execution_failed`、`test_failed`、`build_failed`、`acceptance_rejected`、`blocked` 可 `reopen` 回到 `ready`；
- `block`、`cancel` 按角色与前置状态执行；
- 未测试直接合并、未构建直接发布、未发布直接验收等一律 409 `invalid_transition`。

## 5. 并发与幂等

- 每个写 POST 带 `Idempotency-Key`；同 key 同 payload 返回原响应；不同 payload 409；
- `PATCH`/Revision 使用 `expected_revision_no` + `UPDATE ... WHERE` 行数校验；并发仅允许 1 个成功，其余 409；
- Task 状态转换用 `expected_version` + `expected_lifecycle_status`；
- SQLite 文件型启用 WAL、`synchronous=NORMAL`、外键、busy timeout 5000ms；
- 数据库异常统一结构化 500，不返回堆栈或路径；事务回滚不保留脏数据。

## 6. 最小 Token 认证与生产限制

- 支持 `Authorization: Bearer <actor-token>` 与 `X-Actor-Token: <actor-token>`；
- 数据库仅存 SHA-256 哈希；响应/日志/普通查询不返回 Token；
- `POST /api/v1/auth/bootstrap` 仅在无 `supreme_governor` 时可用，返回一次性明文 Token；重复调用 409；
- `/api/v1/auth/bootstrap` 与 `/api/v1/actors`（含 `/agents`）因返回一次性明文 Token 且数据库禁止持久化明文，**不写入 `idempotency_keys` 响应缓存**；调用方不得期望通过幂等重放再次取得 Token；
- `IMPERIAL_BOOTSTRAP_TOKEN` 仅在无最高治理者时自动初始化；
- 本实现**不包含** Token 过期、轮换、撤销列表、速率限制、TLS、集中密钥管理；不得在非可信网络暴露 `[需开发]`；
- 审计拒绝事件不得记录 Token 明文 `[实测]`。

## 7. TEST-01—TEST-10 验收条件

| 编号 | 条件 |
|---|---|
| TEST-01 | API 创建任务并核验 SQLite `project_id`、`created_by`、初始 Revision 1 |
| TEST-02 | PATCH + Revision 生成历史；任务主表标题/目标同步；历史完整 |
| TEST-03 | 旧 revision/version 409；5 并发同一 expected 仅 1 成功，其余 409，版本精确 +1 |
| TEST-04 | 同 key 同 payload 同结果；不同 payload 409；缺失 key 422 |
| TEST-05 | 401 未认证；403 跨项目/角色越权；tester 测试/验收允许、研发管理拒绝；审计含主体 |
| TEST-06 | 六维合法链路；reopen；未测合并/未构建发布/未发布验收 409 |
| TEST-07 | 真实进程重启（允许绑定时）保留任务/版本/事件/审计；不可绑定时用新 `create_app` + SQLite 校验 |
| TEST-08 | 任务状态、current revision、六维字段与 revisions/events/audit 一致 |
| TEST-09 | 422 非法输入、404 不存在、数据库异常结构化 500 且事务回滚 |
| TEST-10 | 真实 HTTP/uvicorn 全链路回归与 Token 生产安全评审（本批未完成）`[待验证]` |

## 8. 未决项与风险

- 真实 HTTP/uvicorn 测试在当前会话被沙箱拒绝，HTTP 路由未实测 `[待验证]`；
- Token 过期/轮换/限流/TLS/密钥管理未实现 `[需开发]`；
- GUI、Worker 守护进程、主租约/断电恢复未实现 `[需开发]`；
- SQLite 单写者并发上限；PostgreSQL 与备份/RPO 未验证 `[待验证]`；
- 历史 `Plan/灵光一现.txt` 为其他 Bot 文件，本批不读取、不修改 `[实测]`。

## 9. 完成定义

服务层 TEST-01—09 全部通过；API 目标测试文件就绪；阶段 0 回归通过；未提交、未推送、未合并；未验证项明确列出，等待独立审查。