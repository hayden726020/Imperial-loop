# 阶段 2 S4 子 PRD：受控 Git 交付、M1–M3 合并证据账本与内阁唯一回奏

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.2（S4-01 首轮复审 6 项返工；待第 2 轮复审） |
| 状态 | `[待准入]`；本批只写契约，不写业务代码、不创建迁移文件 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-007（主）、CORE-013（主）；CORE-001 / CORE-003 / CORE-008 / CORE-015（支撑） |
| 项目 ID | `<待账本创建>` |
| Task ID / TaskRevision | `<待账本创建>` |
| 当前人类主责 | 大肥龙规划师（无额度期间由副总管哈基米代理总管统筹；权限与边界不变） |
| 执行 Agent 身份 | 哦鲸鲸（S4-01 契约编写；本切片尚未编码） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `main` `d6a9187`；S2 `bcd8030`、S3 `e2aaa07` 均未合入 `main`；远端本轮未复核 |
| 创建 / 更新 | 2026-11-23 |

本子 PRD 只冻结 S4 的编码前契约；**不表示任何能力已实现或已通过**。S4 代码、迁移、接口与测试必须在 S4-01 经规划师/Grok 评审并取得准入后另行实施。

## 1. 目标与真实问题

- 用户问题：阶段 2 已有意图、刑部、准入与调度账本，但缺少受控 Git 交付记录、M1–M3 合并证据与内阁唯一对外回奏。此时容易把“本地提交”写成“已合并”、把“代码提交”写成“用户问题已解决”、让工部/刑部/Worker 越过内阁直接对外发言。
- 期望结果：在中央账本内建立 A-05/A-07/A-08 的编码前契约：不可变 `git_deliveries`、`merge_records`、`cabinet_reports`；M1/M2/M3 分级硬门禁；内阁唯一对外身份；状态一致性防虚报；通知幂等。
- 为什么现在做：CORE-007/CORE-013 是阶段 2 控制面最后两块核心拼图；缺少它们，阶段 2 工程 PR、合并与对外回奏无法形成可审计闭环。
- 本切片目标边界：只提供受控交付/合并/回奏的**账本控制面契约**；**不执行真实 Git/GitHub 写操作**，不直接合并远端、不推送、不改本地仓库；真实执行器留后续端到端集成切片。既有 `begin_merge` / `merge` 转换保持不变，仍可由 `supreme_governor`/`developer` 把 `task.merge_status` 置为 `merged` 并绕过 `merge_records`；本切片不收紧旧转换。
- 不做的后果：继续以聊天或本地 commit 冒充交付/合并/回奏，出现自审自合、M3 降级伪装、工部越权对外发言、重复通知或“提交即解决”。

## 2. 范围与非目标

### 2.1 本次范围

- 新增不可变 `git_deliveries`：绑定 task/current revision/attempt，记录 base/head SHA、分支、worktree 引用、变更文件、diff 摘要、PR 引用与提交者。
- 新增不可变 `merge_records`：绑定 delivery，记录 M1/M2/M3、目标分支、base/head/merge SHA、刑部引用/声明 verdict、CI 摘要、M3 批准引用与合并者。
- 新增不可变 `cabinet_reports`：内阁唯一对外回奏记录、报告类型、目标渠道、账本状态一致性校验、相关对象引用与通知幂等。
- 复用现有五角色与项目成员策略；不新增角色枚举；不执行真实 Git/通知发送。
- 严格跨项目 403/404、幂等与并发恢复、不可变触发器与动态迁移兼容。

### 2.2 明确非目标

- 不新增 `actor_type` / `project_role` 枚举；不改写既有五角色全局权限；不收窄既有 `transition` / `start_test` / `lease.acquire`。
- 不修改 `migrations/001_initial.sql`、`002_ledger_v01.sql`、`003_worker_leases_v02.sql`；只新增 `migrations/006_git_merge_cabinet.sql`（S2 占 004、S3 占 005，见 §4/§7）。
- 不修改 `TaskRevision` / `content_hash`；不修改阶段 1 既有 `POST /tasks` / `transition` / `acquire_lease` 契约。
- 不改既有 `begin_merge` / `merge` 转换；`supreme_governor`/`developer` 仍可把 `task.merge_status` 标为 `merged` 并绕过 `merge_records`。`cabinet` 的 `report_type="merged"` **只认当前 Revision 上的 `merge_records`，绝不认 `task.merge_status`**。
- 不执行真实 `git commit` / `git push` / `gh pr merge` / GitHub API 远写；不执行本地 Git 写命令；不直接推 `main`/`master`。
- 不发送真实群聊/用户通知；`cabinet_reports` 只登记回奏意图与幂等键，真实发送由后续 CORE-013 执行器接线。
- 不改 `control_plane/web`、GUI、`Plan/` 或 DS Bot 本体；不调用付费模型。
- 不把 `xingbu_review_ref` 声明值当作已核验真实刑部结果；S2 尚未合入 `main`，本切片只做格式/声明校验，合流后必须串联真实 `acceptance_reviews` 外键与状态强查。
- 不把 `changed_files`/`diff_summary`/`pr_url` 当作已核验的远端事实；真实 Git diff/PR 校验属后续执行器。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/models.py`：新增 `GitDelivery`、`MergeRecord`、`CabinetReport` 模型。
- `migrations/006_git_merge_cabinet.sql`：三张新表、约束、索引与不可变触发器；不改 001–003。
- `control_plane/cabinet.py`（或 `git_delivery.py`，实现时择一内聚模块）：交付/合并/回奏服务；`service.py` 最小接线复用 `_authorize`、`_idempotent`、`_audit`、`_task_event`。
- `control_plane/api.py` / `schemas.py`：新增端点与请求模型；既有端点不改。
- `tests/stage2_cabinet/`：独立测试目录，避免与 S1/S2/S3 测试合并冲突。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、测试员受限 | 新动作复用五角色 + 项目成员；任务级 404/403；单对象直查 404；拒绝写审计 |
| 账本与状态语义 | 唯一事实源、TaskRevision、当前版本、用户验收状态 | 三条写路径绑定 `task.current_revision_id`；旧 Revision 409 `stale_revision`；不写 Task/Revision 状态 |
| Git 与合并 | 独立 Worktree/分支、基线 SHA、M1–M3、保护合并 | 只记录声明证据；禁止 delivery 分支为 `main`/`master`；M3 强制 governor + approval_ref；不执行真实 Git |
| 独立验收 | 工部不得自批，刑部独立证据 | `merge_records` 必填刑部引用/verdict；S2 未合入前只声明校验，合流后强查 |
| 内阁唯一发言 | 仅内阁以 AI 身份正式对外；下级不直接对外 | `cabinet.report` 仅 `supreme_governor`/`agent_service`；工部/刑部/Worker 403 `cabinet_only_reporting` |
| 状态一致性 | 不得把提交/合并写成问题已解决 | `blocked` 需 blocked；`merged` 需当前 Revision 合并记录；`delivered` 还需 `acceptance_status=accepted` |
| 安全与隐私 | 不记录密钥、最小权限、审计 | 交付/合并/回奏文本与引用统一敏感模式扫描；422 不落原文；审计脱敏 |
| 资源硬限 | 不启动 Worker、不冲控制面 | 本切片只做账本校验；不启动实例/不执行外部命令 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 现有五角色与项目成员策略可复用 | `[实测]` `service.py` 五角色与 `PROJECT_ROLE_CAP` | 若需新角色，升 M3；本切片不新增枚举 |
| `Task` 六维状态与当前 Revision 可复用 | `[实测]` `TASK_TRANSITIONS`、`Task.current_revision_id/no`、`acceptance_status` | 不扩枚举；若状态语义不足另立 TaskRevision |
| 账本 SQLite/迁移机制 | `[实测]` `Database.migrate` 按文件名排序；001–003 校验和 | 006 暂定；无 004/005 时也按序执行 006；实现阶段动态迁移断言 |
| S2 刑部验收尚未合入 `main` | `[实测]` S2 本地提交 `bcd8030`；`main d6a9187` 无 `xingbu.py`/`acceptance_reviews` | `xingbu_review_ref` 只格式 + `xingbu_verdict` 声明；合流 S2 后改为真实 FK/状态强查 |
| S3 准入/调度尚未合入 `main` | `[实测]` S3 本地提交 `e2aaa07`；005 未合入 | S4 不依赖 S3 代码；只记录交付/合并/回奏；合流后按实际表排序 |
| 真实 Git/GitHub 执行器 | `[实测]` 本切片禁止执行 | `[需开发]` 后续端到端集成；不伪造真实合并 |
| 真实群聊/通知发送 | `[实测]` 当前无通知执行器 | `[需开发]` CORE-013 执行器；S4 只登记幂等回奏 |
| 前端 GUI | `[实测]` 只读消费状态 | 不修改 GUI；后续视图不得把本地记录当真实合并/已解决 |
| 阶段 2 产品刑部 | `[待验证]` | 不冒充产品验收；工程复核另行安排 |

## 5. 功能与流程

### 5.1 A-05 受控 Git 隔离交付（`git_deliveries`）

#### 5.1.1 请求与字段

`POST /api/v1/tasks/{task_id}/git-deliveries`

| 字段 | 约束 |
|---|---|
| `revision_id` | 必填；必须等于 `task.current_revision_id`，否则 409 `stale_revision` |
| `revision_no` | 必须等于当前 Revision 编号 |
| `attempt_id` | 必填；**不存在或存在但不属于当前任务 → 404 `not_found`（与对象不存在完全同形正文）**；属于当前任务但 Revision 不同 → 409 `attempt_mismatch`；属于当前 task+revision 但 `attempt.status != "succeeded"` → 409 `attempt_not_ready` |
| `base_sha` | 小写全长 40 位十六进制 `^[0-9a-f]{40}$` |
| `head_sha` | 同上；且 `head_sha != base_sha`，否则 422 `validation_error` |
| `branch_name` | 先 `strip()`；匹配 `^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$` 且拒绝首尾 `/`；交付分支 `lower(branch_name) in {"main","master"}` 在应用层直接返回 422 `protected_branch_forbidden`（不落 DB CHECK 500） |
| `worktree_ref` | 1–500；相对路径或脱敏标识；禁止绝对路径/盘符/反斜杠/`..`；禁止 `Users/`、`home/`、`.ssh`、`.aws`、`AppData`、`~` 等本机/私密特征；过凭据扫描；否则 422 `invalid_worktree_ref`/`secret_detected` |
| `changed_files` | 非空数组 1–200；每项 1–500 安全相对路径；禁止绝对路径/`..`；按 `/` 或 `\` 拆段后**任一段大小写不区分等于 `plan` 即拒绝**；过凭据扫描；否则 422 `invalid_changed_file`/`secret_detected` |
| `diff_summary` | NFKC + 去首尾 + 折叠空白后 8–2000；不得整串等于空泛词表；过凭据扫描；否则 422 `evidence_insufficient`/`secret_detected` |
| `pr_number` | 可选正整数 >0；否则 422 `validation_error` |
| `pr_url` | 可选 `https://` URL（无 userinfo/凭据）；过凭据扫描；否则 422 `invalid_pr_url`/`secret_detected` |

