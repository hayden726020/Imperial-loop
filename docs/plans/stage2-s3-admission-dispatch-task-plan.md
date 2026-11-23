# 阶段 2 S3 任务计划：户部准入、合法额度台账、子 PRD 准入与调度前置门禁

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.2（S3-01 首轮复审 6 项返工；待第 2 轮复审） |
| 日期 | 2026-11-23 |
| 关联子 PRD | [S3 子 PRD](stage2-s3-admission-dispatch-sub-prd.md) |
| 关联验收方案 | [阶段 2 MVP 测试与验收方案](stage2-mvp-test-acceptance-plan.md) |
| 关联 CORE | CORE-004 / CORE-006 / CORE-014（主）；CORE-001 / CORE-003 / CORE-005 / CORE-015（支撑） |
| 基线 | 本地 `main` `d6a9187`（远端未复核） |
| 风险级 | 暂定 M2；新增角色枚举、改既有 RBAC、改 001–003、改 `TaskRevision/content_hash`、真实模型/付费调用/Worker 启动或额度扩张时升 M3 |
| 迁移 | 暂定 `migrations/005_admission_dispatch.sql`（S2 占 004；合流前统一排序/重编号，不改 001–003） |
| 测试目录 | `tests/stage2_admission/`（独立于 S1 `tests/stage2/`、S2 `tests/stage2_xingbu/`） |
| 当前状态 | S3-01 首轮 Grok 不通过，已按 6 项口径返工；待第 2 轮复审；S3-02~S3-08 未开工；无业务代码、无迁移、无提交 |

## 1. 切片目标与完成定义

在中央账本内建立阶段 2 MVP-A/C 的前置能力：项目级执行渠道/额度台账、D1–D4 难度准入、不可变子 PRD 登记、固定顺序非短路的调度前置门禁；所有判定可由账本与审计复现。

完成定义：

- S3-01：两份契约文档完成并经规划师/Grok 评审准入；本批不写代码、不建迁移。
- S3-02~S3-08：按 §2 交付；全部检查通过；独立工程复核通过。
- 不新增角色枚举、不改 001–003、不改 `TaskRevision/content_hash`、不改既有 `POST /tasks`/`transition`/`acquire_lease`。
- 未知额度/耗尽额度/未批准/禁用/未知许可绝不当可用；无 Worker 时调度门禁拒绝，不中央偷跑。
- 未验证项、阻塞与风险如实记录；不得把契约表述为已实现。

### 1.1 当前项状态（2026-11-23）

| 项 | 状态 | 证据 / 限制 |
|---|---|---|
| S3-01 编码前契约 | `[待准入]` | 首轮 Grok 不通过，已按 6 项口径返工；待第 2 轮复审 |
| S3-02 迁移 005 / 模型 / 不可变触发器 | `[待准入]` | 未开始；本批禁止创建迁移文件 |
| S3-03 渠道台账 / 鉴权 / 脱敏 | `[待准入]` | 未开始；字段/规则冻结于子 PRD §5.1 |
| S3-04 难度准入决策引擎 | `[待准入]` | 未开始；档位/排序/reason 冻结于 §5.2 |
| S3-05 结构化子 PRD 准入 | `[待准入]` | 未开始；校验/不可变冻结于 §5.3 |
| S3-06 调度前置门禁 | `[待准入]` | 未开始；固定原因顺序冻结于 §5.4 |
| S3-07 测试 / 阶段 1 兼容 | `[待准入]` | 未开始；`tests/stage2_admission/` 尚未创建 |
| S3-08 独立复核 / 覆盖回填 | `[待准入]` | 未开始；依赖 S3-02~S3-07 |

## 2. 任务分解

