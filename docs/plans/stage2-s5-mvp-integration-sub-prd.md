# 阶段 2 S5 子 PRD：S1–S4 控制面全链整合、S4×S2 真实刑部强绑定与 MVP-A/B/C 本地端到端验证

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（S5-01 第 2 轮复审 3 处残留修复；待第 3 轮复审） |
| 状态 | `[待准入]`；本批只写契约，不合并分支、不写业务代码、不创建迁移 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE 范围 | CORE-002/003/004/005/006/007/008/013/014/015（整合验证）；S1–S4 主 CORE 见下表 |
| 项目 ID | `<待账本创建>` |
| 当前人类主责 | 大肥龙规划师（无额度期间由副总管哈基米代理总管统筹；权限与边界不变） |
| 执行 Agent 身份 | 哦鲸鲸（S5-01 契约编写；本切片尚未编码/合并） |
| 关联切片 | S1 `b9246d0`、S2 `bcd8030`、S3 `e2aaa07`、S4 `1d63cdf`（均已 Grok 工程复核，未合入 `main`） |
| 基线 | 本地 `main` `44e7475`（PR #7）；远端未复核 |
| 创建 / 更新 | 2026-11-23 |

本子 PRD 只冻结 S5 的编码前整合契约；**不表示任何整合、端到端或阶段 2 完成已实现**。

## 1. 目标与真实问题

- 用户问题：S1–S4 各自通过 Grok 工程复核，但仍停留在隔离分支；共享模型/动作/Schema/路由未合并，迁移 004/005/006 与测试断言未统一，S4 的刑部引用仍是合成 `ACR-` 占位，无法证明四个控制面可在同一账本、同一 API、同一真实本地 Git/SQLite/HTTP 流程中共同工作。
- 期望结果：在 `feat/stage2-s5-mvp-integration` 内按固定顺序整合四个切片，形成 6 份迁移与 97 项既有测试全部兼容的集成树；补上 S4×S2 真实 `acceptance_reviews` 强绑定；新增真实本地 Git Worktree/SQLite WAL/ASGI 的 MVP-A/B/C 端到端联调测试。
- 为什么现在做：S5 是阶段 2 控制面从“逐切片工程证据”走向“全链本地验证”的唯一整合点；不做则无法证明阶段 2 的最小闭环能力。
- 不做的后果：四个切片各自绿但无法共同运行；S4 继续使用伪 ACR；迁移/共享文件冲突在后续合流时集中爆发；MVP-A/B/C 无法完成真实端到端验证。

## 2. 范围与非目标

### 2.1 本次范围

- 将四个已审分支按 **S1 → S2 → S3 → S4** 固定顺序整合进 S5 分支，保留各自 Commit 与最终合并链。
- 固定六份迁移：`001_initial` → `002_ledger_v01` → `003_worker_leases_v02` → `004_xingbu_acceptance` → `005_admission_dispatch` → `006_git_merge_cabinet`；001–003 原文件/校验和不变。
- 合并四个共享文件：`control_plane/models.py`、`service.py`、`schemas.py`、`api.py`；保留四个内聚模块 `intent.py`、`xingbu.py`、`admission.py`、`cabinet.py`。
- 升级 `cabinet.py` 的 merge 创建：真实查询 S2 `acceptance_reviews`，并调用 S2 合并门禁内部判定；S4 不再接受合成 ACR。
- 新增 `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`，用真实本地 Git 仓库/独立 Worktree/SQLite WAL/ASGI/确定性命令跑通 MVP-A/B/C。
- 既有 97 项测试必须全部兼容并列运行：`tests/stage1` 13、`tests/stage1_worker/test_worker_service.py` 32、`tests/stage2` 26、`tests/stage2_xingbu` 11、`tests/stage2_admission` 10、`tests/stage2_cabinet` 5。

### 2.2 明确非目标

