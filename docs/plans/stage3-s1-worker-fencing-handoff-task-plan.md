# 阶段 3 S1 任务计划：Worker Fencing Token、并发防超售与断线安全接力

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.4（Grok 第 3 轮放行后 CON-03 补注；已准入开发） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `ebbdb8cb38125013888507f6ad04bb424614d2b3`（PR #10）；分支 `feat/stage3-s1-worker-fencing-handoff` |
| 关联子 PRD | [stage3-s1-worker-fencing-handoff-sub-prd.md](stage3-s1-worker-fencing-handoff-sub-prd.md) |
| 关联 CORE | CORE-005（主）；CORE-003 / 007 / 015（支撑） |
| 当前阶段 | ST3-S1-01 编码前契约（**本批只出两份文档，不写业务代码、迁移或测试**） |
| 治理口径 | 哈基米代理总管为唯一指令口径；Grok 只读独立复核；产品刑部验收与合并前工程代码 PR 不合并 |

## 1. 目标与完成定义

**本阶段（ST3-S1-01）完成定义**：

- 子 PRD 与任务计划落盘，覆盖目标、非目标、继承约束、数据模型、拒绝矩阵、并发语义、回收接力、只读端点、测试矩阵、诚实边界与待裁决项；
- 未修改任何业务代码、SQL 迁移、测试、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`git diff --check`、行尾空白检查通过；
- 由 Grok 做契约准入评审，通过后进入 S1-02。

**整切片完成定义（后续任务合计）**：

