# Imperial-loop · 中央任务账本 V0.1 夜间研发报告

| 项目 | 内容 |
|---|---|
| 报告版本 | v1.0 |
| 日期 | 2026-11-21 |
| 分支 | `feat/stage1-control-plane` |
| 基线 | P0 `58e61c5`、M2 `b59c317`，基点 `origin/main` `7c06888` |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |

## 结论

**P0 + P1（M2）本地交付完成并可进入复审/验收**：中央账本 V0.1、最小 Token 鉴权/五角色 RBAC/项目隔离、六维状态、完整 API、Imperial Minimal 基础 GUI、TEST-01~10 自动化证据均已落盘；P0、M2 已分别提交。Grok 独立环境实测 `pytest 13/13 passed`、真实 uvicorn GUI HTTP E2E PASS、真实 uvicorn 重启 PASS、25 项 unittest OK `[实测]`。

但**不宣称阶段 1 整体完成**：浏览器真实 DOM 点击未验证 `[待验证]`；远程 `git fetch` 被沙箱拦截，未推送、未创建 PR；生产级 Token 生命周期/TLS/限流、真实 Worker 调度、模型额度、备份/RPO 与阶段 2 闭环仍未实现 `[需开发]`。

## 12 问交付回答

### 1. 本夜交付了什么，结论是什么？

交付两条已审查链路：

- **P0 账本 V0.1**：增量迁移 002、ActorIdentity/ProjectMembership、Token 鉴权、五角色 RBAC、项目隔离、六维状态机、Revision/Attempt 并发保护、完整 API、审计。
- **P1 基础 GUI**：FastAPI 同源托管 `/` 与 `/assets`，六个真实视图，身份会话/bootstrap，任务创建/详情/状态/修订/历史/事件/审计，全部直连真实 API。

结论：P0/M2 完成并可验收；阶段 1 整体仍不完整（见第 12 问）。

### 2. 交付范围与 CORE 如何对应？

- CORE-001 中央账本：Project/Task/Revision/Event/Attempt/Audit 持久化。
- CORE-003 权限：最小 Token 鉴权、五角色 RBAC、项目成员隔离；生产化仍缺 `[需开发]`。
- CORE-004 身份：ActorIdentity（兼容 AgentIdentity 表）。
- CORE-005 Worker：注册、心跳、Attempt 基础；调度/租约未实现。
- CORE-012 GUI 契约：Imperial Minimal 六视图与只读/写 API。
- CORE-015 审计：auth.denied/auth.forbidden 与关键写操作审计。

详见 [V0.1 子 PRD](../stage1/06-sub-prd-ledger-v01.md) 与 [API 契约](../stage1/03-api-contract.md)。

### 3. 架构与技术选型是什么？

- Python 3.14 + FastAPI + SQLAlchemy 2.0 + SQLite（WAL、NORMAL、外键、busy timeout 5000ms）。
- 单进程中央服务默认绑定 `127.0.0.1:8765`；GUI 同源静态托管，零 Node 构建。
- 账本服务与 DSH 解耦，使用 `HostAdapter` 契约；未修改 DSH 安装包。
- 选 SQLite 是为本地单写者/ACID/可迁移；多 Worker 高并发前需 PostgreSQL `[需开发]`。

详见 [架构文档](../stage1/02-architecture.md)。

### 4. 数据模型与迁移是否兼容旧库？

- 新增 `migrations/002_ledger_v01.sql`；`001_initial.sql` 保持校验和不变。
- 002 为 `agent_identities` 增加 `actor_type/token_hash`，并按既有 `role` 回填 `actor_type`；新增 `project_memberships`；任务增加 `created_by/owner_actor_id/build_status/acceptance_status`。
- `tests/stage1/test_migrations.py` 验证 001 旧库 `role=supreme_governor` 升级后仍为 `supreme_governor`。
- 文件型 SQLite 启用 WAL、NORMAL、外键、busy timeout。

### 5. 鉴权、RBAC 与项目隔离如何生效？

- 支持 `Authorization: Bearer <actor-token>` 与 `X-Actor-Token`；数据库只存 SHA-256，Token 不落明文。
- `POST /auth/bootstrap` 仅无最高治理者时可用，返回一次性 Token；重复 409 `already_bootstrapped`。
- 五角色：supreme_governor、developer、tester、agent_service、worker_service。
- 项目权限取 `actor_type` 与 `project_role` 交集；`project_lead` 映射 developer；tester 不能因 project_role 提权。
- 所有带幂等键的写操作先鉴权再读写 `idempotency_keys`；401/403 写 `auth.denied`/`auth.forbidden`。
- 生产限制：无 Token 过期/轮换/撤销/限流/TLS/集中密钥管理 `[需开发]`。

### 6. 六维状态是否严格分离？

- `execution_status`、`test_status`、`merge_status`、`build_status`、`release_status`、`acceptance_status` 独立字段。
- 生命周期：draft → ready → running → awaiting_test → testing → test_passed → merge_pending → merged → build_pending → built → release_pending → released → awaiting_acceptance → accepted。
- 支持 `reopen`、`block`、`cancel`；未测试合并、未构建发布、未发布验收、未构建直接验收等非法越级返回 409 `invalid_transition`。
- `build_status` 取值：not_applicable/pending/succeeded/failed。

### 7. 并发与幂等如何保护？