- 不新增角色枚举、不改五角色全局 RBAC、不修改 `migrations/001~003`、不修改 `TaskRevision/content_hash`。
- 不修改阶段 1 既有 `POST /tasks` / `transition` / `acquire_lease` 契约；旧转换仍可绕过新账本（S2/S4 已记录），S5 不收紧。
- 不把四个分支合入 `main`、不推送、不开 PR、不触发 CI、不改远端。
- 不接入真实付费 LLM API、不调用真实模型、不改 DS Bot、不改 `control_plane/web`、不改 `Plan/`。
- 不执行远端 GitHub 写、push 或远程 PR 合并；S5 的真实 Git 仅为 `tempfile` 隔离的本地仓库/Worktree，不冒充跨物理机或远端合并。
- 不发送真实群聊/用户消息；S4 仅登记回奏与幂等键。
- 不把 S5 本地通过表述为阶段 2 正式关闭或产品刑部通过；S2 冷启动与 S1–S5 合流路径仍由所有者裁决。
- 不把 97 项既有测试通过替代 MVP-A/B/C 端到端；不以 E2E 替代产品刑部/所有者验收。

### 2.3 受影响模块

- `control_plane/models.py`：合并 S2 `AcceptanceReview`、S3 `ExecutionChannel`/`AdmissionDecision`/`SubPrdAdmission`、S4 `GitDelivery`/`MergeRecord`/`CabinetReport`。
- `control_plane/service.py`：合并 S2/S3/S4 动作键与方法；保留 S1 `intent.py` 接线。
- `control_plane/schemas.py` / `api.py`：合并四切片 Schema 与路由，确保路径/动作无冲突。
- `control_plane/xingbu.py`：抽取/复用纯业务合并门禁判定（不扩大 S2 API 角色）。
- `control_plane/cabinet.py`：真实 ACR 查询、S2 门禁联动、错误码与审计。
- `migrations/004–006`：已由 S2/S3/S4 提供；S5 只合并与验证。
- `tests/stage1*` 动态迁移断言：统一为 001–006 目录动态断言。
- `tests/stage2_cabinet/test_git_merge_cabinet.py`：真实 S2 review 准备与负向补强。
- `tests/stage2_mvp_e2e/`：新增真实本地端到端套件。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 五角色、项目成员、跨项目拒绝 | 只合并 S1–S4 既有动作键；不新增角色；任务级 403/404、单对象 404 保持 |
| 账本与状态语义 | 唯一账本、Revision、六维状态 | 合并模型/迁移；S2/S4 绑定当前 Revision；S5 不改既有转换语义 |
| Git 与合并 | 独立 Worktree、基线 SHA、M1–M3 | 真实本地临时仓库/Worktree；S4 账本绑定 S2 ACR；不执行远端 |
| 独立验收 | 工部/刑部隔离、失败返工 | S5 只做 S2 与 S4 的真实联动；产品刑部自身仍待冷启动裁决 |
| 资度/额度 | 项目渠道、D1–D4、未知额度不可用 | 整合 S3；E2E 覆盖 waiting/recovery；不调用付费 API |
| 内阁发言 | 仅内阁对外 | 整合 S4；E2E 覆盖越权 403 |
| 安全与隐私 | 凭据扫描、审计、最小权限 | 合并四切片规则；E2E 不写敏感信息；临时目录隔离 |
| 迁移纪律 | 001–003 冻结、动态计数 | 六份迁移固定顺序；动态断言全部 001–006；不改旧文件 |

## 4. 整合顺序、迁移与共享文件

### 4.1 分支整合顺序（不在本批执行）

S5 分支 `feat/stage2-s5-mvp-integration` 从 `main 44e7475` 创建。实施阶段严格按以下顺序：

1. `git merge --no-ff b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`（S1）
2. `git merge --no-ff bcd803079920415148c43c4629689c1bcdcbc671`（S2）
3. `git merge --no-ff e2aaa07f4ea065c3a8641bfa086f78e8f3982971`（S3）
4. `git merge --no-ff 1d63cdfcd6d4bdf5dc051b9c7d5d2f0eb8dc9940`（S4）

