# 阶段 2 S2 任务计划：产品内刑部独立验收与合并前置门禁

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（S2-01 第 2 轮复审 3 项返工；待第 3 轮终审） |
| 日期 | 2026-11-23 |
| 关联子 PRD | [S2 子 PRD](stage2-s2-xingbu-acceptance-sub-prd.md) |
| 关联验收方案 | [阶段 2 MVP 测试与验收方案](stage2-mvp-test-acceptance-plan.md) |
| 关联 CORE | CORE-008（主）；CORE-001 / CORE-003 / CORE-007 / CORE-015（支撑） |
| 基线 | 本地 `main` `7a089e1`（PR #6 合并后；远端未复核） |
| 风险级 | 暂定 M2；新增角色枚举、改既有 RBAC、改 001–003 迁移、改 `TaskRevision.content_hash`、接真实 Git/合并或产品终验时升 M3 |
| 当前状态 | S2-01 第 2 轮复审 10 项主体到位，剩余 3 处口径已返工；待第 3 轮终审；S2-02~S2-08 未开工；无业务代码、无迁移、无提交 |

## 1. 切片目标与完成定义

在中央账本内实现产品内刑部独立验收的最小闭环：验收者身份隔离、不可变结构化证据、失败返工与预算、账本侧合并前置门禁；为阶段 2 工程代码 PR 提供可审计的合并前置依据。

完成定义：

- S2-01：两份契约文档完成并经规划师/Grok 评审准入；本批不写代码、不建迁移。
- 本切片只提供账本侧独立合并前置判定 `merge-gate-check`；不修改阶段 1 既有 `POST /api/v1/tasks/{id}/transition`（`test_passed`/`begin_merge`/`merge`），既有 transition 仍可绕过门禁；收紧旧转换与真实受控合并留待 CORE-007。
- S2-02~S2-08：按 §2 交付；全部检查通过；独立工程复核通过；产品刑部 bootstrap 门禁经所有者/M3 裁决。
- 既有阶段 1 接口/状态机/测试不退化；不新增角色枚举；不修改 001–003 迁移与 `content_hash`。
- 提交验收前必须由 `supreme_governor`、`developer`、`tester`、`agent_service` 四类身份按现有 `TRANSITION_ROLES["start_test"]` 先执行既有 `start_test` 将任务置于 `testing`；S2 不自动 `start_test`、不收窄该端点，`awaiting_test` 直接提交 409 `invalid_state`。
- 未验证项、阻塞与风险如实记录；不得把契约表述为已实现。

### 1.1 当前项状态（2026-11-23）

| 项 | 状态 | 证据 / 限制 |
|---|---|---|
| S2-01 编码前契约 | `[待准入]` | 首轮 Grok 不通过，已按 6+4 口径返工；待第 2 轮复审 |
| S2-02 迁移 004 / 模型 / 不可变触发器 | `[待准入]` | 未开始；本批禁止创建迁移文件 |
| S2-03 鉴权 / 工部刑部隔离 | `[待准入]` | 未开始；隔离矩阵与错误码已冻结于子 PRD §5.1 |
| S2-04 证据校验 / 脱敏 / 哈希 | `[待准入]` | 未开始；复用 `scripts/verify_stage0.py` 模式集合 |
| S2-05 原子写入 / 状态同步 / 返工预算 | `[待准入]` | 未开始；前置态与状态效果冻结于子 PRD §5.2/§5.8 |
| S2-06 查询 / 合并门禁 | `[待准入]` | 未开始；门禁判定顺序冻结于子 PRD §5.5.3 |
| S2-07 回归 / 阶段 1 兼容 | `[待准入]` | 未开始；`tests/stage2_xingbu/` 尚未创建 |
| S2-08 独立复核 / 覆盖回填 | `[待准入]` | 未开始；依赖 S2-02~S2-07 |

## 2. 任务分解