- 每个写 POST 需 `Idempotency-Key`；同 key 同 payload 返回原响应，不同 payload 409，缺失 422。
- Revision 用 `expected_revision_no` + 条件 UPDATE + rowcount；5 线程同时基于同一 revision 修改仅 1 个成功。
- Task 转换用 `expected_lifecycle_status` + `expected_version`。
- Attempt 转换用 `UPDATE ... WHERE status=expected_status`，5 线程同时 pending→running 仅 1 成功、其余 409。
- 数据库异常走结构化 500 `internal_error`，事务回滚；测试注入 `OperationalError` 验证无半条记录。

### 8. API 是否完整且错误可读？

覆盖认证、actors/agents、projects/members、tasks 列表/详情/PATCH/revisions/transitions/events、attempts、workers/heartbeats、audit。统一错误体：

```json
{"error": {"code": "revision_conflict", "message": "current revision changed before this request"}}
```

401/403/404/409/422/500 均有稳定 code；GUI 如实显示后端 code/message，不伪造成功。完整端点见 [API 契约](../stage1/03-api-contract.md)。

### 9. 基础 GUI 是否真实、安全、符合视觉规范？

- `/` 返回静态页，`/assets/styles.css`、`/assets/app.js` 由 FastAPI 托管；零 Node。
- 六视图：任务列表/创建/详情/六维状态/版本历史/事件与审计；全部调用真实 API。
- 配色令牌：御金 `#C4A052`、石墨黑 `#202428`、暖瓷白 `#F7F7F5`、纯白 `#FFFFFF`、细边框 `#E7E8E6`、8–12px 圆角；功能状态色独立。
- Token 仅 `sessionStorage` + `X-Actor-Token`；退出清除；401 自动清会话。
- API 文本全部 `textContent`/DOM 构建；`app.js` 无 `innerHTML`；无 Mock 数据；错误如实展示。
- 浏览器真实 DOM 点击尚无本机无头浏览器证据 `[待验证]`；真实 HTTP GUI 链路已由 Grok/uvicorn E2E 验证 `[实测]`。

### 10. TEST-01~TEST-10 结果如何？

| 编号 | 结果 |
|---|---|
| TEST-01 | 任务创建 + SQLite `project_id/created_by/revision 1` 核验 PASS |
| TEST-02 | PATCH/Revision 历史与主表标题/目标同步 PASS |
| TEST-03 | 旧 revision 409；5 线程并发仅 1 成功 PASS |
| TEST-04 | 同 key 幂等/不同 payload 409/缺失 key 422 PASS |
| TEST-05 | 401/403、跨项目、五角色、project_role 交集、审计 PASS |
| TEST-06 | 六维合法链路、reopen、非法越级 PASS |
| TEST-07 | 本机 create_app 重启 PASS；真实 uvicorn 重启由 Grok PASS `[实测]` |
| TEST-08 | 任务/版本/事件/审计一致性 PASS |
| TEST-09 | 404/422/409 与注入 DB 异常 500/回滚 PASS（API 用例供 pytest） |
| TEST-10 | 静态资源 + GUI 真实 API 全链路 + SQLite PASS（Grok pytest/uvicorn E2E） |

Grok 复审实测：`pytest 13/13 passed`；`stage1_gui_e2e_check.py` PASS；`stage1_http_restart_check.py` PASS；`stage1_api_checks.py` PASS；`stage1_checks.py` TEST-01~09 PASS；`unittest 25 tests OK` `[实测]`。

### 11. 如何启动与验证？

```powershell
python -m control_plane
```

默认 `http://127.0.0.1:8765/`。环境变量：`IMPERIAL_HOST`、`IMPERIAL_PORT`、`IMPERIAL_DB_URL`、`IMPERIAL_BOOTSTRAP_TOKEN`。默认只监听 loopback，不开放公网。

验证命令：

```powershell
python scripts/stage1_checks.py
python scripts/stage1_api_direct_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
python -m pytest tests/stage1 -v -p no:cacheprovider
python scripts/stage1_gui_e2e_check.py
```

本机前三项/回归与 `git diff --check` 均 EXIT=0；pytest/真实 uvicorn 由具备端口权限的 Grok 环境实测通过；本机不冒充 HTTP 证据。

### 12. 未完成、风险与下一步？

- 浏览器真实 DOM 点击/无头浏览器渲染 `[待验证]`。
- 生产 Token 生命周期、TLS、限流、集中密钥管理 `[需开发]`。
- 真实 Worker 守护进程、主租约、断电恢复、模型准入/额度 `[需开发]`。
- SQLite 单写者高并发、PostgreSQL、备份/RPO/RTO `[待验证]`。
- 阶段 2 的 CLI/Git/PR/CI/刑部独立验收/发布链未实现；阶段 1 整体未完成。
- 远程 `git fetch` 在本会话被沙箱拦截，未推送、未创建 PR；按指令停止，不重试、不强推、不合并。
- 其他 Bot 的 `Plan/灵光一现.txt` 未读取、未修改、未提交。

## 提交与状态

- P0：`58e61c52853d6a6c5dcf2c91486bac6219cb83a5`
- M2：`b59c3176d28d5dbc357917e16dcb856df6be56c6`
- 本报告提交后以独立 docs 提交落盘；未推送、未合并。
- 本报告不宣称阶段 1 全部完成；只证明 P0/M2 已通过本地与 Grok 复审，并明确剩余生产化与阶段 2 缺口。