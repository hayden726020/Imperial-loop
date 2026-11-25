# 阶段 3 S2 任务计划：Worker Daemon Fencing 自停与双 Daemon 安全接力

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage3-s1-worker-fencing-handoff` `a6782b5ad640a7e1cb8012091b6a84584c71f46d`；分支 `feat/stage3-s2-worker-daemon-fencing` |
| 关联子 PRD | [stage3-s2-worker-daemon-fencing-sub-prd.md](stage3-s2-worker-daemon-fencing-sub-prd.md) |
| 关联 CORE | CORE-005（主）；CORE-003 / 007 / 015（支撑） |
| 当前阶段 | ST3-S2-01 编码前契约（**本批只出两份文档，不写业务代码、测试或迁移**） |
| 治理口径 | 哈基米代理总管为唯一指令口径；Grok 只读独立复核；工程代码 PR 在产品刑部验收前不合并 |

## 1. 目标与完成定义

**本阶段（ST3-S2-01）完成定义**：

- 子 PRD 与任务计划落盘，覆盖目标、非目标、传输适配、fencing 透传、Daemon 领单/自停、资源退避、双 Daemon 用例、诚实边界；
- 未修改任何业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`git diff --check`、行尾/CRLF 检查通过；
- 由 Grok 做契约准入评审，通过后进入 S2-02。

**整切片完成定义（后续任务合计）**：

- `WorkerClient` 支持注入传输适配器且默认 urllib 行为不变；
- `acquire` 校验 fencing，`renew/release/transition/delivery` 透传，3 个只读/交付方法可用；
- `WorkerDaemon` 在任一失租码下 set `abort_event`、清句柄、计数、阻止后续提交；
- 资源超限/暂停/离线时停止领单并可恢复；
- `tests/stage3_worker_daemon` 全绿；既有 128 项与 `test_worker_daemon_unit.py` 5 项零退化；
- `001`–`007` 迁移与校验和零改动；
- `ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`git diff --check` 全绿；
- Grok 独立工程复核通过；未合入 `main`、未产品刑部验收。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST3-S2-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST3-S2-02 ~ S2-06 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST3-S2-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/测试/迁移；不改既有文件 |
| ST3-S2-02 | `WorkerClient` 适配与透传 | `transport` 参数（默认 urllib 不变）；`fencing_token` 校验/透传；`submit_git_delivery`（**必带 Idempotency-Key**）/`get_execution_handoff_state`/`list_lease_handoffs`；`LOSS_CODES` 与 `is_lease_loss` | 不改既有方法签名语义与错误码；不改 loopback 校验默认路径；`transition_attempt` body 仅三键、租约只走 header |
| ST3-S2-03 | `WorkerDaemon` 领单与自停 | `abort_event`/`active_lease`/`last_abort`/`abort_count`/`on_abort`/`_claim_lock`；`can_claim/claim/execute/finish_success/abandon/_abort_locked/notify_loss/reset_abort`；`beat()` 200-status 与 409 双向自停 | 不调 `submit_git_delivery`（worker 403）；状态序 `pending→running→succeeded`；终态后不再 `release_lease`；**仅入口取 `_claim_lock`，`_abort_locked` 假定已持锁不重取，回调与长 I/O 锁外**；`start/beat/run/stop` 与退避序列不变；不引入新动作键 |
| ST3-S2-04 | 资源守门与退避 | `resources.host_limits_exceeded`（纯函数）；`metrics_provider`；本地超限停止领单、如实上报、恢复后可领 | `collect_metrics` 输出与既有断言不变 |
| ST3-S2-05 | 双 Daemon 测试套件 | `tests/stage3_worker_daemon/`（conftest/helpers/用例） | 只用 `tempfile`；helper 不以 `test` 开头；不碰真实端口 |
| ST3-S2-06 | 全量自测与回执 | 命令、退出码、计数、未验证项 | 不报“应该通过”；失败先读错误 |
| ST3-S2-07 | 独立复核 | Grok 只读评审 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（S2-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/worker/*.py control_plane/*.py
python -B -m ruff check --no-cache control_plane tests
python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon -v
python -B -m pytest -p no:cacheprovider tests/stage1_worker/test_worker_daemon_unit.py -v
python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage3_worker_fencing -q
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

说明：若 ASGI/`socketpair` 被执行环境拒绝，必须如实标“HTTP 未实测”；本切片测试以 ASGI 进程内传输为主，不依赖真实端口。

## 4. 关键验收用例

### 4.1 客户端与传输

| 编号 | 场景 | 断言 |
|---|---|---|
| CLIENT-01 | `transport` 注入 | 请求经适配器直达 FastAPI；`Authorization` 原样；无 loopback 限制 |
| CLIENT-02 | 默认构造 | 非 loopback URL 仍 `ValueError`；urllib 分支行为不变 |
| CLIENT-03 | acquire fencing | `fencing_token == epoch`、`attempt.fencing_token == lease_epoch`；伪造不等 → `fencing_mismatch` |
| CLIENT-04 | renew/release 透传 | body 含 `fencing_token`；缺省时 body 与旧版一致 |
| CLIENT-05 | transition 契约 | body 仅 `{expected_status,status,evidence}`；Header 仅 `X-Lease-Id`/`X-Lease-Epoch`/`Idempotency-Key`；可选 token 不等 → 本地 `fencing_mismatch`，**不写 body** |
| CLIENT-08 | 交付幂等键 | `submit_git_delivery` 缺 `Idempotency-Key` → 422 `idempotency_key_required`；带键成功；worker 令牌 → 403 |
| CLIENT-06 | 交付与只读 | `submit_git_delivery` 成功；`get_execution_handoff_state`/`list_lease_handoffs` 返回结构正确 |
| CLIENT-07 | 失租码集合 | 7 个码 `is_lease_loss is True`；其它码为 False |

### 4.2 Daemon

| 编号 | 场景 | 断言 |
|---|---|---|
| DAEMON-01 | 正常闭环 | `claim` → 续约（带 token）→ `execute`（`pending→running`）→ `finish_success`（`running→succeeded`；服务端自动 `released`，不再 release）→ developer/agent 客户端交付（带 token）200 |
| DAEMON-02 | 脑裂防覆盖 | A 被回收 → B 接力 token=2、`finish_success` 后由 developer/agent 客户端交付成功；A 续约/上报 409 → `abort_event` set；旧 Attempt 交付 409 `attempt_superseded` + `notify_loss`；worker 交付 403；`lease_handoffs` 恰 1 条零覆写 |
| DAEMON-03 | 资源超限/暂停 | 注入超限 metrics → 首次心跳 200 `status=resource_exceeded` → 撤租/任务 `ready` → A 自停且 `can_claim()` False；恢复后接力完成 |
| DAEMON-04 | 双 Daemon 并发 | A/B 并发 `claim` 同一任务 → 恰 1 个 `ok=True`，另一个 `lease_conflict` 结构化返回；无自停误置；DB active=1 |
| DAEMON-05 | 回归 | `test_worker_daemon_unit.py` 5/5；既有 128 项零退化；`001`–`007` 与 `schema_version` 不变 |

### 4.3 负向

| 编号 | 场景 | 断言 |
|---|---|---|
| NEG-D1 | `lease_expired` | A 续约 409 → 自停 |
| NEG-D2 | `stale_epoch`/`stale_fencing_token` | 旧凭证 → 409 → 自停 |
| NEG-D3 | `attempt_superseded` | 旧 Attempt 由 developer/agent 客户端交付 → 409 → `notify_loss` → 自停 |
| NEG-D6 | worker 交付越权 | worker 令牌 `submit_git_delivery` → 403 `forbidden`（不改 RBAC） |
| LOCK-01 | 不可重入锁协议 | 入口持锁触发 `_abort_locked` 不死锁（同线程不二次取锁）；`execute` 回调与 `on_abort` 在锁外执行；持锁期间不等待用户回调/长 I/O；并发 `beat` 不被 `claim` 的用户回调饿死 |
| NEG-D4 | `resource_slot_exceeded` | `claim` 结构化失败，不置 abort |
| NEG-D5 | `not_ready` | `_paused`/`_offline`/已有活跃租约时拒绝领单 |

## 5. 依赖与阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| `acquire/renew/release` 的 fencing 字段 | `[实测]` ST3-S1 已上线 | 客户端无法校验 | 无（已具备） |
| ASGI 传输适配器 | `[实测]` `SyncASGIClient.request` 可用 | 无法在沙盒跑真控制面 | 用适配器，零端口 |
| 资源注入 | `[待验证]` 需新增 `metrics_provider` | 超限用例不稳 | S2-04 实现后验证 |
| 既有 128 项零退化 | `[文档依据·未实测]` | 全量回执失败 | 每步重跑并修复 |
| Grok ST3-S2-01 准入 | 待评审 | 不得动工 | Grok 通过后 |

### 5.1 合并前门禁

- 本切片工程代码 PR 在产品刑部独立验收通过前不合并；
- Grok 复核与绿色 CI 均不替代刑部；
- 不推送、不开 PR，除非收到明确指令。

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`git diff --check`、行尾/CRLF 扫描、`git status --short`；
- 编码阶段：命令全量输出、退出码、测试计数、DB 断言（脱敏）、`/health` 输出；
- 不写入用户名、主机名、绝对机器路径、令牌；临时目录一律 `tempfile`。

## 7. 明确不做

- 不写任何业务代码、测试或迁移（本批）；
- 不新增 SQL 迁移（`001`–`007` 与校验和零改动）；
- 不新增角色/动作键、不改五角色 RBAC 与 `PROJECT_ROLE_CAP`；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不做真实 OS 子进程杀除、跨物理机断电、真实远端操作；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令集、CLIENT/DAEMON/NEG 用例矩阵、边界与阻塞 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：交付改由 developer/agent 客户端（worker 403）；DAEMON-01/02/03 状态序与终态不 release；NEG-D3 走 notify_loss、新增 NEG-D6；CLIENT-05/08 固化 body/header 与幂等键 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：ST3-S2-03 改为 `_abort_locked` 并固化不可重入锁协议；新增 LOCK-01 用例 | 待三次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S2-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 S2-02 | — |