| ID | 任务 | 依赖 | 产出 | 验证 / 证据 | 责任 |
|---|---|---|---|---|---|
| S3-01 | 编码前契约：渠道字段/额度、D1–D4 规则/排序、子 PRD 校验、门禁原因顺序、API/角色/幂等、测试矩阵 | 子 PRD 准入 | 本文件 + 子 PRD | 规划师/Grok 评审；无代码/迁移 | 哦鲸鲸 + 大肥龙规划师（哈基米代理统筹） |
| S3-02 | 迁移 005 与 `ExecutionChannel`/`AdmissionDecision`/`SubPrdAdmission` 模型；约束/索引/不可变触发器 | S3-01 | `migrations/005_admission_dispatch.sql`、`models.py` | 空库/现库迁移；001–003 文件与校验和不变；UPDATE/DELETE 触发器拒绝；渠道 CHECK 组合；阶段 1 迁移计数/最新版本断言改为目录排序动态计算 | 哦鲸鲸 |
| S3-03 | 渠道台账 API：create/read/update；项目绑定；额度一致性；敏感模式扫描；版本 CAS；幂等 | S3-02 | service/admission 模块 + schemas/api | 角色/跨项目；unknown/exhausted/unapproved/disabled；secret 422；PATCH 冲突 | 哦鲸鲸 |
| S3-04 | 难度准入：当前 Revision 绑定；D1–D4 过滤；确定性排序；等待 reason 优先级；不可变决策；事件/审计/幂等 | S3-03 | admission 引擎 + API | A-02/C-02/NEG-03；档位矩阵；候选排序；旧 Revision 409；回放 | 哦鲸鲸 |
| S3-05 | 子 PRD 准入：CORE/目标/非目标/约束/验收/路径/声明哈希；脱敏；不可变；幂等 | S3-02/S3-03 | sub-PRD 服务 + API | A-04；非法 CORE/路径/哈希/空泛目标；secret 422；触发器 | 哦鲸鲸 |
| S3-06 | 调度门禁：任务状态、准入、子 PRD、可见 Worker 实例级心跳/资源/槽位/暂停、active lease；固定顺序收集 reasons；200 业务拒绝；审计 | S3-04/S3-05 | `dispatch-gate-check` 服务/API | A-03/C-01/C-04/NEG-04/NEG-12；不可见 worker_id 200 `worker_unavailable`；实例级评估不误杀；不改任务 | 哦鲸鲸 |
| S3-07 | 测试集与回归：A-02/A-03/A-04、C-01/C-02/C-04、NEG 适用项、不可变/幂等/并发/阶段 1 兼容 | S3-03~S3-06 | `tests/stage2_admission/` | pytest + 服务层 + 临时 SQLite；HTTP 未实测需标注 | 哦鲸鲸 |
| S3-08 | 独立工程复核与覆盖/证据回填；Grok 只读复核；迁移排序/Worker 绑定缺口记录 | S3-07 | 复核记录、覆盖矩阵、报告 | Grok 复核；命令/退出码/哈希；不冒充产品刑部 | Grok + 哦鲸鲸 |

## 3. 计划验收命令（S3 实施后）

```text
python -B -m pytest tests/stage2_admission -q
python scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -m unittest discover -s tests -v
python -m py_compile <新增/修改 Python 文件>
ruff check --no-cache <新增/修改 Python 文件>
git diff --check
```

本批均未执行于 S3 代码（无实现）；不得以“计划命令”冒充证据。S3-01 仅执行文档级 `verify_stage0` 与 `git diff --check`。

## 4. 关键验收用例（计划）