- 每一步产生独立整合提交并记录 SHA；不 rebase、不 squash、不 cherry-pick 改写已审提交。
- 冲突解决原则：保留四切片全部实现；共享文件按并集合并；不得丢弃任一动作键/模型/路由/测试。
- 任一步失败则停在当前步骤，不继续下一步；不伪造后续整合通过。

### 4.2 六份迁移固定顺序

```text
001_initial
002_ledger_v01
003_worker_leases_v02
004_xingbu_acceptance
005_admission_dispatch
006_git_merge_cabinet
```

- `001~003` 原文件与校验和一字节不改。
- 实现阶段把阶段 1 四处迁移断言统一为按 `migrations/*.sql` 目录排序的动态计数/最后文件名；**禁止保留单切片的旧计数 4 或 5**；集成树必须显式断言排序后正好是 `001_initial`、`002_ledger_v01`、`003_worker_leases_v02`、`004_xingbu_acceptance`、`005_admission_dispatch`、`006_git_merge_cabinet` 六份，迁移后 `schema_migrations` 为六条、`schema_version="006_git_merge_cabinet"`；动态目录断言与显式名称/顺序同时保留；不修改 `001~003` 文件与校验和。

### 4.3 共享文件合并清单

| 文件 | 合并内容 | 冲突解决必须保留 |
|---|---|---|
| `control_plane/models.py` | S2 `AcceptanceReview`、S3 `ExecutionChannel`/`AdmissionDecision`/`SubPrdAdmission`、S4 `GitDelivery`/`MergeRecord`/`CabinetReport` | 全部模型类、JSON 字段、唯一约束；不重复/不覆盖 |
| `control_plane/service.py` | S2 `acceptance.*` + `merge.gate.check`；S3 `channel.*`/`admission.*`/`subprd.*`/`dispatch.gate.check`；S4 `git.delivery.*`/`merge.record.*`/`cabinet.report.*` 与对应方法 | 全部 ACTION_ROLES、方法、局部 import；不丢 S1 接线 |
| `control_plane/schemas.py` | S2 `CommandEvidence`/`AcceptanceReviewCreate`/`MergeGateRequest`；S3 渠道/准入/子PRD/调度；S4 delivery/merge/report | 全部请求模型、`extra="forbid"` |
| `control_plane/api.py` | S2 acceptance 4 路由；S3 channels/admission/subPRD/dispatch；S4 deliveries/merge/reports | 全部路由、依赖、Header/Query；无同路径冲突 |
| 内聚模块 | `intent.py`/`xingbu.py`/`admission.py`/`cabinet.py` | 四模块并列共存；service 只做最小接线 |
| 测试 | `tests/stage1`、`tests/stage1_worker/test_worker_service.py`、四切片测试目录 | 全部保留；共享断言统一为动态六迁移 |
| 既有 97 项 | 13 + 32 + 26 + 11 + 10 + 5 | 全部在集成树上通过；不删测试、不弱化断言 |

### 4.4 S1 非阻断加固项

- S1 `intent` 的 `sqlite3.IntegrityError` 收紧项**不在 S5 随意修改**；保持已审 S1 契约/代码现状，作为后续加固项记录，避免联调切片扩大范围。
- 若集成后发现真实并发缺陷，另开 FixTask，不以“顺手重构”改变 S1 语义。

## 5. S4×S2 真实刑部强绑定

### 5.1 查询与判定顺序

S5 修改 `control_plane/cabinet.py::create_merge`，在既有 S4 校验之后补充 S2 真实绑定。固定顺序：