- 007 迁移落地且 `001`–`006` 校验和不变；
- Fencing Token 单调、旧凭证全链路被拒、断线回收与接力留痕可复现；
- 并发用例在真实多线程 SQLite WAL 下不超售、单胜者；
- 既有 108 项零退化，`tests/stage3_worker_fencing` 全绿；
- `stage1_checks`、`verify_stage0`、`unittest 25`、`ruff`、`git diff --check` 全绿；
- Grok 独立工程复核通过；未合入 `main`、未产品刑部验收。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST3-S1-01 编码前契约 | 本轮交付 v0.2（待 Grok 二次准入） |
| ST3-S1-02 ~ S1-08 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST3-S1-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/迁移/测试；不改既有文件 |
| ST3-S1-02 | 迁移与断言同步 | `migrations/007_worker_fencing_handoff.sql`；`models.py` 字段与 `LeaseHandoff`；**三处**既有断言同步为 7（数量 + 七份文件名 + `schema_version`）：`tests/stage2_xingbu/test_xingbu_acceptance.py`、`tests/stage2_cabinet/test_git_merge_cabinet.py`、`tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`；全仓检索其他硬编码计数 | 不改 `001`–`006`；不改业务断言；`test_migrations.py`/`test_restart.py`/`test_worker_service.py`/`test_admission_dispatch.py`/`scripts/stage1_checks.py` 已是动态计算，**绝不改回硬编码**；不改 `TaskRevision.content_hash` |
| ST3-S1-03 | 服务层 Fencing 与回收接力 | `acquire_lease` 分配 token + `BEGIN IMMEDIATE`；统一回收处置（**状态保持既有 `revoked`/`expired`，不新造 `reclaimed`**）；**任务回写仅限白名单原因且回收前 `lifecycle_status == "running"`**；**先判定当前 active 租约、后改租约状态**；`lease_handoffs` 写入；`execution-handoff-state` 投影；审计与 task_event | 不新增角色；不改 `TASK_TRANSITIONS`/`ATTEMPT_TRANSITIONS` 既有条目；`task_transition`/`revision_superseded` 只处置 Attempt、不改任务 `lifecycle_status`/`execution_status`/`version`；`blocked`/`cancelled` 绝不回写 `ready`；既有 `lease.revoked`/`lease.expired` 不改名 |
| ST3-S1-04 | 契约字段与只读 API | `schemas.py` 可选 `fencing_token`；`api.py` 三个只读端点；错误码透传 | 单对象跨项目统一 404；任务级 403/404 严格区分 |
| ST3-S1-05 | 受控交付硬阻断 | `cabinet.py` `create_delivery` 的 `attempt_superseded` / `stale_fencing_token` 判定；未传 token 兼容 | 不改 SHA/分支/changed_files 规则；不改既有 108 项断言 |
| ST3-S1-06 | intent 幂等加固 | `intent.py` 精确 `sqlite3.IntegrityError` 与约束名 | 不改对外响应；不改 `task.created` 审计 |
| ST3-S1-07 | 测试包 | `tests/stage3_worker_fencing/`（conftest + 用例矩阵） | 只用 `tempfile` 隔离；不写仓库；仅 `git config --local`（如需 Git） |
| ST3-S1-08 | 全量自测与回执 | 命令、退出码、计数、未验证项 | 不报“应该通过”；失败先读错误 |
| ST3-S1-09 | 独立复核 | Grok 只读评审 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（S1-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/*.py control_plane/worker/*.py
python -B -m ruff check --no-cache control_plane tests
python -B -m pytest -p no:cacheprovider tests/stage3_worker_fencing -v
python -B -m pytest -p no:cacheprovider tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission -q
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git diff --check
```

契约阶段（本批）仅跑：

```text
python -B scripts/verify_stage0.py
git diff --check
```

说明：若 ASGI/`socketpair` 被执行环境拒绝，必须如实标“HTTP 未实测”，不得以服务层结果冒充；执行环境允许时以 HTTP/ASGI 用例为准。

## 4. 关键验收用例

### 4.1 迁移

| 编号 | 场景 | 断言 |
|---|---|---|
| MIG-01 | 全量迁移 | 动态目录排序恰好 `001`–`007`；`/health.migrations == 7`；`schema_version == "007_worker_fencing_handoff"`；三处既有断言同步为 7 且显式含 `007_worker_fencing_handoff` |
| MIG-02 | 旧迁移不变 | `001`–`006` 文件 SHA-256 与 `schema_migrations.checksum` 均未变；`TaskRevision.content_hash` 用例仍过 |

### 4.2 Fencing

| 编号 | 场景 | 断言 |
|---|---|---|
| FEN-01 | 连续 3 次 acquire（依次 release/完成后） | token 依次 1,2,3；响应同时含 `epoch` 与 `fencing_token` 且相等 |
| FEN-02 | DB 唯一约束 | 手工插入重复 `(task_id, fencing_token)` → `IntegrityError` |
| FEN-03 | 单调触发器 | `UPDATE ... SET fencing_token = 更小值` → `IntegrityError` |
| FEN-04 | 旧 token 续约 | 409 `stale_epoch` |
| FEN-05 | 已撤销/已过期租约续约或释放，且 `epoch` 正确 | 409 `lease_revoked` / `lease_expired`（判定顺序 `epoch` 先于状态，但 `epoch` 正确时不得被 `stale_epoch` 抢先） |
| FEN-06a | 租约已撤/已过期且 `epoch` 正确，调 `transition_attempt` | 409 `lease_revoked` / `lease_expired` |
| FEN-06b | 租约仍 `active`、attempt 已 `failed`，调 `transition_attempt` | 409 `invalid_attempt_transition` |
| FEN-06c | 携带旧 `lease_epoch` 调 `transition_attempt` | 409 `stale_epoch` |
| FEN-07 | 交付携带错误 token（未被接管） | 409 `stale_fencing_token` |
| FEN-08 | 交付未传 token 且 attempt 已 `failed` | 409 `attempt_not_ready`（先于 superseded/token 判断） |

### 4.3 并发

| 编号 | 场景 | 断言 |
|---|---|---|
| CON-01 | 8 线程同任务抢租约（`threading.Barrier`，每线程独立 Session） | 恰 1 个 200，其余 409 `lease_conflict`；DB `COUNT(active)=1`；`fencing_token` 无重复 |
| CON-02 | 8 线程不同任务抢同一实例 | 恰 1 个 200，其余 409 `lease_conflict`；DB 该实例 active=1 |
| CON-03 | Worker `slots=2`，同 Worker 新 boot 接管旧实例 | 旧实例 `offline`、旧租约 `revoked(new_boot)`；新实例租约后该 Worker `active == 1 <= slots`。**补注**：单在线实例不变量下 `slots>1` 触顶无法以“同 Worker 多同时在线实例”复现；`acquire_lease` 内 `resource_slot_exceeded` 判断保留、不删除 |
| CON-04 | 并发下 token 序列 | 胜者 token 严格递增；无跳号以外异常（允许因回滚跳号，不允许重复/回退） |

### 4.4 回收与接力

| 编号 | 场景 | 断言 |
|---|---|---|
| HOF-01 | 心跳超时 `_sweep`（白名单原因，回收前 `lifecycle_status == "running"`） | 实例 `offline`；lease **`revoked`**（`revoked_reason=worker_offline`，不得为 `reclaimed`）；attempt `failed` + `evidence.interrupted=true`；task `ready`/`execution_status=pending`；`lease.handoff_reclaimed` task_event 与 system 审计各 1；既有 `lease.revoked` 仍在 |
| HOF-02 | 实例暂停（白名单） | 同上，lease `revoked`，`handoff_reason=worker_paused` |
| HOF-03 | 资源超限心跳（白名单） | 同上，lease `revoked`，`handoff_reason=resource_exceeded` |
| HOF-04 | 租约 TTL 到期（白名单） | lease **`expired`**（`lease_expired`）；attempt `failed`；task 回 `ready`（仅 running） |
| HOF-05 | 新 Worker 接力 | 新 token > 旧 token；新 Attempt；`lease_handoffs` 字段齐全；`from_*` 指向被回收记录；`handoff_reason` 命中闭集 |
| HOF-06 | 旧 Worker 复活（**已被新 Worker 接管**，即 `lease_handoffs.from_attempt_id` 已写出） | `renew`→`lease_revoked`；`transition`→`lease_revoked`；`deliver`→`attempt_superseded`；无新交付、无新租约、handoff 计数不变。本用例**不**覆盖 handoff 写出前的交付，该边界只在 HOF-12 |
| HOF-07 | 不可变 | `UPDATE`/`DELETE lease_handoffs` → `IntegrityError` |
| HOF-08 | 查询与隔离 | 列表/单查/状态投影结构正确；任务不存在 404；跨项目 403；单对象跨项目 404；`lease.handoff.read` 五角色集合 |
| HOF-09 | 新 boot 接管旧实例（白名单） | 旧实例 `offline`；lease `revoked`（`new_boot`）；attempt 处置；任务回 `ready`（仅 running） |
| HOF-10 | `block` / `cancel` 过渡（非白名单） | lease `revoked`（`task_transition`）；attempt 处置；task 保持 `blocked`/`cancelled`；**`lifecycle_status`/`execution_status`/`version` 均不变**，原过渡无 `version_conflict` |
| HOF-11 | 人工 `revoke_lease`（白名单） | lease `revoked`；任务回 `ready`（仅 running）；接力记录 `handoff_reason=manual_revoke` 且 `handoff_reason_detail` 保留原文 |
| HOF-12 | 回收后、handoff 写出前的交付边界 | 已 `succeeded` 旧 attempt 仍可交付 200（此时无 `lease_handoffs.from_attempt_id`）；写出 handoff 后同一 attempt → `attempt_superseded`。该边界**仅**由本用例承载 |
| HOF-13 | 新 Revision 取代（非白名单） | lease `revoked`（`revision_superseded`）；attempt 处置；任务 `lifecycle_status`/`execution_status`/`version` 均不变；既有 `_new_revision` 流程不出现 `version_conflict` |

### 4.5 兼容与回归

| 编号 | 场景 | 断言 |
|---|---|---|
| REG-01 | 既有 108 项 | 全部通过；仅三处迁移断言（数量、七份文件名、`schema_version`）由 6 改 7 |
| REG-02 | 正常交付不传 token | 200，与既有行为一致 |
| REG-03 | 既有租约不变量 | `test_instance_slots_are_clamped_to_worker_limit`、`test_new_boot_offlines_old_instance_and_revokes_lease`、`test_hard_limit_revokes_lease_and_requires_resume`、`test_concurrent_lease_acquire_has_single_winner`、`test_sweep_persists_offline_and_renew_rejects_after_reopen` 全过 |
| REG-04 | 撤租后续约语义 | 撤租后以**正确** `epoch` 续约仍返回 409 `lease_revoked`；`new_boot` 场景原因仍为 `new_boot` |
| REG-05 | 动态迁移计算不被改回硬编码 | `test_migrations.py`、`test_restart.py`、`test_worker_service.py`、`test_admission_dispatch.py`、`scripts/stage1_checks.py` 仍按目录动态计算 |
| REG-06 | 既有过渡乐观锁不回归 | 既有 `block`/`cancel` 与 `_new_revision` 相关用例全过；回收流程不引起 `version_conflict`，`tasks.version` 与非白名单原因下保持不变 |

## 5. 依赖与阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| SQLite `BEGIN IMMEDIATE` 在 SQLAlchemy 可行的落地方式 | `[待验证]` | 并发正确性只能靠唯一索引兜底 | S1-02 实测两种方案取其一 |
| 三处迁移断言 + 可能的其他硬编码 | `[实测]` 三处已定位；其他待全仓检索 | 108 项会挂 | S1-02 全仓检索并统一 |
| Grok ST3-S1-01 准入 | 待评审 | 不得动工 | Grok 出具通过结论 |
| 实例级 N>1 槽位 | `[待裁决]` | 若所有者要求，需 M2 迁移删 003 唯一索引 | 所有者裁决 |

### 5.1 合并前门禁

- 本切片工程代码 PR 在产品刑部独立验收通过前不合并；
- Grok 复核与绿色 CI 均不替代刑部；
- 不推送、不开 PR，除非收到明确指令。

## 6. 证据与归档

- 契约阶段证据：两份文档 SHA-256、`verify_stage0` 结果、`git diff --check`、行尾空白扫描、`git status --short`；
- 编码阶段证据：命令全量输出、退出码、测试计数、DB 断言（脱敏）、`/health` 输出；
- 不写入用户名、主机名、绝对机器路径、令牌；临时目录一律 `tempfile`。

## 7. 明确不做

- 不写任何业务代码、迁移、测试（本批）；
- 不新增租约状态：继续使用既有 `active`/`revoked`/`expired`/`released`，不新造 `reclaimed`；
- 不新增角色枚举、不改五角色 RBAC 与 `PROJECT_ROLE_CAP`；
- 不改 `migrations/001`–`006`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不改 `TaskRevision.content_hash`；
- 不实现实例级 N>1 槽位；
- 不做跨物理机断电、真实远端 Git/GitHub、真实群聊、付费模型调用；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令集、FEN/CON/HOF/MIG/REG 用例矩阵、边界与阻塞 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：保留 `revoked`/`expired`；FEN-05/06a/b/c/08 拆分；HOF-01~04 状态修正并新增 HOF-09~12；MIG-01 与 REG-01/04/05 固化三处断言与动态计算；明确不新造 `reclaimed` | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：HOF-01~04/09/11 标明白名单与 running 前提；HOF-10 增任务三字段不变；HOF-06 仅覆盖已接管、HOF-12 独占 handoff 前边界；新增 HOF-13 与 REG-06；ST3-S1-03 固化判定顺序 | 待三次准入；不改变现有实现 |
| v0.4 | 2026-11-24 | 哦鲸鲸 | Grok 第 3 轮放行后补注 `CON-03`：单在线实例不变量下 `slots>1` 触顶不可复现，实证 `new_boot` 接管后 `active==1<=slots`，`resource_slot_exceeded` 保留 | 已准入开发；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST3-S1-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 S1-02 | — |