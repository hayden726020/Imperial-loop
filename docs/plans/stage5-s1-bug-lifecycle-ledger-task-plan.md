# 阶段 5 S1 任务计划：Bug 自动闭环台账与服务契约

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage4-s2-multimodule-e2e-regression` `013dc60d7d1875814633405d2eacaf1e50ffe38f`（ST4-S2 本地提交，未合入 `main`）；分支 `feat/stage5-s1-bug-lifecycle-ledger` |
| 关联子 PRD | [stage5-s1-bug-lifecycle-ledger-sub-prd.md](stage5-s1-bug-lifecycle-ledger-sub-prd.md) |
| 关联 CORE | CORE-009（主）；CORE-001 / CORE-003 / CORE-008 / CORE-015（支撑） |
| 当前阶段 | ST5-S1-01 编码前契约（**本批只出两份文档**） |
| 治理口径 | 哈基米代理总管唯一指令口径；Grok 只读复核；工程 PR 在产品刑部验收前不合并 |

> **v0.2 返工说明**：① 迁移列表断言保留 `009_multimodule_ci_merge_tier` 并追加 `010_bug_lifecycle_ledger`；`test_multimodule_ci.py:51` 保留 009 检查、`:52` 改 `==10`；② FixTask 只走内部同事务 helper（同一锁/事务；只鉴权 `bug.fix.dispatch`；不调公开 `create_task`/`task.create`）；③ 统一 `retest_round == fix_round`、`bug_cases` 只留 `retest_fail_count`；`duplicate_fix_task` 仅 `fixing/retesting`，`reopened` 可派下一轮；reopen 活跃指纹 409 `active_fingerprint_exists`；④ `merged` 必须 `create_merge` 后经 `begin_merge`→`merge`；仅 `create_merge` 命中 `fix_task_not_merged`。

> **v0.3 返工说明**：daemon 第 429 行改 `==10`、430 改 010 schema，并**新增 431 行**显式断言迁移列表含 `009_multimodule_ci_merge_tier`；`test_multimodule_ci.py:51` 保留 009 检查、仅 `:52` 改 `==10`；同步行数 24（23 改 + 1 新增）。

## 1. 目标与完成定义

**本阶段（ST5-S1-01）完成定义**：

- 两份文档落盘，覆盖 Master 原文要点、四表迁移、确定性指纹/归并、状态机、FixTask 复用、8 身份复测、关闭硬门禁、11 端点、权限/幂等/锁序、错误码与迁移断言精确行号；
- 未修改业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`diff --check`、行尾/CRLF 通过；
- Grok 契约准入通过后进入 ST5-S1-02。

**整切片完成定义（后续任务合计）**：

- `migrations/010_bug_lifecycle_ledger.sql` 四表 + 索引 + append-only 触发器；`001`–`009` 零改动；
- 指纹/去重、FixTask 派单、复测、关闭/重开门禁可执行；11 端点接线且不破坏既有路由；
- 8 身份隔离与 `403` 整笔回滚；关闭硬门禁严格绑定 `merged` + `merge_sha` + 有效 passed 且无 failed；
- `tests/stage5_bug_lifecycle/` 覆盖 BUG/NEG/MIG；24 行断言（23 改 + 1 新增）按「保留 009 追加 010、daemon 431 显式断言 009、`:52` 改 `==10`」同步；既有 206 项零退化；
- 复测/关闭严格依赖 `create_merge` + `begin_merge` + `merge` 后的 `merged` 与 `merge_sha`；仅 `create_merge` 稳定命中 `fix_task_not_merged`；
- `ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`diff --check` 全绿；Grok 复核通过。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST5-S1-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST5-S1-02 ~ S1-08 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST5-S1-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/迁移/测试 |
| ST5-S1-02 | 010 迁移与模型 | `migrations/010_bug_lifecycle_ledger.sql`、`models.py` 四模型 | 001–009 零改动；append-only 触发器；不得 ALTER 旧表 |
| ST5-S1-03 | 指纹与去重内核 | 归一化、SHA-256、活跃 case 归并、closed 回归新 case | 服务端计算；不接受客户端指纹；CAS 重试一次 |
| ST5-S1-04 | FixTask 派单内核 | 内部同事务 helper 原子写 Task/Revision v1/`task.created` Event/审计/`bug_case_fix_tasks`/`bug_cases` | 只鉴权 `bug.fix.dispatch`（SUPREME/AGENT）；不调公开 `create_task`/`task.create`；同一锁与事务；唯一约束防重放；duplicate 仅 fixing/retesting |
| ST5-S1-05 | 复测与关闭/重开门禁 | `bug_retest_records`（`retest_round==fix_round`）、8 身份隔离、`create_merge+begin_merge+merge` 后 merged/merge_sha、当前轮 passed 且无 failed、closed/reopened | 403 整笔不落库；failed 仅 `retest_fail_count+1`；reopen 活跃指纹 409；不修改旧 retest/closed 历史 |
| ST5-S1-06 | Schema/API/角色 | 11 端点、请求模型、6 动作键、错误码、锁序 | 不新增角色枚举；写锁在鉴权后；持锁后禁 `_deny` |
| ST5-S1-07 | 测试与断言同步 | `tests/stage5_bug_lifecycle/`（BUG/NEG/MIG/REG）+ §5.1 的 24 行断言（23 改 + 1 新增） | `tempfile`；helper 不以 `test` 开头；不写仓库/内网 IP |
| ST5-S1-08 | 独立复核 | Grok 只读评审与复跑回执 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（ST5-S1-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/bugs.py control_plane/models.py control_plane/schemas.py control_plane/service.py control_plane/api.py tests/stage5_bug_lifecycle/*.py
python -B -m ruff check --no-cache control_plane tests/stage5_bug_lifecycle
python -B -m pytest -p no:cacheprovider tests/stage5_bug_lifecycle -v
python -B -m pytest -p no:cacheprovider tests/stage4_multimodule_ci tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon tests/stage3_worker_fencing tests/stage3_worker_pool_queue -q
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

说明：ASGI/真实多模块仓被执行环境拒绝时如实标“未实测”；本批未跑 pytest。

## 4. 关键验收用例

### 4.1 正常链路

| 编号 | 场景 | 断言 |
|---|---|---|
| BUG-01 | 上报与指纹 | `bug_reports` + `bug_cases(open)`；同文本空白/大小写归一化后同指纹；指纹 64 位 |
| BUG-02 | 活跃归并 | 同指纹二次上报 → 同 case，`report_count=2`，两条独立 append-only 上报 |
| BUG-03 | 结案回归 | 已关闭 case 同指纹再现 → 新 case + `reopened_from_case_id`；旧 case/retest 不变 |
| BUG-04 | 派单内核 | 内部同事务 helper 原子写正式 Task + Revision v1 + `task.created` Event + audit + link + case；只鉴权 `bug.fix.dispatch`，不触发 `task.create`；case → fixing，fix_round+1 |
| BUG-05 | 派单幂等 | 同键同体回放不重复 Task；`fixing/retesting` 重复 → `duplicate_fix_task`；`reopened` 下派下一轮不被误拦；并发唯一约束生效 |
| BUG-06 | 独立复测 | 非修复侧 tester 对经 `begin_merge → merge` 达到 `merged` 的 FixTask 的 `merge_sha` 提交 passed → retesting |
| BUG-07 | 关闭门禁 | `create_merge` + `begin_merge` + `merge` 后 merged + merge_sha；当前轮（`retest_round==fix_round`）passed 且无 failed + 环境匹配 → closed |
| BUG-08 | 失败返工 | failed → reopened、`retest_fail_count+1`；`reopened` 下允许派 `fix_round+1` 新 FixTask，下一轮复测闭环 |
| BUG-09 | 显式重开 | closed + reason → reopened；同指纹已有活跃 case → 409 `active_fingerprint_exists`；旧 retest/FixTask 不变 |

### 4.2 负向与迁移

| 编号 | 场景 | 断言 |
|---|---|---|
| NEG-BUG-01 | 自复测/自关闭 | 命中 8 身份 → 403 `self_retest_forbidden`/`self_close_forbidden`；retest 零新增 |
| NEG-BUG-02 | 未 merged | 仅 `create_merge` 未 `begin_merge → merge`（仍 `test_passed/merge_pending`）或未落 merge_records → 409 `fix_task_not_merged` |
| NEG-BUG-03 | 关闭缺证据 | 无 passed / 有 failed / 环境或 head 不匹配 → 409 对应码 |
| NEG-BUG-04 | 越权/跨项目 | developer 派单/复测/关闭、worker 写 → 403；跨项目 → 404 |
| NEG-BUG-05 | 并发/重放 | `fixing/retesting` 重复派单 → `duplicate_fix_task`；`reopened` 派下一轮不被误拦；同轮并发/复测唯一约束；`stale_version` |
| NEG-BUG-06 | 幂等 | 同键异体 → 409 `idempotency_conflict`；缺键 → 422 |
| NEG-BUG-07 | reopen 活跃指纹 | closed 显式重开但同指纹已有活跃 case → 409 `active_fingerprint_exists`（非 IntegrityError） |
| MIG-01 | 010 应用 | 临时 SQLite 应用 010；4 表/索引/触发器存在；`schema_version=010` |
| MIG-02 | 旧迁移零变 | `001`–`009` 文件 SHA 与 `schema_migrations.checksum` 零变化 |
| MIG-03 | 断言行同步 | §5.1 的 24 行（23 改 + 1 新增）按「保留 009 追加 010、daemon 431 显式断言 009、`:52` 改 `==10`」同步后全绿；4 个动态文件未改 |
| REG-BUG-01 | 零退化 | 既有 206 项回执保持；不重写历史数字 |

## 5. 迁移断言清单与依赖

### 5.1 既有硬编码断言（基线 `013dc60` 实测）

**同步口径（24 行：23 行修改 + 1 行新增）**：完整迁移列表断言保留 `009_multimodule_ci_merge_tier` 并在其后追加 `010_bug_lifecycle_ledger`；迁移数与 schema 改 10/010；`test_multimodule_ci.py:51` 保留 009 检查、`:52` 改 `==10`。**不得把 009 替换为 010**。

| 文件 | 行号与改法 |
|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | 11（`==10`）、12（010 schema）、14（`stems[-1]` 010）、51（保留 009 检查）、52（`==10`） |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 22（009 后追加 010）、24（`==10`）、25（010 schema）、310（`==10`） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 26（009 后追加 010）、28（`==10`）、29（010 schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 429（`==10`）、430（010 schema）、431（**新增**：已应用迁移列表含 `009_multimodule_ci_merge_tier` 字面量） |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | 131（`==10`）、142（009 后追加 010）、144（010 schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 419（009 后追加 010）、421（`==10`）、422（010 schema） |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 844（009 后追加 010）、846（`==10`）、847（010 schema） |

共 24 行需同步（23 行修改 + 1 行新增；daemon 431 为新增 009 断言）。**daemon 特例**：原 009 字面量只在 430 行，430 改 010 后必须新增 431 行保留 009，否则 `test_multimodule_ci.py:51` 扫描 6 文件含 009 会失败；不得只做替换。`test_multimodule_ci.py:33-37` 的 `[:8]`/checksum 断言在新增 010 后仍成立，无需改。

**动态读取、不得硬编码**：

- `tests/stage1/test_migrations.py:50-51`
- `tests/stage1/test_restart.py:60-62`
- `tests/stage2_admission/test_admission_dispatch.py:495-497`
- `tests/stage1_worker/test_worker_service.py:386-389`

### 5.2 只读核对结论

| 事实 | 证据 |
|---|---|
| 角色仅 5 个真实枚举 | `service.py:61-66`（`supreme_governor/developer/tester/agent_service/worker_service`） |
| `restricted_tester`/`reviewer`/`observer` 不存在 | `ACTOR_TYPES`/`PROJECT_ROLE_VALUES` 实测；不得新增 |
| 公开 `create_task` 不能由 agent 调用 | `service.py:3358-3447` 自带 `session.begin()` 与 `task.create` 鉴权（仅 SUPREME/DEVELOPER） |
| 合并账本字段 | `006`：`merge_records.merge_sha` 40 位、append-only、`M1–M3` |
| 审查隔离 6 身份 | `xingbu.py:828-836`；本切片扩展为 8 身份（加 delivery.submitted_by、merge.merged_by 等） |
| SQLite partial unique index | 以 MIG-01 验证；不支持时触发器兜底 |

### 5.3 安全清单（写死）

- 不新增角色枚举、不改 `ACTOR_TYPES`/`PROJECT_ROLE_VALUES`。
- 写端点顺序 404 → 403 → 幂等回放 → 缺键 422 → 业务 409；锁在鉴权后；持锁后禁 `_deny`/`_record_rejection`。
- 所有 Bug 查询跨项目统一 404；复测/关闭 8 身份隔离，冲突 403 且整笔回滚。
- `bug_reports`/`bug_retest_records`/`bug_case_fix_tasks` append-only；`bug_cases` 仅 `version` CAS。
- 不 ALTER `001`–`009`；不重建 `acceptance_reviews`/`git_deliveries`/`merge_records`。
- FixTask 派单：内部同事务 helper，同一写锁/事务写 Task/Revision/Event/Audit/link/case；只鉴权 `bug.fix.dispatch`，不调公开 `create_task`/`task.create`；任一步失败整笔回滚。
- 轮次：`bug_retest_records.retest_round == case.fix_round`；`bug_cases` 只留 `retest_fail_count`；`duplicate_fix_task` 仅 `fixing/retesting` 触发，`reopened` 可派 `fix_round+1`。
- reopen：先查同项目同指纹活跃 case，存在则 409 `active_fingerprint_exists`，不得抛 IntegrityError。
- merged 链：`create_merge` 仅落 `merge_records`；必须再 `begin_merge`→`merge` 才满足复测/关闭；仅 `create_merge` 命中 `fix_task_not_merged`。
- 测试全程 `tempfile`；无内网 IP、无宿主仓库写入；helper 不以 `test` 开头。

### 5.4 阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| Grok ST5-S1-01 准入 | 待评审 | 不得动工 | Grok 通过后 |
| 010 迁移设计 | 契约待准入 | 无法建表 | 准入后 ST5-S1-02 |
| `restricted_tester`/`observer` 枚举 | 不存在 | 概念角色不能独立授权 | 标 `[需开发]`；本切片以 tester/只读覆盖，不新增枚举 |
| 既有 206 项回执 | `[文档依据·未实测]` | 不能宣称零退化 | 编码后全量复跑 |

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`diff --check`、行尾/CRLF、`git status --short`；
- 编码阶段：命令、退出码、用例计数、010 应用结果、真实 `merge_sha`/复测记录、DB 断言（脱敏）；
- 不写用户名/主机名/绝对路径/令牌；临时目录 `tempfile`。

## 7. 明确不做

- 不写业务代码/测试/迁移（本批）；
- 不做 CORE-010 构建/发布/回滚与版本分发（ST5-S2）；
- 不接外部通知/Webhook/GitHub Issues/邮件、不做 Android 真机/GUI/付费调用；
- 不新增角色枚举、不改既有路由/动作键语义、不重建既有账本；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令、BUG/NEG/MIG/REG 用例、23 行迁移断言、角色现实核对、安全清单与边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 4 项返工：列表断言保留 009 追加 010（51 保留、52 → ==10）；派单内部同事务 helper（只鉴权 bug.fix.dispatch）；retest_round==fix_round/retest_fail_count、duplicate 仅 fixing/retesting、reopen 活跃指纹 409；写全 begin_merge→merge 的 merged 链 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：daemon 429 改 `==10`、430 改 010 schema，新增 431 行显式断言迁移列表仍含 009 字面量（保 `test_multimodule_ci.py:51`）；51 保留 009、52 改 `==10`；同步行数 24（23 改 + 1 新增） | 待三次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST5-S1-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 ST5-S1-02 | — |