1. 既有 S4：Task 404/项目/角色、M3/自合、Revision/Delivery/SHA/merge_sha/target/CI/m3_approval。
2. `xingbu_review_ref` 正则仍为 `^ACR-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`；不合法 → **422 `validation_error`**。
3. 查询 S2 `acceptance_reviews`：不存在或 `review.task_id != task_id` → **404 `not_found`（同形正文）**。
4. 记录属当前任务但 `review.revision_id != task.current_revision_id` → **409 `stale_acceptance_revision`**。
5. 数据库 `review.verdict != "passed"` → **409 `xingbu_not_passed`**。
6. 请求体 `xingbu_verdict != "passed"` → **409 `xingbu_not_passed`**。该检查必须在 review 存在性/归属 404 与旧 Revision 409 之后，不得前移。
7. `review.base_sha != delivery.base_sha` **或** `review.head_sha != delivery.head_sha` → **409 `acceptance_sha_mismatch`**。
8. 调用 S2 真实合并门禁内部判定（当前 Task/Revision、delivery.base/head）：
   - 若 S2 返回拒绝 reasons（`stale_revision`/`task_blocked`/`latest_review_not_passed`/`sha_mismatch`/`self_acceptance_violation` 等） → **409 `merge_gate_denied`**，响应与审计带具体 reason 码；不写 `merge_records`。
9. 全部通过 → 写入 S4 `merge_records`；记录 ACR 与真实 review 绑定。

所有拒绝必须在 `_idempotent` 写入/成功行之前抛出并回滚；拒绝路径不写 `merge_records`、不写成功幂等响应、不返回合成成功。

### 5.2 S2 内部门禁复用（不扩大 S2 API 角色）

- S4 M1/M2 允许 `agent_service`，但 S2 `merge.gate.check` 角色仅 `supreme_governor`/`developer`/`tester`；**不得为 agent_service 扩大 S2 动作角色或伪造 actor**。
- S2 `check_merge_gate` 的 `task_blocked` 语义为 **`lifecycle_status != "test_passed"`**（不是仅 `blocked`）；旧 `begin_merge` 会把 `test_passed` 改为 `merge_pending`，因此 **`create_merge` 必须发生在 `begin_merge` 之前**（此时生命周期仍为 `test_passed`）。
- S5 从 `control_plane/xingbu.py` 抽取纯业务判定函数（如 `evaluate_merge_gate(service, session, task, expected_revision_no, base_sha, head_sha)`），包含 S2 §5.5.3 的全部业务检查；`check_merge_gate` 保留原授权包装并调用该函数。
- S4 在完成自身 `merge.record.create` 授权后、使用**调用方已打开的同一个 SQLAlchemy `session`** 调用该内部函数；helper 不做鉴权、不开新 session、不写 `merge_gate.checked` 审计；S2 外部 API `/merge-gate-check` 继续保持 HTTP 200，不得改为 409。
- S2 既有 11 项测试必须保持通过；新增内部函数单测覆盖 S2 门禁原因。

### 5.3 `merge_gate_denied` 响应

- HTTP 409，`error.code="merge_gate_denied"`；错误体附 `reasons` 数组（每项 `code`/`message`，来自 S2 门禁）；其他错误字段保持既有格式。
- 实现上给 `DomainError` 增加**默认空的可选 `details` 字段**；仅 `merge_gate_denied` 在响应体中携带 `reasons`（通过 `details`）。其余既有错误响应体严格保持 `code`/`message` 不变，避免破坏阶段 1/2 既有断言。
- 审计 `merge.gate_rejected` 记录 `delivery_id`、`xingbu_review_ref`、`reason_codes`、`task_id`；不写 `merge_records`、不写幂等成功响应。
- 响应/审计不包含 Token、命令原文或敏感信息。

### 5.4 测试同步

