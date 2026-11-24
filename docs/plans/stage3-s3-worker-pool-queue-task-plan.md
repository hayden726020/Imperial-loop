# 阶段 3 S3 任务计划：Worker 池、离线排队与恢复续排

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.2（Grok 首轮返工修订；待二次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage3-s2-worker-daemon-fencing` `3fd48ed458a66aa1180cece0973216ef7ab765df`；分支 `feat/stage3-s3-worker-pool-queue` |
| 关联子 PRD | [stage3-s3-worker-pool-queue-sub-prd.md](stage3-s3-worker-pool-queue-sub-prd.md) |
| 关联 CORE | CORE-005（主）；CORE-003 / 007 / 015（支撑） |
| 当前阶段 | ST3-S3-01 编码前契约（**本批只出两份文档，不写业务代码、测试或迁移**） |
| 治理口径 | 哈基米代理总管为唯一指令口径；Grok 只读独立复核；工程代码 PR 在产品刑部验收前不合并 |

## 1. 目标与完成定义

**本阶段（ST3-S3-01）完成定义**：

- 子 PRD 与任务计划落盘，覆盖队列模型、容量视图、入队/取消、状态联动、`claim-next`、回收重入队、Worker 侧集成、迁移断言清单与诚实边界；
- 未修改任何业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`git diff --check`、行尾/CRLF 检查通过；
- 由 Grok 做契约准入评审，通过后进入 S3-02。

**整切片完成定义（后续任务合计）**：

- 008 迁移落地，`001`–`007` 校验和不变，5 个硬断言文件同步 7→8；
- 容量视图、入队/取消/排队视图、`claim-next`、自动重入队全部可用；
- 全池离线安全等待、恢复续排、优先级+FIFO、断线重入队与双 Daemon 并发领取可复现；
- `tests/stage3_worker_pool` 全绿；既有 154 项与 `test_worker_daemon_unit.py` 6 条零退化；
- `ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`git diff --check` 全绿；
- Grok 独立工程复核通过；未合入 `main`、未产品刑部验收。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST3-S3-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST3-S3-02 ~ S3-07 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST3-S3-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/测试/迁移；不改既有文件 |
| ST3-S3-02 | 008 迁移与断言同步 | `migrations/008_worker_pool_queue.sql`；`models.py` 映射；5 个文件迁移断言 7→8；全仓复查 | 不改 `001`–`007`；不改动态计算文件；不改业务断言 |
| ST3-S3-03 | 服务层队列内核 | 容量视图投影；入队/取消；`_transition_task_core` 自动出队；`_reclaim_lease` 自动重入队；`_acquire_lease_locked` 抽取；审计/task_event | `acquire_lease` 对外行为逐字不变；**内核不做 `_idempotent`（外层 `claim-next` 统一幂等）**；不新增 lifecycle；非白名单路径不动队列 |
| ST3-S3-04 | `claim-next` 与 API/Schema | 5 个新端点；请求模型；动作键：视图 `worker.discover`；入队与取消 `worker.queue.manage` = `{supreme_governor, developer, agent_service}`；领取 `worker.pool.claim` = `{supreme_governor, worker_service}` | 权限集合沿用既有映射；**先 404/403 再抢写锁，锁内不调 `_deny`/`_record_rejection`**；任务级 404/跨项目 403；单对象统一 404 |
| ST3-S3-05 | Worker 侧集成 | `WorkerClient.claim_next_queued_task`；`WorkerDaemon.poll_once` | 遵守不可重入 `_claim_lock`；不改 `run/beat/start/stop`；`FakeClient` 6 条零退化 |
| ST3-S3-06 | 测试包 | `tests/stage3_worker_pool/`（conftest/helpers/用例） | `tempfile`；helper 不以 `test` 开头；ASGI 适配器；默认注入确定性健康指标 |
| ST3-S3-07 | 全量自测与回执 | 命令、退出码、计数、未验证项 | 不报“应该通过”；失败先读错误 |
| ST3-S3-08 | 独立复核 | Grok 只读评审 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（S3-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/*.py control_plane/worker/*.py
python -B -m ruff check --no-cache control_plane tests
python -B -m pytest -p no:cacheprovider tests/stage3_worker_pool -v
python -B -m pytest -p no:cacheprovider tests/stage1_worker/test_worker_daemon_unit.py -v
python -B -m pytest -p no:cacheprovider tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage3_worker_fencing tests/stage3_worker_daemon -v
python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission -q
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git diff --check
```

契约阶段（本批）仅跑：

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

说明：若 ASGI/`socketpair` 被执行环境拒绝，如实标“HTTP 未实测”，不得以服务层结果冒充。

## 4. 关键验收用例

### 4.1 迁移

| 编号 | 场景 | 断言 |
|---|---|---|
| MIG-01 | 全量迁移 | 动态目录排序恰好 `001`–`008`；`/health.migrations == 8`；`schema_version == "008_worker_pool_queue"` |
| MIG-02 | 旧迁移不变 | `001`–`007` 文件 SHA-256 与 `schema_migrations.checksum` 未变；既有 154 项仍过 |
| MIG-03 | 断言同步 | 5 个硬断言文件共 **14 行**同步 7→8 + 文件名 + schema_version；动态文件（test_migrations/test_restart/test_worker_service/test_admission_dispatch/stage1_checks）保持动态 |

### 4.2 队列正向

| 编号 | 场景 | 断言 |
|---|---|---|
| QUEUE-01 | 容量视图 | 在线/暂停/超限/槽位/`eligible`/`unavailable_reason` 与真实表一致；无租约历史 Worker 不出现 |
| QUEUE-02 | 全池离线与冷启动 | 入队 200；任务仍 `ready`；`worker_pool_queue` 1 条 `queued`；无租约产生。**新注册、无租约历史的 Worker** 上线后 `claim-next` 可领取（候选基于请求 `project_id` 的 `worker_service` 成员，不复用 `_worker_project_ids`），Fencing 正常、任务进入 `running` |
| QUEUE-03 | 优先级+FIFO | `P0` 先于 `P3`；同优先级按 `enqueued_at,id` |
| QUEUE-04 | 断线自动重入队 | 白名单回收后新增 `queued`（`requeue_count+1`、`last_requeue_reason`）；审计/task_event；新 Worker 接力 `fencing_token` 递增、`lease_handoffs` 1 条；**已有活跃 `queued` 时跳过插入、不重复递增** |
| QUEUE-05 | 双 Daemon 并发 | 每任务恰 1 胜者；另一 Worker 取不同任务或空队列；无重复 active、无超售 |
| QUEUE-06 | 取消出队 | `block`/`cancel` 后活跃排队项 `cancelled`，任何 Worker 都领不到 |
| QUEUE-07 | 重复入队/幂等 | 同键同体 200（**先于重复判断**）；同键不同体 409 `idempotency_conflict`；重复 409 `duplicate_queue_entry` |

### 4.3 负向

| 编号 | 场景 | 断言 |
|---|---|---|
| NEG-Q1 | 跨项目/非成员 | 视图/入队/取消 403；单对象跨项目 404 |
| NEG-Q2 | 非法角色 | worker **不带 `Idempotency-Key`** 入队 → 403（角色 403 先于缺键 422）；developer `claim-next` 403 |
| NEG-Q3 | 非 ready / 有租约 / 无准入 | 分别 409 `task_not_queueable` / `active_lease_exists` / `dispatch_not_ready` |
| NEG-Q4 | 非法 priority | 422 `invalid_queue_priority` |
| NEG-Q5 | 暂停/超限/槽位用尽领取 | 409 `worker_paused` / `worker_resource_limit_exceeded` / `resource_slot_exceeded`，零租约 |
| NEG-Q6 | 空队列 | 200 `{"claimed": null, "reason": "empty"}`，不崩溃、不置 abort |
| NEG-Q7 | 候选跳过 | `invalid_lease`/`lease_conflict`/`stale_*` 仅跳过继续；非 `ready` 候选不被派发 |

### 4.4 回归

| 编号 | 场景 | 断言 |
|---|---|---|
| REG-Q1 | 既有 154 | 全部通过（仅 5 文件迁移断言 7→8） |
| REG-Q2 | Daemon 单测 | `test_worker_daemon_unit.py` 6/6；`run/beat/stop` 行为不变 |
| REG-Q3 | `acquire_lease` 原契约 | 对外错误码/审计/幂等/响应不变；Fencing 与 handoff 用例全过 |

## 5. 依赖与阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| 5 个迁移断言文件可同步 | `[实测]`：行号已定位 | 154 回归失败 | S3-02 逐行改并复查 |
| `_acquire_lease_locked` 抽取不改变对外行为 | 待 S3-03 实现验证 | 既有租约用例失败 | 抽取后跑原契约回归 |
| 队列重入队保留原 `enqueued_at` | Grok 已确认；需补幂等 | 已有活跃 `queued` 时唯一索引冲突 | 跳过插入，`requeue_count` 不递增 |
| `claim-next` 候选资格 | 误用租约历史则新 Worker 领不到第一单 | QUEUE-02 失败 | 候选基于请求 `project_id` 的 `worker_service` 成员 |
| 写锁后审计自锁 | `_deny`/`_record_rejection` 另开会话 | 跨项目 403 死锁 | 先 404/403 再抢锁；锁内只抛 `DomainError` |
| 双 Daemon 并发 `claim-next` | 依赖显式写锁 | `database is locked` | 沿用 ST3-S2 写锁 + 409 映射 |
| Grok ST3-S3-01 准入 | 待评审 | 不得动工 | Grok 通过后 |

### 5.1 合并前门禁

- 本切片工程代码 PR 在产品刑部独立验收通过前不合并；
- Grok 复核与绿色 CI 均不替代刑部；
- 不推送、不开 PR，除非收到明确指令。

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`git diff --check`、行尾/CRLF、`git status --short`；
- 编码阶段：命令输出、退出码、测试计数、DB 断言（脱敏）、`/health` 输出；
- 不写入用户名、主机名、绝对机器路径、令牌；临时目录一律 `tempfile`。

## 7. 明确不做

- 不写任何业务代码、测试或迁移（本批）；
- 不改 `001`–`007`；不新增角色/改五角色 RBAC/`PROJECT_ROLE_CAP`；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不新增 lifecycle 值、不绕过 Fencing/RBAC、不实现真实推送/跨机断电实验；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令集、MIG/QUEUE/NEG/REG 用例矩阵、边界与阻塞 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：动作键精确化、内核幂等分层与写锁顺序、冷启动候选、入队顺序、poll_once 锁协议、重入队幂等、迁移断言 14 行、用例编号对齐 | 待二次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S3-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 S3-02 | — |