| 编号 | 场景 | 输入 / 步骤 | 期望 | 证据 |
|---|---|---|---|---|
| A-02-admit | 有合格渠道 | 项目内 D1 渠道，active/approved/available；任务 D2 | 200 `admitted`；selected=D1；候选/理由/选择落盘；任务状态不变 | decision、事件/审计 |
| A-02-wait-unknown | 额度未知 | 唯一渠道 quota=unknown | `waiting_quota`；reason `quota_unknown`；不派单 | decision |
| A-02-wait-exhausted | 额度耗尽 | quota=exhausted，remaining=0 | `waiting_quota`；reason `quota_exhausted`；不派单 | decision |
| A-02-unapproved | 未批准/禁用 | owner_approved=0 或 status=disabled | 不可用；`channel_unapproved`/`no_active_channel` | decision/审计 |
| A-02-tier | 档位矩阵 | D1–D4 任务 × D1–D4 渠道 | 按 §5.2.2 只允许 rank<=task_rank；越级 `tier_mismatch` | decision |
| A-02-deterministic | 多候选排序 | 多个合格渠道 | 按 tier/quota/remaining/updated_at/id 确定；重复评估同选 | decision |
| A-02-reason-independent | waiting 独立谓词 | 同时存在未批准、额度耗尽、额度未知渠道 | `reason_codes` 同时包含对应码；`reason_code` 按固定优先级取首个；无级联 | decision |
| A-03-gate-allow | 调度允许 | 合格 decision+sub-PRD+online worker；task ready | 200 allowed=true；不建租约、不改状态 | gate 响应/审计 |
| A-03-gate-stale | 过期 expected 仍评估当前 | expected=2、current=1，当前 Revision 有准入/子 PRD | 200 reasons 含 `stale_revision`，仍按 current 判定，不误报 missing | gate/审计 |
| A-03-worker-invisible | 不可见 worker_id | 不存在或无本项目租约历史 | 200 allowed=false + `worker_unavailable`；绝不 404 | gate/审计 |
| A-03-worker-instance | 实例级候选 | 同一 Worker 一 paused + 一 online 合格；另有 starting/resource_exceeded | 有合格实例→无 Worker 码；仅 paused→`worker_paused`；仅 starting/resource/limits 不足→`worker_resource_limit_exceeded` | gate/资源 |
| A-03-no-worker | 无 Worker | 项目无可见 online/fresh worker | 200 allowed=false；`worker_unavailable`；不中央执行 | gate/审计 |
| A-03-active-lease | 已有租约 | task 有 active lease | `active_lease_conflict`；不重复派单 | gate/lease |
| A-04-subprd | 子 PRD 登记 | 合法 core/goal/non-goals/constraints/acceptance/doc_path/hash | 200；不可变记录；门禁可读 | 记录/事件 |
| C-01-offline | Worker 离线 | 心跳超时/暂停 | `worker_unavailable`/`worker_paused`；任务不派单 | gate/心跳 |
| C-02-quota | 额度不足/未知 | 渠道状态变更 | 等待/拒绝；不越权调用 | decision/gate |
| C-04-recovery | 恢复 | Worker/额度恢复后重新评估 | 新 decision/gate 可 allowed；旧记录不覆盖 | 新记录/审计 |
| NEG-01 | 无权限 | tester/agent/worker 写渠道/准入/子 PRD | 403 `forbidden` + auth 审计 | 响应/审计 |
| NEG-02 | 跨项目/项目列表 | 非成员访问项目渠道列表；任务级；对象直查 | 项目列表 404；任务级存在跨项目 403、不存在 404；对象直查 404 | 响应/审计 |
| NEG-03 | 额度未知/耗尽 | 尝试派单 | 不派单；等待/拒绝 | decision/gate |
| NEG-04 | Worker 离线偷跑 | 无可用 Worker | gate allowed=false；无 Attempt/Lease/进程 | gate/账本 |
| NEG-05 | 旧 Revision | 旧 revision_no 提交准入/子 PRD | 409 `stale_revision`；零写入 | 响应/计数 |
| NEG-09 | 凭据泄漏 | name/provider/goal/doc 等含敏感模式 | 422 `secret_detected`；不落原文；脱敏审计 | 响应/审计 |
| NEG-12 | 资源硬限 | 配置缺失/指标超限/无槽位 | `worker_resource_limit_exceeded`；不超售 | gate/资源快照 |
| IMM-01 | 不可变 | UPDATE/DELETE admission/sub-PRD | 触发器拒绝；无更新/删除 API | SQL/服务层 |
| IDEM-01 | 同键同体 | 重复写渠道/准入/子 PRD | 回放原响应；只一行 | 两次响应/计数 |
| IDEM-02 | 同键异体 | 同键不同体 | 409 `idempotency_conflict`；零新增 | 响应/计数 |
| CON-01 | 并发恢复 | 精确 idempotency 唯一冲突 | 重鉴权；有行回放，无行重抛；不伪造成功 | 服务层/数据库 |
| REG-01 | 阶段 1 兼容 | 既有 tasks/transition/acquire_lease | 既有测试不退化；旧入口可绕过门禁已明示 | stage1_checks/pytest |
| REG-02 | 迁移动态断言 | 004/005 不同合入顺序 | 迁移数/最新版本按 `migrations/*.sql` 排序动态；001–003 存在且有序 | stage1_checks/pytest |