- `tests/stage2_cabinet/test_git_merge_cabinet.py` 原先合成 `ACR-` UUID 的用例必须改为：
  1. 先由 S2 API 创建真实 `passed` 验收记录（task testing + succeeded attempt + commands + review）；
  2. 使用真实 `review_id` 创建 S4 merge record；
  3. 保留原有全部断言，不降低严格度；
  4. 新增两条**可达**负向路径：
     a. 创建真实 `failed` review（`verdict="failed"`）后调用 `create_merge` → 409 `xingbu_not_passed`；
     b. 真实 `passed` review 后先走既有 `block`（`test_passed` → `blocked`），再调用 `create_merge` → 409 `merge_gate_denied`，且 `reasons` 含 `task_blocked`。
- 自批仍是 S2 创建时 403 `self_acceptance_forbidden` 且不落库；内部 helper 复用与创建时相同的身份判定集合，不要求先通过 API 造出一条自批记录。
- S2/S3/S4 原有测试计数不变（11/10/5）；新增断言/用例额外记录。

## 6. 本地真实端到端测试架构

新增 `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`（及必要 `__init__.py`/`conftest.py`）。

### 6.1 环境

- `tempfile.TemporaryDirectory` 隔离；Windows 清理 `ignore_cleanup_errors=True`。
- 临时 Git 仓库：`git init` + **仅 `git config --local`**；严禁 `--global` 或 `--system`；用 `git worktree add` 创建独立工作树；`base_sha`/`head_sha` 取真实 `git rev-parse` 40 位。
- SQLite：临时文件 DB，启用/断言 WAL；所有 sqlite3 连接 `contextlib.closing`。
- 控制面：`SyncASGIClient` 走真实 ASGI/HTTP；不 mock service/账本。
- 确定性测试命令：在临时 Worktree 内运行本地 Python 脚本/命令，记录真实 `exit_code`、输出摘要、环境摘要、起止时间；禁止网络/模型调用；通过 `PYTHONHASHSEED=0` 等固定非敏感环境。
- 不写仓库；测试结束清理 Worktree/临时仓库/DB。

### 6.2 MVP-A（A-01~A-08 正常全闭环）

1. S1 意图命令创建 Task + Revision 1。
2. S3 创建 D1 渠道（active/approved/available），难度准入 `admitted`；工部结构化子 PRD 登记。
3. 阶段 1 Worker/实例/心跳/租约；S3 调度门禁 `allowed`；执行成功。
4. 临时 Git Worktree 提交真实改动，取 `base_sha`/`head_sha`；S4 登记 `git_deliveries`。
5. `start_test` → S2 测试者执行临时仓库真实命令并提交不可变 `passed` 验收记录；S2 `merge-gate-check` 通过。
6. 临时仓库受控本地合并，取 `merge_sha`；S4 登记 M2 `merge_records`，真实强绑 S2 `ACR-`；既有合并转换完成。
7. 既有构建/发布/用户验收推进；S4 内阁回奏 `merged` 与 `delivered`；工部/刑部/Worker 越权回奏 403。

### 6.3 MVP-B（B-01~B-06 失败返工与预算封口）

- 临时仓库注入稳定失败 → S2 失败记录（B-01/B-02）。
- 工部修复新 Commit + 新 Attempt + 新 Delivery → S2 复验通过 → 受控合并（B-03/B-04/B-05）。
- 另建任务连续 3 次失败 → `blocked`；`reopen`/`start_test` 后第 4 次 S2 提交仍 409 `rework_budget_exhausted` 且保持 `blocked`（B-06）。
- 另建“已有 passed 验收后 blocked”样本：S4 merge 创建被 S2 门禁 `task_blocked` 拒绝为 409 `merge_gate_denied`，无 merge 记录。

### 6.4 MVP-C（C-01~C-04 受阻与恢复）

