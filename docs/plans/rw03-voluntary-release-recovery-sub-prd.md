# RW-03 主动释放租约自动恢复契约 · 子 PRD

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v1.0 |
| 状态 | 已通过独立复审并随 [PR #28](https://github.com/hayden726020/Imperial-loop/pull/28) 合入 `main`，状态 `review_passed / merged / verified`；见 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md) |
| Master PRD 版本 | V1.0（2026-11-20 批准，本任务不修改） |
| CORE ID | CORE-014（主，Worker 池队列）；CORE-006（支撑，准入派发） |
| 项目 ID | Imperial-loop |
| Task ID / TaskRevision | 复审阻断项 RW-03（无独立 TaskRevision，按复审指令执行） |
| 当前人类主责 | 仓库所有者 |
| 执行 Agent 身份 | 开发 Agent（千巡） |
| 创建时间 / 更新时间 | 2026-11-25 / 2026-11-25 |

## 1. 目标与真实问题

- 用户问题：Worker 对非终态任务主动 `abandon`（调用 `release_lease`）后，租约仅置为 `released`；执行尝试保持 `pending/running`，运行中的任务停留在 `running`，已认领的队列条目停留在 `claimed`，任务从此无法被重新认领（队列漏单）。
- 期望结果：主动释放视为一次可审计的“执行中断”，与掉线回收共享同一恢复规则：尝试失败并留证、任务回到 `ready`、被认领条目重新入队且不重复。
- 为什么现在做：集中独立复审确认队列漏单为阻断项（RW-03）。
- 不做的后果：Worker 正常退出/放弃任务会永久丢失队列条目，池调度不可用。

## 2. 范围与非目标

### 2.1 本次范围

- `LedgerService.release_lease` 复用 `_reclaim_lease` 的恢复路径（`status="released"`、原因 `voluntary_release`）。
- 执行尝试 `pending/running → failed`，`evidence` 记录 `interrupted/reclaim_reason=voluntary_release/reclaimed_at/fencing_token`。
- 运行中的任务 `running → ready`、`execution_status → pending`，发任务事件与审计。
- 已被认领的 `claimed` 队列条目重新入队一次（保留 `enqueued_at`、`requeue_count + 1`、原因 `voluntary_release`），已有 `queued` 条目时不再重复入队。
- 幂等（同一 Idempotency-Key 重放返回缓存结果，不产生第二次恢复）、fencing token/epoch 校验。
- 新增 RW-03 回归与负向测试。

### 2.2 明确非目标

- 不修改 Master PRD、不新增 CORE、不改 `worker_pool_queue` 表结构或迁移。
- 不改变掉线清扫（`worker_offline` 等）与吊销（`revoke_lease`）语义。
- 不为“直接 acquire、未经队列”的租约伪造队列条目。
- 不替代产品刑部独立验收。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/service.py`：`release_lease`、`_reclaim_lease`、`RECLAIM_TASK_RESET_REASONS`。
- `tests/stage3_worker_pool_queue/`：新增释放恢复测试。
- 无数据库迁移变更；API 路径与响应结构不变（仍返回 `{"lease": ...}`，`status` 为 `released`）。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | Worker 仅能操作自己的实例 | 保留 `_authorize` + `_check_worker_owner` |
| 账本与状态语义 | 状态只经合法转换、事件与审计一致 | 复用回收状态转换与 `_task_event`/`_audit` |
| 幂等 | Idempotency-Key 必填、重放一致 | 保留 `lease.release:{lease_id}` 作用域 |
| fencing | epoch/fencing token 防旧凭据 | 保留 `stale_epoch`/`validation_error` 校验 |
| 资源硬限 | 不突破资源上限 | 无资源行为变化 |
| 独立验收 | 开发自测不等于复审 | 交付复现测试与命令证据 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `_reclaim_lease` + `_requeue_after_reclaim` 已覆盖掉线回收 | `[实测]` `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 复用前先补回归 |
| 队列条目记录 `claimed_lease_id`，可定位原条目 | `[实测]` `claim_next` 写入逻辑 | 若缺失则不重排并记录拒绝原因 |
| Worker `abandon` 以 lease epoch/fencing 调用 | `[实测]` `control_plane/worker/daemon.py` | 保持旧参数兼容 |

## 5. 功能与流程

### 5.1 正常路径（运行中主动释放）

1. 队列任务被认领 → 租约 `active`、条目 `claimed`、任务 `running`。
2. Worker 调用 `release`（epoch/fencing 合法、幂等键必填）。
3. 租约 `released`（`released_at`）；尝试 `failed` 并记录中断证据。
4. 任务 `ready`/`pending`；任务事件 `lease.handoff_reclaimed`。
5. 原条目保持历史，新建 `queued` 条目（`requeue_count+1`、原因 `voluntary_release`），事件 `worker.pool.requeued` 与审计。

### 5.2 失败与返工路径

- 旧 epoch：`409 stale_epoch`，零变更。
- fencing 与 epoch 不一致：`422 validation_error`，零变更。
- 租约非 `active`（已释放/过期）：`409 lease_expired`；同幂等键重放则返回首次结果。
- 已有 `queued` 条目：不再新建，避免重复入队。

### 5.3 异常恢复路径

- 释放后由下一个 Worker `claim-next` 认领新条目，fencing token 递增。
- 直接 acquire（未经队列）的租约释放后不伪造队列条目，任务仍可被再次 acquire。

## 6. 验收条件

- [ ] 运行中释放：尝试 failed、任务 ready、条目重排一次、事件与审计可查。
- [ ] `ready` 状态已认领条目释放后同样重排，任务保持 ready。
- [ ] 幂等重放不产生第二次重排；不同幂等键重复释放返回 `lease_expired`。
- [ ] `stale_epoch` / fencing 不一致被拒绝且零变更。
- [ ] 释放后新 Worker 以 fencing+1 认领；`queued` 条目不重复。
- [ ] 非队列直连租约释放不产生队列条目。
- [ ] `python scripts/stage1_checks.py`、`python scripts/verify_stage0.py`、`python -m unittest discover -s tests`、阶段 1–7 pytest 回归通过。

## 7. 验证回执（2026-11-25）

| 命令 | 结果 |
|---|---|
| `python -m pytest tests/stage3_worker_pool_queue/test_release_recovery.py` | 6 passed |
| `python scripts/stage1_checks.py` | PASS TEST-01…TEST-09 |
| `python scripts/verify_stage0.py` | 结果: PASS |
| `python -m unittest discover -s tests` | 25 tests OK |
| `python -m pytest tests/stage1 tests/stage2 tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_admission tests/stage2_xingbu tests/stage3_worker_pool_queue tests/stage3_worker_fencing tests/stage3_worker_daemon` | 138 passed |
| `python -m pytest tests/stage4_* tests/stage5_* tests/stage6_* tests/stage7_*` | 139 passed |

说明：`tests/stage1_worker` 的 httpx `[::1]` 环境错误与 `tests/stage1_gui_v02` 的 Playwright 缺失为基线已存在的问题，本次未纳入执行（与 RW-01 回执一致）。