| ID | 任务 | 依赖 | 产出 | 验证 / 证据 | 责任 |
|---|---|---|---|---|---|
| S2-01 | 编码前契约：范围、旧转换边界/门禁 bypass、隔离矩阵、证据 schema、状态同步、返工预算、API、门禁、测试矩阵 | 子 PRD 准入 | 本文件 + 子 PRD | 规划师/Grok 评审；无代码/迁移 | 哦鲸鲸 + 大肥龙规划师（哈基米代理统筹） |
| S2-02 | 迁移 004 与 `AcceptanceReview` 模型；唯一键/索引/不可变触发器；迁移校验 | S2-01 | `migrations/004_xingbu_acceptance.sql`、`models.py` | 迁移从空库/现库均成功；`schema_migrations` 001–003 哈希不变；更新/删除触发器拒绝 | 哦鲸鲸 |
| S2-03 | 动作授权与工部/刑部身份隔离：`acceptance.create/read`、`merge.gate.check`；Token 身份；六字段矩阵；任务级跨项目 403、review 直查 404 | S2-01/S2-02 | `service.py` 鉴权与隔离逻辑 | 角色矩阵、自批矩阵、跨项目、空白 owner 字段用例 | 哦鲸鲸 |
| S2-04 | 证据校验、SHA/分支/时间/commands、敏感模式扫描、脱敏审计、`evidence_sha256` | S2-01/S2-02 | schemas + 校验/扫描模块 | 422 错误码矩阵；无原文落盘；哈希稳定 | 哦鲸鲸 |
| S2-05 | 原子提交：review + Task CAS + TaskEvent + AuditEvent + IdempotencyKey；仅应用既有 `test_passed`/`test_failed`（`start_test` 为前置）；返工计数/上限与预算封口；防假复验；并发恢复 | S2-02~S2-04 | `service.py` 写入路径 | 同键回放/异体 409；五类记录回滚；第 3 次失败 blocked；第 4 次置回 blocked+409；`awaiting_test` 直接提交 409；仅 `isinstance(exc.orig, sqlite3.IntegrityError)` + 精确 idempotency 约束回放、重复验收→409 `duplicate_acceptance_review`、其他错误不回放 | 哦鲸鲸 |
| S2-06 | 列表/详情/合并门禁 API；字段投影；固定顺序收集全部 reasons；既有 transition 兼容 | S2-05 | `api.py` 路由 + `service.py` 读方法 | 403/404 边界；业务拒绝 200 `allowed=false` + 全量 reasons；既有 transition 回归；旧 transition 可绕过留 CORE-007 | 哦鲸鲸 |
| S2-07 | 测试集与回归：A-06、B-01~B-06、NEG 适用项、幂等/并发/不可变；阶段 1 全量 | S2-05/S2-06 | `tests/stage2_xingbu/` | pytest + 服务层 + 临时 SQLite；HTTP 未实测需标注 | 哦鲸鲸 |
| S2-08 | 独立工程复核与覆盖/证据回填；Grok 只读复核；产品刑部 bootstrap 裁决记录 | S2-07 | 复核记录、覆盖矩阵、报告 | Grok 复核；命令/退出码/哈希；不冒充产品刑部 | Grok + 哦鲸鲸 |

## 3. 计划验收命令（S2 实施后）

```text
python -B -m pytest tests/stage1 -v
python -B -m pytest tests/stage2_xingbu -v
python scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -m unittest discover -s tests -v
git diff --check
```

本批均未执行于 S2 代码（无实现）；不得以“计划命令”冒充证据。S2-01 仅执行文档级 `verify_stage0` 与 `git diff --check`。

## 4. 关键验收用例（计划）

`start_test` 允许 `supreme_governor` / `developer` / `tester` / `agent_service` 四类身份；下表以 tester 为例，不代表收窄该端点。