- Worker 离线：S3 门禁 200 `allowed=false`，**仅断言 `worker_unavailable`**；不创建租约、不中央偷跑（NEG-04）。
- 超限心跳：实例状态为 `resource_exceeded` 时，**仅断言 `worker_resource_limit_exceeded`，不得标成 `worker_paused`**（NEG-12）。
- `worker_paused` 仅用于实例自身 `paused` 且池内无合格实例；不得用 `workers.status` 代替实例状态。
- 额度 `unknown` 进入 `waiting_quota`，原因码 `quota_unknown`。
- 额度 `exhausted` 且显式 `remaining_units=0` 进入 `waiting_quota`，原因码 `quota_exhausted`。
- 额度 `exhausted` 加 `remaining_units=None` 仍是 **422 `validation_error`**，不进入 `waiting_quota`（NEG-03）。
- 恢复 Worker 在线与额度后，重新准入/门禁通过，继续闭环（C-04）。
- 越权/跨项目/自批/自合/非内阁发言：403 留痕（NEG-01/02/07）。
- NEG-08（未验收不得合并）不是 403：无当前 Revision passed review 不得写 `merge_records`；旧 `task.merge_status=merged` 也不能让内阁 `merged` 报告成立。

## 7. 验收标准

### 7.1 功能

- [ ] S1→S2→S3→S4 顺序整合完成，四个 Commit 均在 S5 历史中，无丢失。
- [ ] 六份迁移全部运行，001–003 未改，动态断言验证 001–006。
- [ ] 97 项既有测试全部通过；不删/不弱化。
- [ ] S4 merge 真实查询 S2 `acceptance_reviews`，错误/门禁/拒绝码符合 §5。
- [ ] S4 原合成 ACR 用例改为真实 S2 记录，原断言保留。
- [ ] MVP-A/B/C 本地真实端到端全部通过（环境允许时）。
- [ ] A-08 状态一致性：`merged` 只认当前 Revision `merge_records`、`delivered` 需 `acceptance_status=accepted`；旧 `task.merge_status=merged` 不使报告成立（`status_mismatch` 归 A-08）。
- [ ] 既有旧转换仍可绕过新账本已记录，未在 S5 假装强制保护。

### 7.2 负向

- [ ] S2 ACR 不存在/跨任务 404；旧 Revision 409；DB verdict 409；SHA 409；failed review 的 `xingbu_not_passed` 与 passed 后 `block` 的 `merge_gate_denied/task_blocked` 均可达。
- [ ] NEG-08（未验收不得合并）：无当前 Revision 的 passed review 不得写 `merge_records`；即使通过旧 `begin_merge`/`merge` 把 `task.merge_status` 置为 `merged`，内阁 `report_type="merged"` 也仍不得成立。`status_mismatch` 放 A-08 用例，不占用 NEG-08。
- [ ] 97 项测试及 S2/S3/S4 原负向断言全部保留。
- [ ] 越权/自批/自合/非内阁 403；NEG-03/04/07/08/12 覆盖。
- [ ] 无真实远端 Git/付费 API/消息发送；临时 Git 不冒充远端。
- [ ] `tests/stage1_worker` 27 项本地 TCP HTTP 与 GUI 浏览器仍 `[待验证]`。

### 7.3 工程证据

```text
S1 intent → S3 channel/admission/sub-PRD → Stage1 lease/attempt
→ S4 delivery → S2 acceptance_reviews → S2 merge gate
→ S4 merge record (real ACR) → local Git merge → S4 cabinet report
```

- 证据：真实 Git SHA、SQLite WAL、ASGI 响应、命令退出码、review_id、merge_id、report_id、审计/事件。
- E2E 不写仓库、不推远端；全部临时目录隔离。

## 8. 诚实边界与未验证

- `tests/stage1_worker` 27 项本地 TCP HTTP 用例 `[待验证]`；`tests/stage1_gui_v02` 浏览器用例 `[待验证]`。
- 真实远端 GitHub/PR/分支保护/跨物理机合并 `[需开发]`；S5 只用本地临时仓库/Worktree。
- 真实外部群聊/通知发送 `[需开发]`；S4 只登记回奏与幂等键。
- 真实付费模型/API、真实 Worker 执行器 `[暂不可行]`；S5 不调用。
- S5 本地通过仍不合并 `main`；S2 冷启动特批、S1–S5 合流路径、产品刑部/所有者验收仍 `[待裁决]`。
- 旧 `transition`/`acquire_lease` 仍可绕过新账本，S5 不收紧，留后续执行器整合切片。

