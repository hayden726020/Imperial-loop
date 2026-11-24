# 阶段 3 S1–S2 Worker Fencing 与守护进程检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST3-S1/ST3-S2 工程复核检查点；纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `799703b1a1497b328f8ec2ac58fc4e691669fec9`（PR #11，同步 PR #10 `ebbdb8c` 方案 A 合并事实）；远端未复核 |
| 范围 | 阶段 3 第一切片 ST3-S1（控制面 Fencing Token、并发单胜者、白名单撤租回写、不可变接力台账）与第二切片 ST3-S2（Worker 客户端/守护进程 Fencing 自停、不可重入锁协议、资源硬限停领、双 Daemon 安全接力）的本地分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **ST3-S1（`a6782b5`）与 ST3-S2（`3fd48ed`）均已通过 Grok 工程复核并在本地隔离分支提交；均未合入 `main`；ST3-S3 处于 `[待准入]`；阶段 2 未关闭、阶段 3 未关闭** |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[S1–S4 检查点台账](stage2-s1-s4-control-plane-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与待裁决项：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 2/阶段 3 完成。两份阶段 3 契约与其迁移位于对应工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 两切片检查点

| 切片 | 分支 | 精确 Commit | 关联 CORE | 工程复核结论 | 当前状态 |
|---|---|---|---|---|---|
| ST3-S1 | `feat/stage3-s1-worker-fencing-handoff`（基线 `ebbdb8c`） | `a6782b5ad640a7e1cb8012091b6a84584c71f46d` | CORE-005（主）；CORE-003 / 007 / 015（支撑） | Grok ST3-S1-08 第 2 轮通过 | 本地隔离分支提交；未推送、未开工程 PR、未合入 `main` |
| ST3-S2 | `feat/stage3-s2-worker-daemon-fencing`（基线 `a6782b5`） | `3fd48ed458a66aa1180cece0973216ef7ab765df` | CORE-005（主）；CORE-003 / 007 / 015（支撑） | Grok ST3-S2-07 首轮通过 | 本地隔离分支提交；未推送、未开工程 PR、未合入 `main` |

- ST3-S1：18 files changed，+1906/−53；含 `migrations/007_worker_fencing_handoff.sql`、不可变 `lease_handoffs` 接力台账与双查询接口、`tests/stage3_worker_fencing/` 20 条用例；`001`–`006` 零改动。
- ST3-S2：10 files changed，+1652/−25；改动 `control_plane/worker/client.py`、`daemon.py`、`resources.py`，新增 `tests/stage3_worker_daemon/` 5 文件 20 条用例与两份冻结 v0.3 契约；**零新增迁移**，`001`–`007` 与非 `worker/` 控制面零改动。

## 2. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 切片 | Grok 复跑回执 | 哈基米复跑回执 |
|---|---|---|
| ST3-S1 | `tests/stage3_worker_fencing`：20/20 passed，6.68s，EXIT=0 | 全量 128/128 passed（47 项 22.27s + 81 项 18.37s）；`ruff`、`stage1_checks`、`verify_stage0`（105 份文本）、`unittest` 25/25 均 EXIT=0 |
| ST3-S2 | `tests/stage3_worker_daemon` + `test_worker_daemon_unit.py` + `tests/stage3_worker_fencing`：46/46 passed，14.01s，EXIT=0 | 全量 154/154 passed（46 项 13.16s + 108 项 36.18s）；定向 `ruff`、`stage1_checks`、`verify_stage0`（112 份文本）、`unittest` 25/25（5.648s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白检查；见 §6。
- 上述数字仅用于记录两切片的工程复核范围；S1–S5 原始回执与 PR #10 合后回执保持原样，不因本台账合并或重写。

## 3. 口径备注（实现事实）

- **ST3-S1**：`new_boot` 单在线实例不变量下，`CON-03` 实证同 Worker 接管后 `active == 1 <= slots`；`acquire_lease` 内的 `resource_slot_exceeded` 校验保留，不以多实例并发复现触顶。`fencing_token` 与 `epoch` 同值；回收保持既有 `revoked`/`expired`，仅白名单原因对 `running` 任务回写 `ready`；`task_transition`/`revision_superseded` 只处置 Attempt。
- **ST3-S2**：既有 `tests/stage1_worker/test_worker_daemon_unit.py` 实际 **6 条**（契约原写 5 条），6/6 全过且零改动。`finish_success` 不调用 `submit_git_delivery`、也不调用 `release_lease`（终态后服务端已自动 `released`）；受控交付由 `developer`/`agent_service` 客户端提交，收到 409 `attempt_superseded`/`stale_fencing_token` 后经 `notify_loss` 回传 Daemon 自停。`_claim_lock` 为不可重入锁，仅入口取锁，`_abort_locked` 假定已持锁且不重取。

## 4. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`；不得用服务层或阶段 1 W12 历史结果替代。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：本轮未复跑（Playwright 缺失），`[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：ST3-S1/S2 只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实远端 Git/GitHub 交付与受控合并、真实外部群聊/通知发送、真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3 S1/S2 未合入 `main`、未产品验收，阶段 3 未关闭；下一步 `ST3-S3`（多 Worker 池离线排队、安全等待与恢复排程）保持 `[待准入]`。

## 5. 结论

- ST3-S1 与 ST3-S2 均已通过 Grok 独立工程复核，并在各自隔离分支完成本地提交；`main` 尚未包含这两个工程提交。
- 覆盖矩阵中 CORE-005 仍记 `部分实现`，其余相关 CORE 状态不提前升级。
- 下一可续接步骤是 ST3-S3 的编码前契约评审 `[待准入]`；阶段 2 产品刑部验收与阶段 3 产品级关闭均未完成。

## 6. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 7. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST3-S1/ST3-S2 检查点、回执、口径备注、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |