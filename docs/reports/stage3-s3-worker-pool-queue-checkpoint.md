# 阶段 3 S3 多 Worker 池队列检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST3-S3 工程复核检查点；纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `8b49fb3f5ff993461a58291b8000fd5befb49d65`（PR #12，同步 PR #11 `799703b` 与 PR #10 `ebbdb8c` 方案 A 合并事实）；远端未复核 |
| 范围 | 阶段 3 第三切片 ST3-S3（多 Worker 池容量视图、离线安全排队、恢复自动续排、原子 `claim-next`、断线自动重入队、Worker 客户端/守护进程协同）的本地分支、Commit、CORE、工程复核与验证边界；并汇总阶段 3 S1→S2→S3 完整隔离分支链 |
| 状态 | **ST3-S1（`a6782b5`）、ST3-S2（`3fd48ed`）、ST3-S3（`1560f2a`）均已通过 Grok 工程复核并在本地隔离分支提交；均未合入 `main`；阶段 4 第一切片 ST4-S1 处于 `[待准入]`；阶段 2 未关闭、阶段 3 未关闭** |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 3 S1–S2 检查点台账](stage3-s1-s2-worker-checkpoint.md)、[S1–S4 检查点台账](stage2-s1-s4-control-plane-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 2/阶段 3 完成。阶段 3 三份契约与其迁移（`007`/`008`）位于对应工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 阶段 3 完整隔离分支链

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 |
|---|---|---|---|---|---|
| ST3-S1 | `feat/stage3-s1-worker-fencing-handoff` | `ebbdb8c` | `a6782b5ad640a7e1cb8012091b6a84584c71f46d` | CORE-005（主）；003/007/015（支撑） | Grok ST3-S1-08 第 2 轮通过 |
| ST3-S2 | `feat/stage3-s2-worker-daemon-fencing` | `a6782b5` | `3fd48ed458a66aa1180cece0973216ef7ab765df` | CORE-005（主）；003/007/015（支撑） | Grok ST3-S2-07 首轮通过 |
| ST3-S3 | `feat/stage3-s3-worker-pool-queue` | `3fd48ed` | `1560f2aef88af019e2fd3a4a93565270d7561374` | CORE-005（主）；003/007/015（支撑） | Grok ST3-S3-08 首轮通过 |

三切片均为本地隔离分支提交：未推送、未开工程 PR、未合入 `main`；工程复核不等于产品刑部验收。

## 2. ST3-S3 详情

- 范围：18 files changed，+1945/−118。
- 改动：6 个 `control_plane/` 模块（`service.py`、`models.py`、`schemas.py`、`api.py`、`worker/client.py`、`worker/daemon.py`）。
- 迁移：新增 `migrations/008_worker_pool_queue.sql`（`worker_pool_queue` 表、`queued/claimed/cancelled`、`P0–P3`、部分唯一索引“同任务至多一条 queued”、排序索引）；`migrations/001`–`007` 零改动。
- 断言同步：5 个既有测试文件共 14 行迁移断言 7→8（`test_xingbu_acceptance.py`、`test_git_merge_cabinet.py`、`test_stage2_mvp_abc.py`、`test_daemon_fencing.py`、`test_fencing_concurrency.py`）；动态计算文件未改。
- 测试：新增 `tests/stage3_worker_pool_queue/` 4 文件 15 条用例（MIG-01、QUEUE-01~07、NEG-Q1/2/3/5/6、DAEMON poll_once、REG）。
- 契约：两份冻结契约随分支提交（ST3-S3-01 v0.3 / 任务计划 v0.2），`main` 尚无该文件。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok（ST3-S3-08） | `tests/stage3_worker_pool_queue` + `tests/stage3_worker_daemon` + `test_worker_daemon_unit.py` + `tests/stage3_worker_fencing`：**61/61 passed**，33.08s，EXIT=0 |
| 哈基米（全量） | **169/169 passed**：15 项 8.38s + 26 项 15.38s + 20 项 20.09s + 45 项 18.36s + 36 项 17.26s + 27 项 29.61s；定向 `ruff`、`stage1_checks`、`verify_stage0`（118 份文本）、`unittest` 25/25（9.823s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白检查；见 §7。
- 上述数字仅用于记录 ST3-S3 的工程复核范围；S1–S5 原始回执与 PR #10 合后回执保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **容量视图**：`GET /projects/{id}/worker-pool` 走 `worker.discover`，沿用 `_worker_project_ids`（无租约历史的 Worker 不出现）；返回在线/暂停/超限/槽位/`eligible`/`unavailable_reason`，只读。
- **候选资格**：`claim-next` 走 `worker.pool.claim`，候选基于请求 `project_id` + actor 有效 `worker_service` 成员，**不复用租约历史**，保证冷启动 Worker 可领首单。
- **写锁顺序**：先完成 404/403 与归属校验，再以事务首条写语句抢写锁；持锁后不调用 `_deny`/`_record_rejection`，锁内只抛 `DomainError`。
- **幂等分层**：`_acquire_lease_locked` 不做二次 `_idempotent`；外层 `claim-next` 单独幂等；冲突跳过集含 `invalid_lease`/`lease_conflict`/`stale_*`；队列路径额外跳过非 `ready`，不改 `acquire_lease` 允许 `running` 的既有语义；`worker_paused`/`worker_resource_limit_exceeded` 仅作领取前置 409。
- **入队顺序**：404 → 403 → 幂等回放 → 缺键 422 → stale/queueable/lease/gate/priority → `duplicate_queue_entry`。
- **状态联动**：任务流转后 `lifecycle_status != "ready"` 即自动取消活跃 `queued`（`task_transition:<transition>`）。
- **自动重入队**：`_reclaim_lease` 白名单回写 `ready` 后自动重入队（继承原 `priority` 与 `enqueued_at`、`requeue_count+1`、`last_requeue_reason`，审计与 task_event）；已有活跃 `queued` 则跳过插入，绝不回滚回收事务；非白名单路径不动。
- **Worker 侧**：`WorkerClient.claim_next_queued_task` 适配器只传相对 `path`；`WorkerDaemon.poll_once` 持 `_claim_lock` 仅调 `_can_claim_locked()`，失租锁内 `_abort_locked`、锁外 `on_abort`；`start/beat/run/stop` 不调 `poll_once`，`FakeClient` 6 条单测零退化。

## 5. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`；不得用服务层或阶段 1 W12 历史结果替代。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：未复跑（Playwright 缺失），`[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：ST3-S3 只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实远端 Git/GitHub 交付与受控合并、真实外部群聊/通知发送、真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3 S1/S2/S3 均未合入 `main`、未产品验收，阶段 3 未关闭；下一阶段第一切片 `ST4-S1`（多模块 Git/PR/CI、刑部多层审查与合并分级）处于 `[待准入]`。

## 6. 结论

- 阶段 3 三切片（`a6782b5` / `3fd48ed` / `1560f2a`）均已通过 Grok 独立工程复核并在各自隔离分支完成本地提交；`main` 尚未包含这些工程提交。
- 覆盖矩阵中 CORE-005 仍记 `部分实现`，其余相关 CORE 状态不提前升级。
- 下一可续接步骤是 ST4-S1 的编码前契约评审 `[待准入]`；阶段 2 产品刑部验收与阶段 3 产品级关闭均未完成。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST3-S3 检查点、阶段 3 S1→S2→S3 完整链、回执、口径备注、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |