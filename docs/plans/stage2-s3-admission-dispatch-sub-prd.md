# 阶段 2 S3 子 PRD：户部难度准入、合法额度台账、工部子 PRD 准入与兵部调度前置门禁

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.2（S3-01 首轮复审 6 项返工；待第 2 轮复审） |
| 状态 | `[待准入]`；本批只写契约，不写业务代码、不创建迁移文件 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-004 / CORE-006 / CORE-014（主）；CORE-001 / CORE-003 / CORE-005 / CORE-015（支撑） |
| 项目 ID | `<待账本创建>` |
| Task ID / TaskRevision | `<待账本创建>` |
| 当前人类主责 | 大肥龙规划师（无额度期间由副总管哈基米代理总管统筹；权限与边界不变） |
| 执行 Agent 身份 | 哦鲸鲸（S3-01 契约编写；本切片尚未编码） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `main` `d6a9187`；远端状态本轮未复核 |
| 创建 / 更新 | 2026-11-23 |

本子 PRD 只冻结 S3 的编码前契约；**不表示任何能力已实现或已通过**。S3 代码、迁移、接口与测试必须在 S3-01 经规划师/Grok 评审并取得准入后另行实施。

## 1. 目标与真实问题

- 用户问题：当前账本能立案、租约与刑部验收，但没有可审计的户部难度准入、合法执行渠道/额度台账、工部结构化子 PRD 准入与兵部调度前置判定；容易把未知额度当无限、把低档渠道越级派单、在无可用 Worker 时中央偷跑。
- 期望结果：在中央账本内建立最小可验证的准入与调度门禁——项目级渠道台账、D1–D4 难度准入、不可变准入/子 PRD 记录、固定顺序非短路的 `dispatch-gate-check`；所有判定可由账本与审计复现。
- 为什么现在做：S3 是阶段 2 MVP-A/C 的前置能力；没有它，S1/S2 只能本地工程闭环，不能合法进入“准入→调度→执行”。
- 本切片目标边界：只提供账本侧准入与调度前置判定；**不修改**阶段 1 既有 `POST /tasks`、`transition`、`acquire_lease` 契约。既有 `acquire_lease` 仍可绕过 `dispatch-gate-check`；完整执行器整合与旧入口收紧留待后续执行器/兵部切片。
- 不做的后果：继续以人工口头判断替代户部/兵部，出现在额度未知/耗尽、渠道未批准或 Worker 离线时偷跑；阶段 2 MVP-A/C 无法形成可审计证据。

## 2. 范围与非目标

### 2.1 本次范围

- 新增项目级 `execution_channels` 台账：渠道类型、许可模式、模型档位、额度状态、所有者批准、启停与更新时间。
- 新增不可变 `admission_decisions`：按当前 TaskRevision 固化 D1–D4 难度准入结果、候选集合、选择渠道与理由码。
- 新增不可变 `sub_prd_admissions`：登记工部结构化子 PRD 的 CORE、目标、非目标、继承约束、验收条件、文档路径与声明哈希。
- 新增 `dispatch-gate-check`：按 Revision、任务状态、准入、子 PRD、Worker、租约冲突固定顺序收集全部拒绝原因。
- 复用现有五角色与项目成员策略；**不新增角色枚举**。
- 只做账本与静态校验；不调用真实模型、不启动 Worker、不执行 CLI/API、不产生费用。

### 2.2 明确非目标

- 不新增 `actor_type` / `project_role` 枚举；不改写既有五角色 RBAC 全局权限；不收窄既有 `transition` / `start_test` / `lease.acquire` 角色表。
- 不修改 `migrations/001_initial.sql`、`002_ledger_v01.sql`、`003_worker_leases_v02.sql`；只新增 `migrations/005_admission_dispatch.sql`（S2 计划占用 004，见 §4/§7）。
- 不修改 `TaskRevision` 或 `content_hash`；准入/子 PRD 记录携带自己的快照与哈希。
- 不修改阶段 1 既有 `POST /tasks`、`transition`、`acquire_lease` 契约与测试；旧入口仍可绕过 `dispatch-gate-check`，完整执行器整合与旧入口收紧不在本切片。
- 不发起任何付费模型调用、订阅试用、API 计费调用；不读取或存储任何明文密钥/Token/Cookie；不改 DS Bot 本体、`control_plane/web` 或 GUI。
- 不做真实 Worker 启动、远程 Git/PR/合并、模型探测、额度自动轮询或供应商余额查询；渠道额度由授权入口手工/外部账本更新。
- 不把子 PRD 文档文件的“声明哈希”当作已核验内容；S3 不读取文件系统，实际文件哈希校验属后续证据存储切片。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/models.py`：新增 `ExecutionChannel`、`AdmissionDecision`、`SubPrdAdmission` 模型；不改既有模型字段。
- `migrations/005_admission_dispatch.sql`：三张新表、约束、索引与不可变触发器；不改 001–003。
- `control_plane/service.py` / 新模块 `control_plane/admission.py`：渠道台账、准入决策、子 PRD 登记、调度门禁；最小接线复用 `_authorize`、`_idempotent`、`_audit`、`_task_event`。
- `control_plane/api.py` / `schemas.py`：新增端点与请求模型；既有端点不改。
- `tests/stage2_admission/`：S3 独立测试目录，避免与 S1 `tests/stage2/`、S2 `tests/stage2_xingbu/` 合并冲突。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、测试员受限 | 新动作复用五角色 + 项目成员；**任务级接口**任务不存在 404、存在但跨项目/无权 403；**项目渠道列表**项目不存在/非成员/无读 404；**单对象直查**不存在/跨项目 404；拒绝写审计 |
| 账本与状态语义 | 唯一事实源、TaskRevision、版本前置、旧租约失效 | 三条写路径都绑定 `task.current_revision_id`；旧 Revision 409 `stale_revision`；不改 Task 状态 |
| Git 与合并 | 独立 Worktree/分支、基线 SHA、M1–M3 | 本切片不写 Git；契约按 M2；越界项升 M3 |
| 独立验收 | 工部不得自批，刑部独立证据 | 本切片不替代刑部；子 PRD 记录只作编码前准入，不冒充验收 |
| 模型与额度 | D1–D4 准入、账号授权、未知额度不当无限 | 渠道项目绑定；`unknown`/`exhausted`/未批准/禁用一律不可用；不调用模型 |
| GUI / 视觉 | 御金×石墨黑、状态语义独立于品牌色 | 不改 GUI；为后续视图提供稳定字段/状态 |
| 安全与隐私 | 不记录长期密钥、最小权限、审计 | 渠道/准入/子 PRD 文本字段统一敏感模式扫描；命中 422 且不落原文；审计脱敏 |
| 资源硬限 | CPU/RAM/磁盘/并发上限、可暂停共享 | 门禁只读评估 Worker 心跳/上限/槽位；不启动实例、不超售、不中央偷跑 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 现有五角色与项目成员策略可复用 | `[实测]` `service.py`：`SUPREME`/`DEVELOPER`/`TESTER`/`AGENT`/`WORKER`；`PROJECT_ROLE_CAP` 映射 project_lead/developer→developer、tester→tester | 若必须新增角色，升 M3 并另立任务；本切片不自行改 RBAC |
| 现有 Task 六维状态与当前 Revision 可复用 | `[实测]` `TASK_TRANSITIONS`；`Task.current_revision_id/no` | 若需扩状态，先正式 TaskRevision；本切片不改枚举 |
| 租约单写与 Worker 心跳口径可复用 | `[实测]` `acquire_lease` 单 active 租约、`_sweep` 按 `offline_seconds` 离线、实例状态包含 online/paused/resource_exceeded | 门禁按同一口径评估；完整执行器整合不在本切片 |
| Worker 项目绑定 | `[实测]` Worker 无 `project_id`；项目可见性来自既有租约历史（`_worker_project_ids`） | 门禁**只**以 `task.project_id ∈ _worker_project_ids(worker.id)` 判可见；指定不存在/无本项目租约历史一律 200 `worker_unavailable`；从未有本项目租约历史的 Worker 本切片不可见，首次租约仍走旧 `acquire_lease`；完整 Worker 池/绑定 `[需开发]` |
| S2 占用 004 迁移 | `[实测]` S2 本地提交 `bcd8030`；004 尚未合入 `main` | S3 暂用 `005_admission_dispatch.sql`；**`Database.migrate` 按文件名排序，无 004 时也会直接执行 005**；合流前统一排序/重编号，不破坏 001–003 |
| 测试目录隔离 | `[实测]` S1 `tests/stage2/`、S2 `tests/stage2_xingbu/` 均在不同分支 | S3 使用 `tests/stage2_admission/`，避免合并冲突 |
| 渠道额度人工维护 | `[实测]` 当前无供应商余额探测 | 只记录所有者/外部账本声明的额度；自动轮询 `[需开发]`；未知额度一律不可用 |
| 子 PRD 文件内容核验 | `[实测]` 当前无 artifact 存储 | 只校验路径/哈希格式并记录声明值；实际内容校验 `[需开发]` |
| 阶段 2 全 MVP / 产品刑部 | `[待验证]` | 本切片不冒充产品验收；工程复核另行安排 |

## 5. 功能与流程

### 5.1 户部执行渠道与额度台账

#### 5.1.1 表字段

`execution_channels` 字段（强制绑定项目，避免全局渠道越权）：

| 字段 | 类型/约束 | 说明 |
|---|---|---|
| `channel_id` | TEXT PK，`CHN-` 前缀 | 账本 ID |
| `project_id` | TEXT NOT NULL，FK projects | 强项目绑定；跨项目不可见 |
| `name` | TEXT NOT NULL，1–100；项目内唯一 | 渠道名；不存密钥 |
| `channel_type` | TEXT，`cli`/`api` | 执行渠道类型 |
| `provider` | TEXT NOT NULL，1–100 | 供应商/执行器族，非凭据 |
| `model_tier` | TEXT，`D1`/`D2`/`D3`/`D4` | 模型档位；规则见 §5.2 |
| `license_mode` | TEXT，`free_local`/`owner_subscription`/`api_metered`/`unknown` | 许可模式；`unknown` 视为不可用 |
| `quota_status` | TEXT，`available`/`low`/`exhausted`/`unknown` | 额度状态；未知绝不当无限 |
| `remaining_units` | INTEGER NULL，>=0 | 剩余单位；与 `quota_status` 强一致，见 §5.1.2 |
| `owner_approved` | INTEGER，0/1 NOT NULL | 所有者授权 |
| `status` | TEXT，`active`/`disabled` | 禁用不物理删除 |
| `updated_by` | TEXT NOT NULL，FK agent_identities | 最近更新者 |
| `version` | INTEGER NOT NULL，>=1 | 乐观并发控制（附加字段） |
| `created_at` / `updated_at` | TEXT NOT NULL | 服务端时间 |

#### 5.1.2 额度一致性（NEG-03）

- `quota_status=unknown`：`remaining_units` 必须为 `NULL`；不可用。
- `quota_status=available` 或 `low`：`remaining_units` 必须非空且 `> 0`；`low` 只是运营标记，不自动折算阈值。
- `quota_status=exhausted`：`remaining_units` 必须非空且 `= 0`。
- `owner_approved=0`、`status=disabled`、`license_mode=unknown` 一律不可作为候选；未知额度/未知许可绝不当作无限。
- 非法组合 422 `validation_error`；DB `CHECK` 兜底。

#### 5.1.3 渠道 API 与权限

| 端点 | 动作 | 允许角色 | 说明 |
|---|---|---|---|
| `POST /api/v1/projects/{project_id}/channels` | `channel.create` | `supreme_governor`、`developer` | 项目成员；`project_lead` 按 developer 容量；`Idempotency-Key` 必填 |
| `PATCH /api/v1/channels/{channel_id}` | `channel.update` | `supreme_governor`、`developer` | 项目成员；`expected_version` 必填；`quota_status`/`remaining_units`/`owner_approved`/`status`/`license_mode`/`name` 可变；`project_id`/`channel_type`/`provider`/`model_tier` 不可变（需新渠道） |
| `GET /api/v1/projects/{project_id}/channels` | `channel.read` | 五角色项目成员 | **项目不存在/调用者非成员/无读权一律 404**；禁用渠道也列出但标记不可用 |
| `GET /api/v1/channels/{channel_id}` | `channel.read` | 五角色项目成员 | 跨项目/非成员/不存在统一 404 |

- 所有文本字段（`name`/`provider`/`license_mode` 等）入库前敏感模式扫描；命中 422 `secret_detected`，不落原文，审计仅字段/模式/次数。
- 不提供 DELETE；只能 `disabled`，历史保留。
- `PATCH` 同键同体回放；同键异体 409 `idempotency_conflict`；版本 CAS 失败 409 `version_conflict`；项目内重名 409 `duplicate_channel_name`。

### 5.2 户部难度准入（CORE-006 + A-02/C-02 + NEG-03）

#### 5.2.1 绑定与前置

- `POST /api/v1/tasks/{task_id}/admission-decisions` 输入仅 `expected_revision_no`；`task_id`/`project_id` 取自任务。
- 任务不存在 404；任务存在但跨项目/无权限 403 `forbidden`。
- `expected_revision_no` 必须等于 `task.current_revision_no`，且当前 Revision 存在；否则 409 `stale_revision`。
- 任务 `difficulty` 必须为 D1–D4；否则 409 `task_difficulty_invalid`。
- 不允许请求体指定候选/选择渠道/难度；全部服务端计算。
- 决策只追加、不改任务状态、不创建 Attempt/Lease、不派单。

#### 5.2.2 档位匹配规则（精确）

定义 `TIER_RANK = {D1:1, D2:2, D3:3, D4:4}`；渠道档位 `channel_rank <= task_rank` 才可承接任务：

| 任务难度 | 允许的渠道档位 | 说明 |
|---|---|---|
| D1 | D1 | 最低难度，仅 D1 渠道 |
| D2 | D1、D2 | D1 可承接 D2 |
| D3 | D1、D2、D3 | D1/D2 可承接 D3 |
| D4 | D1、D2、D3、D4 | 全部档位可承接 D4 |

- 不允许低档渠道越级：例如任务 D1 不得选 D2/D3/D4；任务 D2 不得选 D3/D4。

#### 5.2.3 候选过滤与确定性排序

候选必须同时满足：

1. `project_id == task.project_id`
2. `status == active`
3. `owner_approved == 1`
4. `license_mode != unknown`
5. `quota_status in {available, low}` 且 `remaining_units > 0`
6. `channel_rank <= task_rank`

排序（全部升序/降序明确，最终以 `channel_id` 决胜）：

1. `tier_rank` 升序（D1 优先于 D2…）
2. `quota_status`：`available` 先于 `low`
3. `remaining_units` 降序
4. `updated_at` 升序（较旧优先，减少抖动）
5. `channel_id` 升序

`selected_channel_id` 为排序后第一个；`candidate_channel_ids` 为全部合格渠道；`considered_channel_ids` 为项目内全部渠道。

#### 5.2.4 决策枚举与理由码

只允许两个 `decision`：

- `admitted`：存在合格候选；`selected_channel_id` 非空；`reason_code="admitted"`。
- `waiting_quota`：无合格候选；`selected_channel_id=NULL`；**不派单、不执行、不降级偷跑**。

`reason_codes` 收集全部命中的独立布尔谓词；`reason_code` 仅取下方固定优先级列表中的第一个，**不做“前一项满足才记下一码”的级联**：

1. `no_active_channel`：`active_count == 0`（项目没有任何 `status=active` 渠道）。
2. `tier_mismatch`：`active_count > 0` 且 `active_tier_count == 0`（有 active 渠道，但没有任何档位可承接当前任务）。
3. `channel_unapproved`：存在 `active` 且档位可承接、但 `owner_approved=0` 的渠道。
4. `license_unknown`：存在 `active`、档位可承接、已获 owner 批准、但 `license_mode=unknown` 的渠道。
5. `quota_unknown`：存在 `active`、档位可承接、已批准、许可已知、但 `quota_status=unknown` 的渠道。
6. `quota_exhausted`：存在 `active`、档位可承接、已批准、许可已知、但 `quota_status=exhausted` 的渠道。

- 上述谓词可同时为真；例如同一项目既有未批准渠道又有额度耗尽渠道时，`reason_codes` 同时含 `channel_unapproved` 与 `quota_exhausted`，`reason_code` 按优先级取 `channel_unapproved`。
- 有合格候选时 `decision=admitted`，不输出 waiting 理由码。

- 不定义 `rejected` 决策，避免“可恢复等待”与“永久拒绝”混淆；具体不可用原因由 `reason_code(s)` 表达。
- 所有候选/原因/选择写入不可变决策记录，供门禁与审计复核。

#### 5.2.5 不可变记录

`admission_decisions` 字段：`id`、`project_id`、`task_id`、`revision_id`、`revision_no`、`task_difficulty`、`decision`、`selected_channel_id`、`candidate_channel_ids`、`considered_channel_ids`、`reason_code`、`reason_codes`、`selection_rule`、`decision_sha256`、`idempotency_key`、`created_by`、`created_at`。

- `decision_sha256` 为规范化 JSON（项目/任务/Revision/难度/decision/渠道集合/reason_codes/selection_rule）的 SHA-256；不含 `id`/`created_at`/`idempotency_key`。
- 无更新/删除 API；`BEFORE UPDATE` / `BEFORE DELETE` 触发器拒绝；历史等待与准入记录永久保留。
- 同一任务+Revision 可多次评估（额度/渠道变化后追加新记录）；门禁取最新记录（`created_at DESC, id DESC`）。

### 5.3 工部结构化子 PRD 准入（A-04 + AGENTS.md §8）

#### 5.3.1 必填字段与校验

`POST /api/v1/tasks/{task_id}/sub-prd-admissions` 请求：

| 字段 | 约束 |
|---|---|
| `expected_revision_no` | 整数 >=1；必须等于当前 Revision |
| `core_ids` | 非空数组；每项 `^CORE-(00[1-9]|01[0-5])$`；不得重复；最多 15 项 |
| `goal` | NFKC + 去首尾 + 折叠空白后 >=8 字符；不得整串等于空泛词表（`ok`/`pass`/`passed`/`done`/`fixed`/`lgtm`/`success`/`通过`/`已通过`/`已测试`/`已修复`/`没问题`/`应该通过`/`看起来正确`） |
| `non_goals` | 非空数组 1–50 项；每项 1–500 字符 |
| `inherited_constraints` | 非空数组 1–50 项；每项 1–500 字符 |
| `acceptance_criteria` | 非空数组 1–50 项；每项 1–500 字符 |
| `doc_path` | 1–500；POSIX 相对路径；拒绝绝对路径、盘符、反斜杠、首尾 `/`、`..` 路径段 |
| `doc_sha256` | 小写 64 位十六进制 `^[0-9a-f]{64}$` |

- 上述文本与列表项统一敏感模式扫描；命中 422 `secret_detected`，不落原文，审计脱敏。
- `core_ids` 非法 422 `invalid_core_id`；重复 422 `duplicate_core_id`；路径非法 422 `invalid_doc_path`；哈希非法 422 `invalid_doc_sha256`；目标/列表缺失或空泛 422 `evidence_insufficient`。
- 任务不存在 404；跨项目/无权 403；Revision 过期 409 `stale_revision`。
- `doc_sha256` 为**声明值**：S3 不读取文件系统、不验证文件内容；实际内容哈希校验 `[需开发]`，另立证据存储/artifact 切片。不得把“已登记哈希”写成“文件已验证”。

#### 5.3.2 不可变记录与门禁关联

`sub_prd_admissions` 字段：`id`、`project_id`、`task_id`、`revision_id`、`revision_no`、`core_ids`、`goal`、`non_goals`、`inherited_constraints`、`acceptance_criteria`、`doc_path`、`doc_sha256`、`admission_sha256`、`idempotency_key`、`created_by`、`created_at`。

- `admission_sha256` 覆盖上述业务字段（不含 `id`/`created_at`/`idempotency_key`），用于不可变快照。
- 无更新/删除 API；`BEFORE UPDATE` / `BEFORE DELETE` 触发器拒绝。
- 同一任务+Revision 可登记多条；调度门禁取最新记录（`created_at DESC, id DESC`）；至少一条才不报 `missing_sub_prd`。
- 子 PRD 记录不替代刑部验收；S3 不触发代码/派单。

### 5.4 兵部调度前置门禁（CORE-004/005 + A-03/C-01/C-04 + NEG-04/NEG-12）

#### 5.4.1 端点与输入

`POST /api/v1/tasks/{task_id}/dispatch-gate-check`

```json
{
  "expected_revision_no": 1,
  "worker_id": "WRK-optional"
}
```

- `worker_id` **可选**：指定时只检查该 Worker；不指定时检查项目可见 Worker 池中是否存在至少一个可用实例。
- 认证失败 401；任务不存在 404；任务存在但跨项目/无权限 403 `forbidden`；请求体非法 422。
- 业务检查一律 HTTP 200，`allowed=false` + 固定顺序 `reasons`；写 `AuditEvent(action="dispatch.gate.checked")`；不改任务/租约/渠道/准入状态。
- 门禁本身**不**创建 Attempt/Lease，不启动 Worker，不中央执行；通过后调用方仍需按既有 `acquire_lease` 流程取得租约。

#### 5.4.2 任务状态前置

`task_blocked_or_terminal`：`lifecycle_status != "ready"`。明确集合为：

```text
draft, running, awaiting_test, testing, test_passed, test_failed,
merge_pending, merged, build_pending, built, build_failed,
release_pending, released, awaiting_acceptance, accepted,
acceptance_rejected, blocked, cancelled, failed
```

- 只有 `ready` 可进入正常调度门禁；其余一律不可派单。
- 若任务已有 active 主租约，同时加入 `active_lease_conflict`；不因已有租约而跳过其他检查。

#### 5.4.3 固定原因顺序与非短路

按以下顺序逐项评估并收集全部适用原因：

1. `stale_revision`：`expected_revision_no != task.current_revision_no` 或当前 Revision 不存在。**记录后仍必须按 `task.current_revision_id` 读取当前 Revision 的最新准入与子 PRD**，继续判定 `missing_admission`/`admission_not_admitted`/`admitted_channel_unavailable`/`missing_sub_prd`，不得因过期改报缺失。
2. `task_blocked_or_terminal`：上述 lifecycle 集合。
3. 最新准入决策（**当前** `task.current_revision_id`，不是请求期望的旧版本）：
   - 无记录 → `missing_admission`；
   - `decision != admitted` → `admission_not_admitted`（原因详情带 `admission_reason_code`）；
   - `decision=admitted` 但所选渠道当前已不满足（`status!=active`、`owner_approved=0`、`license_mode=unknown`、`quota_status` 非 `available`/`low`、`remaining_units<=0`、档位不再匹配）→ `admitted_channel_unavailable`。
4. 最新子 PRD 记录（**当前** `task.current_revision_id`）：无记录 → `missing_sub_prd`。
5. Worker（实例级；**严禁调用 `_check_worker_visible` 短路**，`supreme_governor`/`worker.owner_actor_id` 均不豁免）：
   - 唯一可见条件：`task.project_id ∈ _worker_project_ids(worker.id)`。指定 `worker_id` 不存在或无本项目租约历史 → HTTP 200 `allowed=false` + `worker_unavailable`，绝不返回 404；从未在本项目有过租约历史的 Worker 本切片不可见，首次租约仍走旧 `acquire_lease`。
   - 先按 `offline_seconds` 执行 `_sweep`；指定 `worker_id` 时只评估该 Worker，未指定时评估项目可见集合内全部 Worker。
   - 合格候选实例（与 `acquire_lease` 一致）：① `instance.status == "online"` 且心跳未过期；② `_effective_limits` 含完整 `cpu_percent`/`memory_mb`/`disk_mb`/`slots` 且 `slots > 0`；③ `last_metrics` 有效且未超硬限；④ 该 Worker 的 `active` 租约数 `< slots`。
   - 至少 1 个合格候选实例 → **不追加任何 Worker 拒绝码**；0 个合格候选 → 按以下顺序**只保留最先适用的一条**：
     a. `worker_unavailable`：无可见 Worker，或可见 Worker 无任何非 `offline`/`revoked` 实例（零实例、仅 offline/revoked）。
     b. `worker_paused`：不满足 a，且存在 `paused` 实例/Worker、无任何合格在线实例。
     c. `worker_resource_limit_exceeded`：不满足 a/b，且存在非 `offline`/`revoked` 实例（含 `starting`/`resource_exceeded` 或在线但 limits 缺失、指标缺失/超限、active 租约 `>= slots`）但无合格候选。
6. `active_lease_conflict`：该 task 已有 `ExecutionLease.status == "active"`。

- `allowed=true` 当且仅当 `reasons=[]`。
- 无 Worker 可用时绝不允许中央偷跑（NEG-04）；门禁只返回拒绝。
- 项目可见 Worker 采用现有租约历史语义（`_worker_project_ids`）；完整 Worker 池/项目绑定 `[需开发]`，本切片不新增 Worker 表字段。

#### 5.4.4 响应

```json
{
  "allowed": false,
  "decision": "denied",
  "code": "dispatch_gate_denied",
  "task_id": "TASK-...",
  "revision_no": 1,
  "selected_channel_id": "CHN-...",
  "worker_id": "WRK-...",
  "reasons": [
    {"code": "missing_sub_prd", "message": "current revision has no sub-PRD admission"},
    {"code": "worker_unavailable", "message": "no fresh online worker instance"}
  ],
  "checked_at": "2026-11-23T00:00:00+00:00"
}
```

- 允许时 `allowed=true`、`decision="allowed"`、`code="dispatch_gate_allowed"`、`reasons=[]`。
- `selected_channel_id` 为最新 admitted 的渠道；无则为 `null`。
- `worker_id` 回显指定值；未指定时为选中的可用 Worker（若有）或 `null`。
- 业务拒绝一律 200；只有 401/403/404/422 非 200。

### 5.5 API 汇总

| 端点 | 方法 | 动作 | 幂等 |
|---|---|---|---|
| `/api/v1/projects/{project_id}/channels` | POST | `channel.create` | 必填 |
| `/api/v1/projects/{project_id}/channels` | GET | `channel.read` | 只读 |
| `/api/v1/channels/{channel_id}` | GET/PATCH | `channel.read`/`channel.update` | PATCH 必填 |
| `/api/v1/tasks/{task_id}/admission-decisions` | POST | `admission.decide` | 必填 |
| `/api/v1/tasks/{task_id}/admission-decisions` | GET | `admission.read` | 只读 |
| `/api/v1/admission-decisions/{decision_id}` | GET | `admission.read` | 只读 |
| `/api/v1/tasks/{task_id}/sub-prd-admissions` | POST | `subprd.register` | 必填 |
| `/api/v1/tasks/{task_id}/sub-prd-admissions` | GET | `subprd.read` | 只读 |
| `/api/v1/sub-prd-admissions/{admission_id}` | GET | `subprd.read` | 只读 |
| `/api/v1/tasks/{task_id}/dispatch-gate-check` | POST | `dispatch.gate.check` | 只读；不写幂等键 |

- **项目渠道列表** `GET /projects/{project_id}/channels`：项目不存在、调用者非项目成员或无读权，一律 404 `not_found`。
- **任务级接口**（创建准入、创建子 PRD、调度门禁、任务级准入/子 PRD 列表）：任务不存在 404；任务存在但跨项目/无权限 403 `forbidden`。
- **单对象直查**（`GET /channels/{id}`、准入直查、子 PRD 直查）：不存在与跨项目统一 404。
- 列表按 `created_at DESC, id DESC`；channel 列表固定为 `created_at ASC, channel_id ASC`（禁用渠道也列出）。
- 请求体 `extra="forbid"`；禁止客户端传 `created_by`/`created_at`/`id`/`decision`/`selected_channel_id`（服务端计算）。

### 5.6 角色、项目边界与幂等

| 动作 | 允许 actor_type | 项目成员 | 说明 |
|---|---|---|---|
| `channel.create` / `channel.update` | `supreme_governor`、`developer` | 非 supreme 必须项目成员 | project_lead 按 developer 容量；tester/agent/worker 403 |
| `channel.read` | 五角色 | 非 supreme 必须项目成员 | 项目渠道列表项目不存在/非成员 404；单渠道直查不存在/跨项目 404 |
| `admission.decide` | `supreme_governor`、`developer` | 非 supreme 必须项目成员 | tester/agent/worker 403 |
| `admission.read` | 五角色 | 非 supreme 必须项目成员 | 任务级列表任务存在跨项目 403、任务不存在 404；单决策直查 404 |
| `subprd.register` | `supreme_governor`、`developer` | 非 supreme 必须项目成员 | tester/agent/worker 403 |
| `subprd.read` | 五角色 | 非 supreme 必须项目成员 | 任务级列表任务存在跨项目 403、任务不存在 404；单子 PRD 直查 404 |
| `dispatch.gate.check` | `supreme_governor`、`developer`、`tester` | 非 supreme 必须项目成员 | 只读；agent/worker 403 |

- 不新增角色/枚举；`PROJECT_ROLE_CAP` 不变。
- 403 拒绝写 `auth.forbidden`；**项目渠道列表**对项目不存在/非成员/无读统一 404（不泄露项目存在性）；**任务级**存在但跨项目/无权 403；**单对象直查**不存在/跨项目 404。
- 写操作顺序：认证 → Task/项目授权 → 请求规范哈希/幂等查重 → 业务校验 → 事务写账本/事件/审计/幂等键。
- 幂等 scope：
  - `channel.create:<project_id>:<actor_id>`
  - `channel.update:<project_id>:<channel_id>:<actor_id>`
  - `admission.decide:<project_id>:<actor_id>:<task_id>`
  - `subprd.register:<project_id>:<actor_id>:<task_id>`
- 同键同哈希回放；同键异哈希 409 `idempotency_conflict`；权限撤销后的重放仍 403。
- 并发恢复仅当 `isinstance(exc.orig, sqlite3.IntegrityError)` 且原生消息精确为 `UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key`；新会话重鉴权、按同 scope 读幂等行；行存在且哈希一致回放，行不存在原样重抛 `IntegrityError`，哈希不一致 409。
- 渠道 `name` 唯一冲突 409 `duplicate_channel_name`；`PATCH` 版本 CAS 失败 409 `version_conflict`；其他无关完整性错误原样抛出，不回放。

### 5.7 安全、脱敏与额度规则

- 渠道/准入/子 PRD 的所有文本字段入库前执行仓库敏感模式扫描（GitHub/云凭据/API key/私钥/Bearer/Cookie 等）；命中 422 `secret_detected`，不落原文；审计只写字段名/模式类别/次数。
- 不接受、不返回任何明文密钥/Token/Cookie；`provider` 只是供应商标识，不是凭据。
- `quota_status=unknown`/`exhausted`、`owner_approved=0`、`status!=active`、`license_mode=unknown` 一律不是候选；不得以“未知当无限”或“人工口头批准”绕过。
- `remaining_units` 只记录整数单位；不推断供应商余额；额度更新由 `PATCH` 手工/外部账本写入并审计。
- 门禁只读评估；不产生模型调用、不启动 Worker、不中央执行。

### 5.8 计划迁移 `migrations/005_admission_dispatch.sql`

以下仅为契约 DDL，**本批不创建文件**；实现任务另行落盘。编号 `005` 为暂定；S2 占用 004 且尚未合入 `main`，`Database.migrate` 按文件名排序，无 `004` 时也会直接执行 `005_admission_dispatch.sql`；合流前必须统一排序/重编号，绝不动 001–003 原文件与校验和。

实现阶段必须把阶段 1 的迁移计数/最新版本断言改为**按 `migrations/*.sql` 目录实际排序后的文件数与最后文件名动态计算**，不再硬编码 3/4/5；同时仍严格断言 `001_initial`、`002_ledger_v01`、`003_worker_leases_v02` 存在且顺序不变。涉及 `tests/stage1/test_restart.py`、`tests/stage1/test_migrations.py`、`scripts/stage1_checks.py`、`tests/stage1_worker/test_worker_service.py`。

```sql
CREATE TABLE execution_channels (
    channel_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    channel_type TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_tier TEXT NOT NULL,
    license_mode TEXT NOT NULL,
    quota_status TEXT NOT NULL,
    remaining_units INTEGER,
    owner_approved INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (channel_type IN ('cli', 'api')),
    CHECK (model_tier IN ('D1', 'D2', 'D3', 'D4')),
    CHECK (license_mode IN ('free_local', 'owner_subscription', 'api_metered', 'unknown')),
    CHECK (quota_status IN ('available', 'low', 'exhausted', 'unknown')),
    CHECK (owner_approved IN (0, 1)),
    CHECK (status IN ('active', 'disabled')),
    CHECK (version >= 1),
    CHECK (
        (quota_status = 'unknown' AND remaining_units IS NULL)
        OR (quota_status IN ('available', 'low') AND remaining_units IS NOT NULL AND remaining_units > 0)
        OR (quota_status = 'exhausted' AND remaining_units IS NOT NULL AND remaining_units = 0)
    ),
    UNIQUE (project_id, name)
);

CREATE INDEX idx_execution_channels_project
    ON execution_channels(project_id, status, quota_status);
CREATE INDEX idx_execution_channels_tier
    ON execution_channels(project_id, model_tier, status);

CREATE TABLE admission_decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    task_difficulty TEXT NOT NULL,
    decision TEXT NOT NULL,
    selected_channel_id TEXT REFERENCES execution_channels(channel_id) ON DELETE RESTRICT,
    candidate_channel_ids_json TEXT NOT NULL,
    considered_channel_ids_json TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    reason_codes_json TEXT NOT NULL,
    selection_rule TEXT NOT NULL,
    decision_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (task_difficulty IN ('D1', 'D2', 'D3', 'D4')),
    CHECK (decision IN ('admitted', 'waiting_quota')),
    CHECK (
        (decision = 'admitted' AND selected_channel_id IS NOT NULL AND reason_code = 'admitted')
        OR (decision = 'waiting_quota' AND selected_channel_id IS NULL AND reason_code != 'admitted')
    ),
    CHECK (length(decision_sha256) = 64 AND decision_sha256 = lower(decision_sha256)),
    UNIQUE (project_id, created_by, task_id, idempotency_key)
);

CREATE INDEX idx_admission_decisions_task
    ON admission_decisions(task_id, revision_id, created_at);
CREATE INDEX idx_admission_decisions_project
    ON admission_decisions(project_id, created_at);

CREATE TABLE sub_prd_admissions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    core_ids_json TEXT NOT NULL,
    goal TEXT NOT NULL,
    non_goals_json TEXT NOT NULL,
    inherited_constraints_json TEXT NOT NULL,
    acceptance_criteria_json TEXT NOT NULL,
    doc_path TEXT NOT NULL,
    doc_sha256 TEXT NOT NULL,
    admission_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (length(doc_sha256) = 64 AND doc_sha256 = lower(doc_sha256)),
    CHECK (length(admission_sha256) = 64 AND admission_sha256 = lower(admission_sha256)),
    UNIQUE (project_id, created_by, task_id, idempotency_key)
);

CREATE INDEX idx_sub_prd_admissions_task
    ON sub_prd_admissions(task_id, revision_id, created_at);
CREATE INDEX idx_sub_prd_admissions_project
    ON sub_prd_admissions(project_id, created_at);

CREATE TRIGGER trg_admission_decisions_no_update
BEFORE UPDATE ON admission_decisions
BEGIN SELECT RAISE(ABORT, 'admission_decisions is append-only'); END;

CREATE TRIGGER trg_admission_decisions_no_delete
BEFORE DELETE ON admission_decisions
BEGIN SELECT RAISE(ABORT, 'admission_decisions is append-only'); END;

CREATE TRIGGER trg_sub_prd_admissions_no_update
BEFORE UPDATE ON sub_prd_admissions
BEGIN SELECT RAISE(ABORT, 'sub_prd_admissions is append-only'); END;

CREATE TRIGGER trg_sub_prd_admissions_no_delete
BEFORE DELETE ON sub_prd_admissions
BEGIN SELECT RAISE(ABORT, 'sub_prd_admissions is append-only'); END;
```

- 渠道表允许 PATCH（配置/额度/批准/状态），不提供删除；准入与子 PRD 表只追加。
- 不修改 001–003、`Task`、`TaskRevision`、`TaskEvent`、`AuditEvent`。
- 外键 `ON DELETE RESTRICT` 保留历史证据；SQLite 需开启外键（现有 Database 口径）。

### 5.9 错误码与 HTTP 状态

| HTTP | code | 触发 |
|---|---|---|
| 401 | `unauthorized` | 无有效 Token |
| 403 | `forbidden` | **任务级接口**任务存在但跨项目/无权限；角色不满足；写 `auth.forbidden` |
| 404 | `not_found` | **项目渠道列表**项目不存在/非成员/无读；**任务级**任务不存在；**单对象**Channel/Decision/SubPrd 不存在或跨项目 |
| 409 | `stale_revision` | 仅准入写入与子 PRD 写入接口的旧 Revision / revision_no 不匹配；门禁内只作 200 reason |
| 409 | `task_difficulty_invalid` | 任务难度不是 D1–D4 |
| 409 | `duplicate_channel_name` | 项目内渠道重名 |
| 409 | `version_conflict` | 渠道 PATCH 版本 CAS 失败 |
| 409 | `idempotency_conflict` | 同键异体 |
| 422 | `validation_error` | 字段缺失/类型/额外字段/额度组合非法 |
| 422 | `evidence_insufficient` | 子 PRD 目标/列表空泛或缺失 |
| 422 | `invalid_core_id` / `duplicate_core_id` | CORE 编号非法/重复 |
| 422 | `invalid_doc_path` | 文档路径越界/绝对路径/首尾 `/` |
| 422 | `invalid_doc_sha256` | 文档哈希非 64 位小写十六进制 |
| 422 | `secret_detected` | 文本命中敏感模式；不落原文 |
| 500 | `internal_error` | 未预期内部错误 |

`dispatch-gate-check` 业务拒绝一律 200 + `allowed=false` + `reasons`；仅 401/403/404/422 非 200。**HTTP 409 `stale_revision` 仅用于准入写入/子 PRD 写入接口；门禁中的 `stale_revision` 只出现在 200 的 `reasons` 中。**

## 6. 验收标准

### 6.1 功能验收

- [ ] 渠道按项目隔离；创建/更新/读取字段与额度一致性符合 §5.1。
- [ ] 未知/耗尽额度、未批准、禁用、未知许可均不可作为候选；无合格候选返回 `waiting_quota` + 精确 reason_code(s)。
- [ ] D1–D4 档位匹配按 §5.2.2；候选排序确定，重复评估结果稳定。
- [ ] 准入决策绑定当前 Revision；旧 Revision 409；记录不可变；不派单/不改任务状态。
- [ ] 子 PRD 结构校验完整；不可变；当前 Revision 最新记录可供门禁读取。
- [ ] `dispatch-gate-check` 固定顺序收集 stale/task/admission/sub-PRD/worker/lease 原因；无 Worker 时 allowed=false，不中央偷跑。
- [ ] 既有 `POST /tasks`、`transition`、`acquire_lease` 契约与阶段 1 测试不退化；旧入口可绕过门禁已明示。
- [ ] 所有写路径幂等；同键同体回放、异体 409；并发恢复精确绑定 `isinstance(exc.orig, sqlite3.IntegrityError)`。

### 6.2 负向与边界验收

- [ ] NEG-01：非允许角色/跨项目调用 403；单对象直查跨项目 404；拒绝留痕。
- [ ] NEG-02：**项目渠道列表**项目不存在/非成员/无读 404；**任务级**任务存在但跨项目/无权 403、任务不存在 404；**单对象直查**跨项目/不存在 404；不泄露数据。
- [ ] NEG-03：`quota_status=unknown`/`exhausted`、`owner_approved=0`、`status=disabled` 时不派单，返回等待/不可用原因。
- [ ] NEG-04：无 fresh online Worker 时门禁拒绝；不出现中央执行/隐藏 fallback。
- [ ] NEG-05：旧 Revision / 旧 attempt 不得写入准入/子 PRD；409 且零写入。
- [ ] NEG-09：渠道/准入/子 PRD 文本含凭据 422 `secret_detected`，审计不落原文。
- [ ] NEG-12：Worker 资源上限配置不完整/指标超限/无槽位/暂停时拒绝或等待，不超售；实例启动拒绝留给既有 Worker 契约。
- [ ] 不可变：`admission_decisions` / `sub_prd_admissions` 的 UPDATE/DELETE 被触发器拒绝。
- [ ] 幂等/并发：同键同体只一行；异体 409；无关 IntegrityError 不回放。

### 6.3 工程证据标准

必须形成链路（S3 实现后）：

```text
Task → TaskRevision → execution_channel（额度/许可/批准）
→ admission_decision（候选/选择/reason）→ sub_prd_admission（结构/哈希）
→ dispatch_gate_check（reasons/worker/lease）→ 既有 acquire_lease（后续执行）
```

- 测试命令（S3 实施后）：`python -B -m pytest tests/stage2_admission -q`、`python scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -m unittest discover -s tests -v`、`ruff`、`py_compile`、`git diff --check`。
- 证据路径（计划）：`docs/reports/stage2-s3-admission-dispatch/`；本批不创建、不写快照。
- 审查者：Grok 独立工程复核；产品刑部/真实执行器不在本切片。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| Worker 无 `project_id`，项目可见性依赖既有租约历史 | 无租约历史的新项目可能没有“项目可见 Worker”；完整 Worker 池/绑定缺失 | 开发/规划 | `[需开发]` 后续 Worker 池/绑定；S3 允许显式 `worker_id` 并明确可见性语义 |
| S2 004 与 S3 005 合入顺序 | 迁移编号/顺序与硬编码计数可能冲突 | 规划师/千巡 | 合流前统一排序/重编号；实现阶段把阶段 1 迁移计数/最新版本断言改为 `migrations/*.sql` 目录动态计算，仍断言 001–003 存在且有序；不改 001–003 |
| 渠道额度仅人工/外部更新，无供应商探测 | 额度可能过期；未知当无限风险 | 所有者/开发 | `[需开发]` 后续额度轮询；S3 强制 unknown 不可用 |
| `doc_sha256` 仅声明值，不读取文件 | 子 PRD 内容可能被篡改 | 开发/复核 | `[需开发]` artifact 存储/哈希校验；S3 不宣称已验证 |
| 既有 `acquire_lease` 可绕过 `dispatch-gate-check` | 门禁不是强制调度保护 | 规划/所有者 | `[需开发]` 完整执行器/兵部切片收紧旧入口 |
| Worker 资源/心跳口径与真实执行器不同 | 门禁可能误判 | 开发/复核 | 复用现有心跳/上限口径；真实执行器整合另测 |
| 渠道 `low` 无自动阈值 | 运营标记可能不一致 | 所有者/运营 | `low` 仅运营标记；可用性仍以 `remaining_units>0` + 状态为准 |
| 真实模型/CLI/付费调用 | 本切片禁止 | 所有者 | `[暂不可行]` 未授权前只做账本门禁 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅 `docs/plans/stage2-s3-admission-dispatch-sub-prd.md` 与任务计划；无业务代码、无迁移文件 |
| 测试与结果 | 未编写、未执行 S3 测试；S3-01 仅契约 |
| 合并链接 / SHA | 无；未提交、未推送、未开 PR |
| 未完成项 | 005 迁移、模型、服务、API、测试、Grok 复核、真实执行器整合 |
| 阻塞原因 | S3-01 待准入；Worker 项目绑定/额度探测/文件哈希校验为后续缺口 |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S3 编码前契约（渠道/额度、难度准入、子 PRD、调度门禁） | `[待准入]`；不写代码/迁移 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：Worker 可见性/实例级评估、waiting 独立谓词、过期门禁仍读当前 Revision、跨项目 403/404 统一、005 动态迁移断言、409/200 分离 | 待第 2 轮复审 |

## 10. 准入检查（编码前）

- [ ] 能追溯到有效 CORE-004/006/014 与正式变更
- [ ] Master PRD 版本正确，未使用过期基线
- [ ] 权限、项目隔离、额度与资源边界已确认
- [ ] 非目标明确，未自行扩大产品范围
- [ ] 正常、失败、异常路径均有可执行验收
- [ ] 工程证据链可采集
- [ ] 与生效 Master PRD 无硬约束冲突；如有冲突已提交裁决

### 10.1 PR 合并前门禁（不阻塞本地编码准入）

- [ ] S3 自身代码 PR 的合并前置条件与 S2 004/005 排序已由规划师/所有者裁决。
- [ ] 阶段 2 工程代码 PR 在产品刑部通过前不合并；纯文档 PR 另按 M1 门禁执行。

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S3-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | 额度/Worker 绑定/迁移排序待裁决 | 2026-11-23 |