## 9. 风险与未决

| 风险/未决 | 影响 | 责任 | 处理 |
|---|---|---|---|
| S1/S2/S3/S4 共享文件冲突 | 合并可能丢动作/模型/路由/测试 | 开发/复核 | 并集合并、逐文件冲突清单、97 测试与 E2E 复跑；不 squash |
| S2 内部门禁复用越权 | 可能被误认为扩大 agent_service 权限 | 安全/复核 | 只调用纯业务 helper；S2 API 角色不变；记录设计与审计 |
| S2 冷启动未裁决 | S5 本地整合不能合入 main | 所有者 | S5 不合并；等待裁决 |
| 真实本地 Git 与远端不等价 | 本地合并不能证明远端保护 | 全体 | `[需开发]` 远端执行器；S5 不宣称远端 |
| ASGI/pytest 环境被拒 | E2E 无法执行 | 开发 | 如实 `[待验证]`；不伪造 |
| MVP-B 预算/门禁交叉样本 | 需明确“预算封口”与“门禁拒绝”两个任务 | 开发/复核 | 分别建任务，避免一个任务承担互相矛盾状态 |
| 迁移顺序/校验 | 切片分支各自改共享测试 | 开发/复核 | 统一动态 001–006 断言；不改 001–003 |
| 真实模型/额度/通知未接线 | MVP 仅本地账本闭环 | 规划/所有者 | `[需开发]` 后续执行器；不冒充 |

## 10. 交付记录

| 项目 | 内容 |
|---|---|
| 代码/文档/构建 | 本批仅 S5 两份契约；无业务代码、无迁移、无分支合并 |
| 测试与结果 | 未编写/未执行 S5 测试；S5-01 仅契约 |
| 合并链接/SHA | 无；未提交、未推送、未合并 |
| 未完成项 | S5-02~S5-08、97 测试集成、真实 E2E、Grok 复核、所有者裁决 |
| 阻塞原因（截至当时） | S5-01 待准入；S1–S4 未合入 main；S2 冷启动/合流顺序待裁决。后续 S1–S5 已按方案 A 经 PR #10 `ebbdb8c` 合入 `main`，上述阻塞已解除，但不等于产品刑部验收 |

## 11. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S5 整合顺序、迁移、共享文件、S4×S2 真实绑定、MVP-A/B/C E2E 契约 | `[待准入]`；不合并/不编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：verdict 顺序/DomainError.details、task_blocked/create_merge 时序、可达负向、准入不阻断本地、Worker/额度精确码、NEG-08/六迁移/local git config | 待第 2 轮复审 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 按第 2 轮复审 3 处残留：删除 4/5/6 矛盾句、NEG-07 统一为 S2 403 且不要求 S4、额度 unknown/exhausted/None 三句精确对齐、NEG-08 移出 403 | 待第 3 轮复审 |

## 12. 准入检查（编码前）

- [ ] 能追溯 S1–S4 已审 Commit 与正式 S5 任务
- [ ] Master PRD/路线图/测试方案一致
- [ ] 权限、项目隔离、迁移、回滚边界已确认
- [ ] 非目标明确，未提前合并/推送
- [ ] 正常、失败、负向 E2E 均可执行
- [ ] 97 项既有测试与新增 E2E 证据链可采集

S2 冷启动与 S1–S5 合流顺序的裁决**仅阻断合入 `main`，不阻断本工作树的 S5 本地整合与验证**；不得把该裁决列为 S5 本地开发准入条件。

## 13. 批准与交接

| 角色 | 姓名/Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S5-01 工程复核 | 2026-11-23 |
| 治理批准 | 所有者/有效最高治理 | S2 冷启动、S1–S5 合流、产品刑部待裁决 | 2026-11-23 |