| 编号 | 场景 | 输入 / 步骤 | 期望 | 证据 |
|---|---|---|---|---|
| A-06 | 刑部独立验收通过 | tester 先 `start_test`，再提交 passed，commands 全部 exit 0 | 200；review 落盘；Task `test_passed` / `test_status=passed`；不自动合并 | review、task、事件/审计 |
| B-01 | 可复现失败 | tester 先 `start_test`，再提交 failed，至少 1 条 exit != 0，failure_reason 非空 | 200；Task `test_failed`；失败证据不可变 | review、task、事件 |
| B-02 | 失败反馈 | 读取失败 review + task | 可读；历史失败保留；不显示伪成功 | 列表/详情 |
| B-03 | 工部修复后返工 | `failed` → `reopen` → 新租约/Attempt → 新 `start_test` → 新提交 | 新 `attempt_id`；`rework_round` 递增；不覆盖旧 review | Attempt、review、task |
| B-04 | 新实例复验 | 新 Attempt + 新 head_sha 后 pass | 200；Task `test_passed`；reviewer 仍是 tester | review、audit |
| B-05 | 通过后合并门禁 | 门禁 allowed → 既有 `begin_merge`/`merge` | 门禁 allowed；既有 transition 不改 | 门禁响应、task |
| B-06 | 达到返工上限 | 连续 3 次 `start_test` + failed；第 4 次经 `reopen`/`start_test` 后提交 | 第 3 次落盘后 Task `blocked` + `rework.budget_exhausted`；第 4 次不写 review、置回 `blocked`、写事件/审计、409 `rework_budget_exhausted` | review、事件、审计 |
| NEG-01 | 无权限角色提交 | developer / worker_service / agent_service / project_lead | 403 `forbidden` + `auth.forbidden`；零写入 | 响应/审计 |
| NEG-02 | 跨项目 tester | 访问他项目任务级接口；按 review ID 直查；任务不存在 | 任务级跨项目/无权限 403 `forbidden`；任务不存在 404；review 直查跨项目/不存在 404；不泄露 | 响应/审计 |
| NEG-05 | 旧 Revision / 旧 Attempt | revision_id 非 current；attempt 归属错误 | 409 `stale_revision` / `attempt_mismatch`；零写入 | 响应/计数 |
| NEG-07 | 工部自批与空值 | reviewer 等于六字段；构造 attempt.agent_id / revision.created_by 异常空值、lease 缺失 | 403 `self_acceptance_forbidden`；空值或 lease 缺失 409 `invalid_state`；零 review/状态变更 | 响应/审计 |
| NEG-08 | 未验收合并 | 无 review、最新 failed、SHA 不一致、task blocked/failed、最新 passed 自批 | 200 `allowed=false`；对应 `missing_xingbu_acceptance` / `latest_review_not_passed` / `sha_mismatch` / `task_blocked` / `self_acceptance_violation`；不改变状态 | 门禁响应/审计 |
| NEG-09 | 证据含凭据 | command/output/failure/env 命中敏感模式 | 422 `secret_detected`；不落原文；脱敏审计 | 响应/审计 |
| NEG-10 | 口头/空证据 | commands 为空、command 或 output_summary 归一化后 <8 或整串为固定空泛词表、缺 exit_code/时间 | 422 `evidence_insufficient`；零写入 | 响应/计数 |
| S2-ID-01 | 同键同体 | 相同 Idempotency-Key + 相同规范体 | 200 回放；review 数 1 | 两次响应/计数 |
| S2-ID-02 | 同键异体 | 相同键 + 不同 verdict/SHA | 409 `idempotency_conflict`；零新增 | 响应/计数 |
| S2-CON-01 | 并发同键 | 两个线程同时提交同键同体 | 仅 1 条 review；两响应一致或一方回放 | 服务层/数据库 |
| S2-CON-02 | 幂等唯一冲突恢复 | 精确命中 `idempotency_keys.scope, idempotency_keys.key` 后重鉴权并重查同一 scope | 权限仍在且幂等行存在则回放；幂等行不存在则原样重新抛出 `IntegrityError`；权限撤销则 403；不编造成功响应 | 服务层/数据库 |
| S2-CON-03 | 重复验收约束 | 命中 `acceptance_reviews(task_id, revision_id, attempt_id, reviewer_actor_id)` 且无幂等行 | 409 `duplicate_acceptance_review`；绝不回放 | 响应/计数 |
| S2-CON-04 | 无关 IntegrityError | 其他表/约束冲突 | 不进入验收回放；原样失败 | 响应/日志 |
| S2-EV-01 | 不可变 | 尝试 UPDATE/DELETE review | 数据库触发器拒绝；无更新/删除 API | SQL/服务层 |
| S2-EV-02 | 证据哈希 | 同一证据不同服务端 `rework_round` | `evidence_sha256` 一致（哈希输入不含 `rework_round`） | 单测 |
| S2-EV-03 | 短/大写 SHA | 7–39 位、含大写字母的 base/head | 422 `invalid_sha`；零写入 | 响应/计数 |
| S2-ST-01 | 非 testing 前置态 | `draft`/`ready`/`awaiting_test`/`test_passed`/`blocked`/`failed`/`cancelled` 直接提交 | 一律 409 `invalid_state`；不写 review/事件/幂等键 | 响应/计数 |
| S2-ST-02 | 预算耗尽后再次提交 | `testing` 且 `prior_failures >= max_rework_rounds` | 不写 review/幂等键；同一事务置回 `blocked`、写 `rework.budget_exhausted` TaskEvent/AuditEvent；409 `rework_budget_exhausted` | 响应/事件 |
| S2-MG-01 | 门禁无 review | task `test_passed` 但当前 Revision 无 review | 200 `allowed=false`；`missing_xingbu_acceptance`；不再追加依赖码 | 响应 |
| S2-MG-02 | 门禁 SHA 不一致 | base/head 与最新 passed 不同 | 200 `allowed=false`；`sha_mismatch` | 响应 |
| S2-MG-03 | 门禁全量原因 | stale revision + task blocked + 最新 failed | 200 `allowed=false`；同时含 `stale_revision`/`task_blocked`/`latest_review_not_passed` | 响应/审计 |
| S2-MG-04 | 门禁最新 passed 自批 | 最新 passed 的 reviewer 与工部身份冲突 | 200 `allowed=false`；`self_acceptance_violation`；不返回 409 | 响应 |
| S2-API-01 | 额外身份字段 | 请求体含 `reviewer_actor_id` | 422 `validation_error`（extra forbid） | 响应 |