## 5. 依赖与阻塞

| 依赖 | 当前状态 | 阻塞处理 |
|---|---|---|
| S3-01 评审/准入 | `[待准入]` | Grok 只读复核 + 规划师准入；未准入不编码 |
| S2 004 / S3 005 合入顺序 | `[待裁决]` | S2 `004_xingbu_acceptance.sql` 尚未合入 `main`；S3 暂用 005；`Database.migrate` 按文件名排序；实现阶段把阶段 1 迁移计数/最新版本断言改为 `migrations/*.sql` 目录动态计算，仍断言 001–003 存在有序；合流前统一排序/重编号 |
| Worker 项目绑定 | `[需开发]` | 现有 Worker 无 project_id；门禁只以 `task.project_id ∈ _worker_project_ids` 判可见，严禁 `_check_worker_visible` 短路；不可见/不存在 200 `worker_unavailable`；完整池/绑定另立任务 |
| 渠道额度探测 | `[需开发]` | 只记录声明额度；unknown 不可用；供应商余额轮询后续 |
| 子 PRD 文件哈希核验 | `[需开发]` | 只登记声明值；不读文件系统；artifact 存储/校验后续 |
| 真实模型/CLI/Worker 执行 | `[暂不可行]` | 未授权付费/真实执行；S3 只做账本门禁 |
| HTTP/ASGI 测试环境 | `[待验证]` | 若被拒绝，记录 HTTP 未实测；服务层/静态测试优先 |
| 既有 `acquire_lease` 绕过门禁 | `[需开发]` | 完整执行器整合/旧入口收紧另立切片 |

### 5.1 PR 合并前门禁（不阻塞本地编码准入）

- S3 自身代码 PR 的合并前置条件与 S2 004/S3 005 排序 `[待裁决]`，需规划师/所有者裁决。
- 实现阶段将阶段 1 迁移计数/最新版本断言改为目录动态计算；不改 001–003 文件或校验和。
- 阶段 2 工程代码 PR 在产品刑部通过前不合并；纯文档 PR 另按 M1 门禁执行。

## 6. 证据与归档

- 本批证据：两份契约文档路径、`verify_stage0` 结果、`git diff --check` 结果；**无代码、无迁移、无测试**。
- S3 实施后计划归档：`docs/reports/stage2-s3-admission-dispatch/`（本批不创建）；每条 decision/sub-PRD 保存 JSON、原因/候选/哈希、任务/事件/审计 ID。
- 不写入 Token、Cookie、密钥、个人目录或内网地址；不把聊天摘要当证据。
- 独立复核：Grok 只读；产品刑部/真实执行器另行安排。

## 7. 明确不做

- 不写业务代码、不创建 `migrations/005_admission_dispatch.sql`、不改 001–003。
- 不新增角色枚举、不改五角色 RBAC、不修改 `TaskRevision/content_hash`。
- 不改既有 `POST /tasks`、`transition`、`acquire_lease` 契约与测试；旧入口仍可绕过 `dispatch-gate-check`。
- 不发起付费模型调用、不启动 Worker/CLI/API、不读文件系统、不接 GUI、不执行 Git/PR/合并。
- 不提交、不推送、不开 PR、不合并；本批只本地文档。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S3 编码前任务计划、S3-01~S3-08、测试矩阵与阻塞 | `[待准入]`；不编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：Worker 可见性/实例评估、waiting 独立谓词、门禁过期仍读当前、跨项目 403/404、005 动态迁移断言、409/200 分离 | 待第 2 轮复审 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S3-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | 额度/Worker 绑定/迁移排序待裁决 | 2026-11-23 |