- `submitted_by` 严格取自认证 Token；请求体不得覆盖。
- **统一摘要空泛词表**（`diff_summary`/`ci_check_summary`/`summary` 均适用）：NFKC + 去首尾 + 折叠空白后长度 `>= 8`，且整串（忽略大小写）不得等于 `ok`/`pass`/`passed`/`done`/`fixed`/`lgtm`/`success`/`通过`/`已通过`/`已测试`/`已修复`/`没问题`/`应该通过`/`看起来正确`，否则 422 `evidence_insufficient`。
- **凭据扫描强制覆盖**：`worktree_ref`、`changed_files`、`diff_summary`、`pr_url`、`target_branch`、`ci_check_summary`、`m3_approval_ref`、`summary`、`related_object_refs`；命中一律 422 `secret_detected`，不落原文，审计仅记录字段名/模式名/次数。
- **`Plan/` 路径**：按 `/` 或 `\` 拆段后任一段大小写不区分等于 `plan` 即 422 拒绝（覆盖 `Plan/` 下 DOCX 与任何大小写变体）。
- `delivery_sha256` 由服务端对业务字段规范化计算。
- 写操作 `git.delivery.create` 允许 `supreme_governor`、`developer`、`agent_service`，且非 supreme 必须是项目成员；`tester` / `worker_service` 403 `forbidden`（不降级为其他码）。
- 交付记录不可变：无更新/删除 API；`BEFORE UPDATE`/`BEFORE DELETE` 触发器拒绝。
- 不校验 `changed_files`/`diff_summary`/`pr_url` 与真实远端一致；只做结构、路径、脱敏与声明记录。`[需开发]` 真实 Git 校验。

#### 5.1.2 交付响应与幂等

- 返回完整 delivery（含 `delivery_id`、`submitted_by`、`delivery_sha256`、`created_at`）。
- 幂等 scope：`git.delivery:<project_id>:<actor_id>:<task_id>`；同键同体回放；异体 409 `idempotency_conflict`。
- 事务：delivery + TaskEvent `git.delivery.recorded` + AuditEvent + IdempotencyKey 同一事务。
- 同 task+revision+attempt 可在不同幂等键下多次登记？为避免伪造历史，本切片**允许**追加新交付记录但必须新幂等键；同一 delivery 不存在更新。唯一性只由幂等键约束；不覆盖旧记录。
- 不改 Task 状态；交付不是合并、不是验收、不是用户交付。

### 5.2 A-07 受控合并分级与证据（`merge_records`）

#### 5.2.1 请求与绑定

`POST /api/v1/tasks/{task_id}/merge-records`

- 绑定 `task_id + 当前 revision_id + delivery_id`；**Delivery 不存在或存在但不属于当前任务 → 404 `not_found`（完全同形正文）**；属于当前任务但 Revision 不同 → 409 `delivery_mismatch`。
- 当前 revision 过期 409 `stale_revision`。
- `expected_base_sha` 必须等于 delivery.base_sha，否则 409 `base_sha_mismatch`。
- `head_sha` 必须等于 delivery.head_sha，否则 409 `head_sha_mismatch`。
- `merge_sha` 必须 40 位小写且 `!= expected_base_sha`。
- `target_branch` 先 `strip()`；匹配 `^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$` 且拒绝首尾 `/`；可为 `main`/`master`（合并目标与交付分支保护不同）；过凭据扫描；否则 422 `validation_error`/`secret_detected`。
- `merge_level` 仅 `M1`/`M2`/`M3`。
- `xingbu_review_ref` 必填，统一采用 S2 实现前缀 `ACR-`：
  `^ACR-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`。
  不符合格式 → 422 `validation_error`；格式正确但 `xingbu_verdict != "passed"` → 409 `xingbu_not_passed`。S2 未合入 `main` 前只校验格式与声明；合流 S2 后必须串联真实 `acceptance_reviews` 外键/状态强查，拒绝 `XBR-`/`REVW-` 伪前缀（避免口径漂移）。
- `ci_check_summary` NFKC + 去首尾 + 折叠空白后 8–2000；不得整串等于空泛词表；过凭据扫描；否则 422 `evidence_insufficient`/`secret_detected`。
- `m3_approval_ref`：M3 必填且非空；M1/M2 必须为 `null`（禁止降级伪装或夹带）；过凭据扫描。
- `merged_by` 取自 Token；不得等于 `delivery.submitted_by`，否则 403 `self_merge_forbidden`，写审计、零合并记录。

#### 5.2.2 分级与角色硬门禁

| merge_level | 允许 actor_type | 额外硬门禁 |
|---|---|---|
| M1 | `supreme_governor`、`agent_service`（项目成员） | `m3_approval_ref` 必须为空 |
| M2 | 同上 | `m3_approval_ref` 必须为空 |
| M3 | **仅 `supreme_governor`**（沿用既有免项目成员规则） | 非 supreme 在任务存在性检查后、普通角色拒绝前直接 403 `m3_requires_governor`；`m3_approval_ref` 非空；不得伪装为 M1/M2 |

- `developer`/`tester`/`worker_service` 的 M1/M2 一律 403 `forbidden`（工部不得自合；测试员/Worker 不具合并登记权）。
- M3 的检查顺序固定：先确认 Task 存在（404），再检查调用者是否 `supreme_governor`；非 supreme 直接 403 `m3_requires_governor` 并写审计，不进入普通角色/项目成员拒绝分支。M3 沿用既有 `supreme_governor` 免项目成员规则。
- M3 的“批准引用”是账本声明；真实所有者批准/远端保护由后续执行器核验。
- 同一 `(task_id, revision_id, delivery_id)` 只允许一条合并记录（唯一约束）；重复写入不同键 409 `duplicate_merge_record`；同键同体回放；同键异体 409 `idempotency_conflict`。
- 不可变：无更新/删除 API；触发器拒绝。
- 合并记录不改 Task 状态；真实合并执行/`merge_status` 转移不在本切片。
- **旧转换绕过边界**：既有 `begin_merge` / `merge` 转换保持不变，仍可由 `supreme_governor`/`developer` 把 `task.merge_status` 标为 `merged` 并绕过 `merge_records`；本切片不收紧该旧路径，只提供独立的账本合并证据记录。

### 5.3 A-08 内阁唯一对外正式回奏（`cabinet_reports`）

#### 5.3.1 唯一对外发言

`POST /api/v1/tasks/{task_id}/cabinet-reports`

- 动作 `cabinet.report.create` 仅允许 `supreme_governor`、`agent_service`，且非 supreme 必须是项目成员。
- `developer`（工部）、`tester`（刑部）、`worker_service`（兵部/Worker）以自身身份提交一律 **403 `cabinet_only_reporting`**，写审计，不产生回奏记录。
- `reported_by` 严格取自 Token；请求体不得覆盖。
- 本切片只登记回奏与幂等键，不发送真实群消息；真实发送由 CORE-013 执行器按幂等键投递，失败可重试且不得重复。

#### 5.3.2 字段与状态一致性

| 字段 | 约束 |
|---|---|
| `report_type` | `progress` / `blocked` / `merged` / `delivered` |
| `target_channel` | `group_chat` / `direct_user` |
| `summary` | 统一摘要规则：NFKC + 去首尾 + 折叠空白后 8–4000；不得整串等于空泛词表；过凭据扫描 |
| `related_object_refs` | 非空数组；白名单对象引用：`{"object_type":"task|revision|delivery|merge","object_id":"..."}`；必须含当前 task/revision；delivery/merge 必须归属当前 task/revision；过凭据扫描；否则 422 `invalid_related_ref`/`secret_detected` |
| `revision_id` / `revision_no` | 必须当前 Revision；旧 409 `stale_revision` |

状态一致性（服务端只读校验，不改 Task）：

- `report_type=progress`：无额外状态前置。
- `report_type=blocked`：必须 `task.lifecycle_status == "blocked"`，否则 409 `status_mismatch`。
- `report_type=merged`：必须存在绑定当前 `task.current_revision_id` 的有效 `merge_records` 记录，否则 409 `status_mismatch`；**只认 `merge_records`，绝不认 `task.merge_status`**，不得以 delivery/代码提交/旧 `begin_merge`/`merge` 转换冒充合并。
- `report_type=delivered`：必须同时存在当前 Revision 的 `merge_records`，且 `task.acceptance_status == "accepted"`；否则 409 `status_mismatch`。**本切片精确采用 `acceptance_status` 作为交付判据，不采用 `lifecycle_status` 替代**；不得把代码提交/合并写成用户问题已解决。
- `report_type`/`target_channel` 非法 422 `validation_error`。

#### 5.3.3 幂等与不可变

- 幂等 scope：`cabinet.report:<project_id>:<actor_id>:<task_id>`；同键同体回放；异体 409 `idempotency_conflict`。
- `report_sha256` 对业务字段规范化计算；回奏记录不可变（无更新/删除 API + 触发器）。
- 同一任务可多次 progress 回奏（新键），但 blocked/merged/delivered 每次也追加新记录；通知去重由幂等键保证。
- 事务：cabinet report + TaskEvent `cabinet.report.recorded` + AuditEvent + IdempotencyKey 同一事务；不发送网络请求。

### 5.4 API 汇总与跨项目边界

| 端点 | 方法 | 动作 | 幂等 |
|---|---|---|---|
| `/api/v1/tasks/{task_id}/git-deliveries` | POST/GET | `git.delivery.create/read` | POST 必填 |
| `/api/v1/git-deliveries/{delivery_id}` | GET | `git.delivery.read` | 只读 |
| `/api/v1/tasks/{task_id}/merge-records` | POST/GET | `merge.record.create/read` | POST 必填 |
| `/api/v1/merge-records/{merge_id}` | GET | `merge.record.read` | 只读 |
| `/api/v1/tasks/{task_id}/cabinet-reports` | POST/GET | `cabinet.report.create/read` | POST 必填 |
| `/api/v1/cabinet-reports/{report_id}` | GET | `cabinet.report.read` | 只读 |

- **任务级**接口：任务不存在 404 `not_found`；存在但跨项目/无权限 403 `forbidden`。
- **单对象直查**（delivery/merge/report 按 ID）：不存在与跨项目统一 404 `not_found`。
- 列表按 `created_at DESC, id DESC`；limit/offset 默认 50/0，范围 1–200/>=0。
- 请求体 `extra="forbid"`；禁止客户端传 `submitted_by`/`merged_by`/`reported_by`/`created_at`/`id`/`*_sha256`/`decision` 等派生字段。

### 5.5 角色、幂等与并发恢复

| 动作 | 允许 actor_type | 项目成员 | 说明 |
|---|---|---|---|
| `git.delivery.create` | `supreme_governor`、`developer`、`agent_service` | 非 supreme 必须项目成员 | tester/worker 403 |
| `git.delivery.read` | 五角色 | 非 supreme 必须项目成员 | 任务级 403/404；对象直查 404 |
| `merge.record.create` M1/M2 | `supreme_governor`、`agent_service` | 非 supreme 必须项目成员 | developer/tester/worker 403 |
| `merge.record.create` M3 | 仅 `supreme_governor` | 沿用既有免项目成员规则 | 非 supreme 在任务存在性检查后、普通角色拒绝前 403 `m3_requires_governor` |
| `merge.record.read` | 五角色 | 非 supreme 必须项目成员 | 任务级 403/404；对象直查 404 |
| `cabinet.report.create` | `supreme_governor`、`agent_service` | 非 supreme 必须项目成员 | 工部/刑部/Worker 403 `cabinet_only_reporting` |
| `cabinet.report.read` | 五角色 | 非 supreme 必须项目成员 | 任务级 403/404；对象直查 404 |

- 不新增角色/枚举；`PROJECT_ROLE_CAP` 不变。
- 写路径顺序：认证 → Task/项目授权 → 请求规范哈希/幂等查重 → 业务校验 → 事务写记录/事件/审计/幂等键。
- 并发恢复仅当 `isinstance(exc.orig, sqlite3.IntegrityError)` 且原生消息精确为 `UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key`；新会话重鉴权并按同 scope 读幂等行；行存在且哈希一致回放，行不存在原样重抛 `IntegrityError`，哈希不一致 409。
- 其他唯一约束：
  - `merge_records(task_id, revision_id, delivery_id)` 重复 → 409 `duplicate_merge_record`（不回放任何伪造成功）。
  - 其他无关完整性错误原样抛出。

### 5.6 不可变与证据哈希

- 三张表均只追加；无更新/删除 API；`BEFORE UPDATE`/`BEFORE DELETE` 触发器 `RAISE(ABORT)`。
- `delivery_sha256`：对 project/task/revision/attempt/base/head/branch/worktree/changed_files/diff_summary/pr_number/pr_url/submitted_by 规范化 JSON 计算；不含 `id`/`created_at`/`idempotency_key`。
- `merge_sha256`：对 project/task/revision/delivery/level/target/base/head/merge/review_ref/verdict/ci/m3_approval/merged_by 计算；不含 id/time/key。
- `report_sha256`：对 project/task/revision/type/channel/summary/refs/reported_by 计算；不含 id/time/key。
- 不修改既有 `AuditEvent`/`TaskEvent`/`Task`/`TaskRevision`。

### 5.7 计划迁移 `migrations/006_git_merge_cabinet.sql`

以下仅为契约 DDL，**本批不创建文件**。编号 006 为暂定；S2 004、S3 005 未合入 `main`，`Database.migrate` 按文件名排序，无 004/005 时也会直接执行 006；合流前必须统一排序/重编号，绝不改 001–003 原文件与校验和。

本分支基于 `d6a9187`，尚无 S3 的动态迁移断言。实现阶段必须同步修改四处：`scripts/stage1_checks.py`（现断言 `migrations == 3`）、`tests/stage1/test_restart.py`（同）、`tests/stage1/test_migrations.py`（现断言完整三元组）、`tests/stage1_worker/test_worker_service.py`（现断言 `schema_version == "003_worker_leases_v02"`）。四处全部改为按 `migrations/*.sql` 目录实际排序计算条数和最后文件名，并继续显式断言 `001_initial`、`002_ledger_v01`、`003_worker_leases_v02` 存在且顺序不变；绝不改 001–003 原文件与校验和。

```sql
CREATE TABLE git_deliveries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    attempt_id TEXT NOT NULL REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    worktree_ref TEXT NOT NULL,
    changed_files_json TEXT NOT NULL,
    diff_summary TEXT NOT NULL,
    pr_number INTEGER,
    pr_url TEXT,
    submitted_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    delivery_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (length(base_sha) = 40 AND base_sha = lower(base_sha)),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (head_sha != base_sha),
    CHECK (lower(branch_name) NOT IN ('main', 'master')),
    CHECK (pr_number IS NULL OR pr_number > 0),
    CHECK (length(delivery_sha256) = 64 AND delivery_sha256 = lower(delivery_sha256)),
    UNIQUE (project_id, submitted_by, task_id, idempotency_key)
);
CREATE INDEX idx_git_deliveries_task ON git_deliveries(task_id, revision_id, created_at);
CREATE INDEX idx_git_deliveries_project ON git_deliveries(project_id, created_at);

CREATE TABLE merge_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    merge_level TEXT NOT NULL,
    target_branch TEXT NOT NULL,
    expected_base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    merge_sha TEXT NOT NULL,
    xingbu_review_ref TEXT NOT NULL,
    xingbu_verdict TEXT NOT NULL,
    ci_check_summary TEXT NOT NULL,
    m3_approval_ref TEXT,
    merged_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    merge_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (merge_level IN ('M1', 'M2', 'M3')),
    CHECK (length(expected_base_sha) = 40 AND expected_base_sha = lower(expected_base_sha)),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (length(merge_sha) = 40 AND merge_sha = lower(merge_sha)),
    CHECK (merge_sha != expected_base_sha),
    CHECK (xingbu_verdict = 'passed'),
    CHECK (
        (merge_level = 'M3' AND m3_approval_ref IS NOT NULL AND length(trim(m3_approval_ref)) > 0)
        OR (merge_level != 'M3' AND m3_approval_ref IS NULL)
    ),
    CHECK (length(merge_sha256) = 64 AND merge_sha256 = lower(merge_sha256)),
    UNIQUE (task_id, revision_id, delivery_id),
    UNIQUE (project_id, merged_by, task_id, idempotency_key)
);
CREATE INDEX idx_merge_records_task ON merge_records(task_id, revision_id, created_at);
CREATE INDEX idx_merge_records_project ON merge_records(project_id, created_at);

CREATE TABLE cabinet_reports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    report_type TEXT NOT NULL,
    target_channel TEXT NOT NULL,
    summary TEXT NOT NULL,
    related_object_refs_json TEXT NOT NULL,
    reported_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    report_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (report_type IN ('progress', 'blocked', 'merged', 'delivered')),
    CHECK (target_channel IN ('group_chat', 'direct_user')),
    CHECK (length(report_sha256) = 64 AND report_sha256 = lower(report_sha256)),
    UNIQUE (project_id, reported_by, task_id, idempotency_key)
);
CREATE INDEX idx_cabinet_reports_task ON cabinet_reports(task_id, revision_id, created_at);
CREATE INDEX idx_cabinet_reports_project ON cabinet_reports(project_id, created_at);

CREATE TRIGGER trg_git_deliveries_no_update
BEFORE UPDATE ON git_deliveries
BEGIN SELECT RAISE(ABORT, 'git_deliveries is append-only'); END;
CREATE TRIGGER trg_git_deliveries_no_delete
BEFORE DELETE ON git_deliveries
BEGIN SELECT RAISE(ABORT, 'git_deliveries is append-only'); END;
CREATE TRIGGER trg_merge_records_no_update
BEFORE UPDATE ON merge_records
BEGIN SELECT RAISE(ABORT, 'merge_records is append-only'); END;
CREATE TRIGGER trg_merge_records_no_delete
BEFORE DELETE ON merge_records
BEGIN SELECT RAISE(ABORT, 'merge_records is append-only'); END;
CREATE TRIGGER trg_cabinet_reports_no_update
BEFORE UPDATE ON cabinet_reports
BEGIN SELECT RAISE(ABORT, 'cabinet_reports is append-only'); END;
CREATE TRIGGER trg_cabinet_reports_no_delete
BEFORE DELETE ON cabinet_reports
BEGIN SELECT RAISE(ABORT, 'cabinet_reports is append-only'); END;
```

- 不修改 001–003、`Task`、`TaskRevision`、`TaskEvent`、`AuditEvent`。
- 外键 `ON DELETE RESTRICT` 保留证据；SQLite 外键由 Database 开启。

### 5.8 错误码与 HTTP 状态

| HTTP | code | 触发 |
|---|---|---|
| 401 | `unauthorized` | 无有效 Token |
| 403 | `forbidden` | 角色/项目不满足；写 `auth.forbidden` |
| 403 | `self_merge_forbidden` | `merged_by == delivery.submitted_by` |
| 403 | `m3_requires_governor` | 非 supreme 提交 M3 |
| 403 | `cabinet_only_reporting` | 工部/刑部/Worker 提交正式回奏 |
| 404 | `not_found` | Task/Revision 不存在；**Attempt/Delivery 不存在或存在但不属当前任务（同形正文）**；单对象跨项目 |
| 409 | `stale_revision` | 旧 Revision / revision_no 不匹配 |
| 409 | `attempt_mismatch` | Attempt 属当前任务但 Revision 不同 |
| 409 | `attempt_not_ready` | Attempt 属当前 task+revision 但状态非 `succeeded` |
| 409 | `delivery_mismatch` | Delivery 属当前任务但 Revision 不同 |
| 409 | `base_sha_mismatch` / `head_sha_mismatch` | merge 的 base/head 与 delivery 不一致 |
| 409 | `duplicate_merge_record` | 同 task/revision/delivery 已有合并记录 |
| 409 | `idempotency_conflict` | 同键异体 |
| 409 | `status_mismatch` | blocked/merged/delivered 与账本状态不符 |
| 422 | `validation_error` | 字段缺失/类型/额外字段/非法枚举；含 `xingbu_review_ref` 格式非法 |
| 422 | `protected_branch_forbidden` | delivery 分支为 main/master（应用层判定） |
| 422 | `invalid_worktree_ref` / `invalid_changed_file` / `invalid_pr_url` | 路径/文件/PR URL 非法 |
| 422 | `evidence_insufficient` | 摘要/CI/回奏摘要空泛或过短 |
| 422 | `invalid_related_ref` | 回奏对象引用不在白名单/跨对象 |
| 422 | `secret_detected` | 上述强制字段命中敏感模式；不落原文 |
| 409 | `xingbu_not_passed` | `ACR-` 格式正确但 verdict 非 passed |
| 500 | `internal_error` | 未预期错误 |

- 任务级接口任务不存在 404、存在跨项目/无权 403；单对象直查不存在/跨项目 404。
- 所有业务拒绝不返回项目/任务数据；写审计脱敏。

## 6. 验收标准

### 6.1 功能验收

- [ ] A-05：合法 delivery 记录绑定 task/current revision/succeeded attempt；base/head 40 位且不同；分支非 main/master；worktree/changed_files/diff 通过路径与脱敏校验；不可变。
- [ ] A-07：合法 M1/M2/M3 合并记录绑定 delivery；base/head/merge SHA 与 delivery 一致；M3 仅 supreme 且 approval_ref 非空；自审自合 403；同 delivery 重复 409；不可变。
- [ ] A-08：仅 supreme/agent_service 可回奏；工部/刑部/Worker 403 cabinet_only_reporting；blocked/merged/delivered 状态一致；回奏不可变、通知幂等。
- [ ] 任务级 403/404、单对象 404；幂等/并发恢复精确；阶段 1 契约不退化。
- [ ] 006 迁移与 001–003 兼容；实现阶段动态迁移断言；测试目录独立。

### 6.2 负向验收

- [ ] NEG-01：无权限/越权角色被拒并留痕；工部自合 403、工部对外 403。
- [ ] NEG-02：跨项目任务级 403、单对象 404，不泄露。
- [ ] NEG-05：旧 Revision 409，零写入。
- [ ] NEG-08：未合并/未验收却报告 merged/delivered → 409 status_mismatch；M3 降级伪装拒绝。
- [ ] NEG-09：交付/合并/回奏文本含凭据 422 secret_detected，不落原文。
- [ ] M3 非 supreme 403 m3_requires_governor；M3 无 approval_ref 422；M1/M2 携带 approval_ref 422。
- [ ] 不可变触发器拒绝 UPDATE/DELETE；同键同体回放、异体 409、缺失幂等行重抛。
- [ ] delivery 分支 main/master 422；worktree/changed_files 绝对路径/`..`/`Plan/`/DOCX 拒绝；head==base 拒绝。

### 6.3 工程证据标准

必须形成链路（S4 实现后）：

```text
Task → TaskRevision → ExecutionAttempt
→ git_deliveries（base/head/branch/worktree/changed_files/diff）
→ merge_records（M1/M2/M3 + xingbu ref + ci）
→ cabinet_reports（report_type/refs/state consistency）
→ 后续真实 Git/通知执行器（不在本切片）
```

- 测试命令：`python -B -m pytest tests/stage2_cabinet -q`、`python scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -m unittest discover -s tests -v`、`ruff`、`py_compile`、`git diff --check`。
- 证据路径（计划）：`docs/reports/stage2-s4-git-merge-cabinet/`；本批不创建。
- 审查：Grok 独立工程复核；产品刑部/真实 Git/通知执行器不在本切片。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| S2 004/S3 005/S4 006 合入顺序 | 迁移编号/顺序冲突 | 规划师/千巡 | 合流前统一排序/重编号；实现阶段将 `scripts/stage1_checks.py`、`tests/stage1/test_restart.py`、`tests/stage1/test_migrations.py`、`tests/stage1_worker/test_worker_service.py` 的迁移计数/最新版本断言改为 `migrations/*.sql` 目录动态计算，仍断言 001–003 存在且有序；不改 001–003 |
| S2 未合入，`xingbu_review_ref` 只声明 | 可能伪报刑部通过 | 开发/复核 | `[需开发]` 合流 S2 后串联 `acceptance_reviews` FK/状态强查；S4 不宣称已核验 |
| 真实 Git/GitHub/PR/合并未执行 | delivery/merge 只是账本声明 | 规划/所有者 | `[需开发]` 端到端执行器；S4 不宣称真实合并 |
| 真实群聊/通知发送未实现 | cabinet report 只是幂等意图 | 开发/规划 | `[需开发]` CORE-013 通知执行器；S4 不宣称已送达 |
| `changed_files`/diff/PR 仅声明 | 可能与真实变更不一致 | 开发/复核 | `[需开发]` 后续 Git diff/PR 校验；S4 只校验结构与脱敏 |
| `agent_service` 同时出现在合并/回奏角色 | 角色语义需组织确认 | 所有者/治理 | 沿用现有五角色；不新增枚举；如需拆分升 M3 |
| M3 approval_ref 仅非空声明 | 可能绕过真实所有者批准 | 所有者 | `[需开发]` 后续核验；S4 记录声明并审计 |
| SQLite 单写者并发 | 高并发写冲突 | 开发/复核 | 事务/唯一键/CAS/幂等；跨物理机另阶段 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份 S4 契约文档；无业务代码、无迁移文件 |
| 测试与结果 | 未编写、未执行 S4 测试；S4-01 仅契约 |
| 合并链接 / SHA | 无；未提交、未推送、未开 PR |
| 未完成项 | 006 迁移、模型、服务、API、测试、Grok 复核、真实 Git/通知执行器 |
| 阻塞原因 | S4-01 待准入；S2/S3 未合入；真实 Git/通知/刑部强查为后续缺口 |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S4 编码前契约（受控交付、M1–M3、内阁回奏） | `[待准入]`；不写代码/迁移 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：旧合并转换绕过边界、Attempt/Delivery 404 vs 409 同形、M3 免成员与非 supreme 顺序、ACR 格式/verdict 分离、分支/空泛词/凭据/Plan 精确规则、四处动态迁移断言 | 待第 2 轮复审 |

## 10. 准入检查（编码前）

- [ ] 能追溯到有效 CORE-007/CORE-013 与正式变更
- [ ] Master PRD 版本正确，未使用过期基线
- [ ] 权限、项目隔离、M3/内阁身份边界已确认
- [ ] 非目标明确，未自行扩大产品范围
- [ ] 正常、失败、异常路径均有可执行验收
- [ ] 工程证据链可采集
- [ ] 与生效 Master PRD 无硬约束冲突；如有冲突已提交裁决

### 10.1 PR 合并前门禁（不阻塞本地编码准入）

- [ ] S2 004/S3 005/S4 006 合入顺序与自身 PR 合并前置已由规划师/所有者裁决。
- [ ] 阶段 2 工程代码 PR 在产品刑部通过前不合并；纯文档 PR 另按 M1 门禁执行。

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S4-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | M3/内阁/迁移排序待裁决 | 2026-11-23 |