## 5. 依赖与阻塞

| 依赖 | 当前状态 | 阻塞处理 |
|---|---|---|
| S2-01 评审/准入 | `[待准入]` | Grok 只读复核 + 规划师准入；未准入不编码 |
| S2 bootstrap 合并门禁 | `[待裁决]` | S2 自身代码 PR 依赖其实现的产品刑部；需所有者/M3 一次性特批；不得自批或自行豁免 |
| S1 合入状态 | `[待裁决]` | S1 `b9246d0` 不在 `main`；S2 使用独立 `tests/stage2_xingbu/`，不假设 S1 存在；合并顺序由规划师/千巡裁决 |
| 迁移 001–003 不变 | `[实测]` 现有迁移与 `schema_migrations` 校验 | 只新增 004；不修改旧文件 |
| 角色/项目成员可用 | `[实测]` `supreme_governor` / `tester` 与项目角色映射 | 不新增角色；需新角色则升 M3 |
| 真实 Git/CI/合并 | `[需开发]` | S2 只做账本侧门禁；CORE-007 后续接真实合并 |
| 既有 `transition` 可绕过门禁 | `[需开发]` | S2 不修改旧转换；收紧 `test_passed`/`begin_merge`/`merge` 与真实受控合并留 CORE-007 |
| HTTP/ASGI 执行环境 | `[待验证]` | 若被拒绝，记录“HTTP 未实测”；服务层/静态测试优先 |
| 证据文件归档 | `[需开发]` | 本切片只入库 JSON；文件归档另立任务 |

### 5.1 PR 合并前门禁（不阻塞本地编码准入）

- S2 自身代码 PR 的 bootstrap 合并门禁 `[待裁决]`：需所有者/M3 一次性特批；该条不属于本地编码准入。
- S1/S2 合并顺序与 `tests/stage2_xingbu/` 集成方式 `[待裁决]`，由规划师/千巡确认。

## 6. 证据与归档

- 本批证据：两份契约文档路径、`verify_stage0` 结果、`git diff --check` 结果；**无代码、无迁移、无测试**。
- S2 实施后计划归档：`docs/reports/stage2-s2-xingbu/`（本批不创建）；每条 review 保存 `review.json`、命令摘要、`evidence_sha256`、任务/事件/审计 ID。
- 不写入 Token、Cookie、密钥、个人目录或内网地址；不把聊天摘要当证据。
- 独立复核：Grok 只读；产品刑部自身验收另行安排；外部 Grok 不计 CORE-008 产品实现。

## 7. 明确不做

- 不写业务代码、不创建 `migrations/004_xingbu_acceptance.sql`、不改 001–003。
- 不新增角色枚举、不改五角色 RBAC、不修改 `TaskRevision.content_hash`。
- 不改既有 `POST /tasks`、`transition`、Attempt/Lease 契约与测试；既有 `transition` 仍可绕过 `merge-gate-check`，收紧留 CORE-007。
- 不执行真实 Git/CI/合并、不启动 Worker/模型、不接 GUI、不触发付费调用。
- 不提交、不推送、不开 PR、不合并；本批只本地文档。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S2 编码前任务计划、S2-01~S2-08、测试矩阵与阻塞 | `[待准入]`；不编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按 S2-01 首轮复审 6+4 口径返工：门禁边界、start_test 四身份、40 位 SHA、幂等/重复约束、门禁 200 reasons、预算封口、词表/哈希/准入拆分 | 待第 2 轮复审 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 按第 2 轮复审 3 项返工：任务级跨项目统一 403、command 同口头摘要规则、invalid_state/rework 无斜杠唯一语义与幂等兜底 | 待第 3 轮终审 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S2-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | S2 bootstrap 合并门禁待裁决 | 2026-11-23 |