# 阶段 4 S1 子 PRD：多模块 Git/PR/CI 门禁、刑部多层审查与合并分级

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-007（主）；CORE-008 / 001 / 003 / 015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 关联 BugCase / FixTask | 无 |
| 基线 | 本地 `feat/stage3-s3-worker-pool-queue` `1560f2aef88af019e2fd3a4a93565270d7561374`（ST4 背景链：ST3-S1 `a6782b5` → ST3-S2 `3fd48ed` → ST3-S3 `1560f2a`，均未合入 `main`）；分支 `feat/stage4-s1-multimodule-ci-merge-tier` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–3 证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **v0.2 返工说明**：按 Grok 首轮复审结论，① 层结果唯一键改为 `UNIQUE(review_id, layer, reviewer_actor_id)`，门禁只认当前 `review_id`（至少一条 passed 且零条 failed，旧 review 与同 review 的 failed 不可被抵消）；② effective=M3 时创建人仍必须是 `supreme_governor`，请求体按原声明兼容 006 CHECK，M3 写入时 `m3_approval_ref` 自动取审批非空值；新增 `delivery_module_snapshots` 在 `create_delivery` 同事务冻结命中结果；③ 有快照时层隔离并入 `delivery.submitted_by`（403 `self_acceptance_forbidden` 且不写层行），无规则项目不变；④ 原因码统一为 `module_ci_*`/`review_layer_*`/`m3_approval_*` 并全部登记 `REASON_MESSAGES`；CI/层判定绑定 `create_merge` 选定 delivery，`merge-gate-check` 用请求 head 匹配；插入点在 `evaluate_merge_gate` 后、`_idempotent` 前；⑤ CI 终态更新必须新 `Idempotency-Key`；端点总数为 **10 个**。

> **v0.3 返工说明**：按 Grok 第 2 轮复审结论，① `create_acceptance_review` 派生 `functional` 行时，若对应 `head_sha` 的交付快照非空，必须使用**同一扩展隔离身份集**（`_assert_isolation` 原 6 个身份 + 该 `head_sha` 对应 `git_deliveries.submitted_by`）；冲突返回 403 `self_acceptance_forbidden`，**本次 `acceptance_reviews` 与其 `functional` 行均整体不落库**；无快照/无规则项目保持原 6 身份、不新增 403；② §3 验收语义改为明确“仅保留 004 的列结构、触发器与无规则项目写入路径”；③ §5.5 `create_merge` 第 1 步不再把 `m3_approval_ref` 形状校验列在 authorize 之前，仅保留唯一真实位置（SHA、分支、`xingbu_review_ref` 之后、自合并检查之前）；④ §4 依赖表插入点改为 `evaluate_merge_gate` 之后、`_idempotent` 之前。

## 1. 目标与真实问题

- **用户问题**：阶段 2 S4 已有单层交付/验收/合并账本，但仍是“单模块、单层审查、CI 摘要字符串”：
  1. 没有项目级模块规则，无法按路径推导“哪些模块被改动、必须跑哪些 CI、需要哪些审查层”；
  2. CI 结果只是 `ci_check_summary` 自由文本，没有绑定精确 `head_sha` 的结构化台账，旧 SHA 绿灯可被误用；
  3. 刑部只有单层 `acceptance_reviews`，无 security/architecture/regression 多层链与返工回归闭环；
  4. M1–M3 只靠请求声明，没有“命中高风险模块即强制提升”与 M3 显式审批记录。
- **期望结果**：模块规则确定性推导；CI 台账绑定 `delivery_id + head_sha + check_name`；刑部多层审查全部对当前 `head_sha` 通过；`merge-gate-check`/`merge` 汇总全部阻断原因；M3 需 `supreme_governor` 显式审批且换 head 失效；未注册规则的项目与既有 169 项行为**逐字不变**。
- **为什么现在做**：阶段 4 的退出条件就是“多模块 Git/PR/CI + 刑部多层审查 + 合并分级”；不立住规则推导与 CI/层台账，后续阶段 5 的构建发布与阶段 9 的系统验收都没有可复现门禁。
- **不做的后果**：CI 绿灯可被旧 SHA 冒充；高风险路径可被声明为 M1 绕过审批；多层审查退化为单层口头确认。

## 2. 范围与非目标

### 2.1 本次范围

1. **009 迁移**：新增 `migrations/009_multimodule_ci_merge_tier.sql`（`project_module_rules`、`delivery_module_snapshots`、`ci_check_results`、`review_layer_results`、`merge_approvals`），`001`–`008` 零改动。
2. **模块规则**：项目级注册/查询/更新/删除；`path_prefixes` 命中推导、CI/审查层并集、`min_merge_tier` 防降级；命中结果在 `create_delivery` 同事务冻结到 `delivery_module_snapshots`。
3. **CI 台账**：交付级结构化登记/查询，绑定 `task_id`/`delivery_id`/`head_sha`/`check_name`/`status`/`exit_code`/`evidence_sha256`/`run_ref`；旧 head 绿灯不满足新 head；终态更新必须使用新 `Idempotency-Key`。
4. **多层审查**：`review_layer_results` 独立台账（functional 从 `acceptance_reviews` 派生），支持 `security`/`architecture`/`regression`；层端点与 `functional` 派生在有快照时均并入交付提交人（冲突 403 且整笔不落库）；门禁只认当前 `review_id` 的聚合。
5. **合并分级**：`merge-gate-check` 与 `create_merge` 汇总模块/CI/层/M3 阻断原因；effective=M3 时创建人必须为 `supreme_governor`；`merge_approvals` 仅 `supreme_governor` 可写并绑定 `head_sha + revision_no`；兼容 006 CHECK。
6. **测试**：新增 `tests/stage4_multimodule_ci/`，覆盖 MIG/MM/CI/LAYER/TIER/REG。

### 2.2 明确非目标

- 不改 `001`–`008`；不新增角色枚举、不改五角色 RBAC 与 `PROJECT_ROLE_CAP`。
- 不重建 `acceptance_reviews`（append-only 触发器与唯一约束保持原样）；不改 `git_deliveries`/`merge_records` 既有列。
- 不接入真实 GitHub 远端 PR/Actions/分支保护（`[需开发]`）；不虚构原生分支保护。
- 不改 `Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot。
- 不做真实跨物理机断电、27 项本地 TCP、GUI 浏览器与付费调用（`[待验证]`）。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/009_multimodule_ci_merge_tier.sql` | 新增（唯一新增迁移） |
| `control_plane/models.py` | 5 个新表映射 |
| `control_plane/service.py` | 动作键、规则/快照/CI/层/M3 内核与推导 |
| `control_plane/xingbu.py` | 层结果写入、门禁扩展、原因码（含统一命名） |
| `control_plane/cabinet.py` | `create_delivery` 冻结快照；`create_merge` 新增门禁与 effective tier |
| `control_plane/schemas.py` / `api.py` | 新请求模型与 **10 个端点** |
| 6 个既有测试文件 | 仅迁移断言 8→9（§5.1，共 18 行） |
| `tests/stage4_multimodule_ci/` | 新增测试包 |

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、单对象统一 404 | 新增动作键（§5.6），不新增角色；任务级 404/跨项目 403；单对象跨项目 404 |
| 账本不可变 | `acceptance_reviews`/`git_deliveries`/`merge_records` append-only | 不重建、不加列；新表 `review_layer_results` 独立 append-only；`delivery_module_snapshots` 交付后冻结不改 |
| 验收语义 | `rework_round` 只计失败轮次、独立性身份集合、终态自动 `released` | 层审查与 `create_acceptance_review` 的 `functional` 派生均复用 `_assert_isolation` 身份集合，有快照时并入 `delivery.submitted_by`（冲突 403 且 `acceptance_reviews`/层行整体不落库）；**仅保留 004 的列结构、触发器与无规则项目写入路径** |
| 合并语义 | `create_merge` 既有 422/403/404/409 顺序、S2 gate、M3 角色与 `m3_approval_ref` | 既有前置与 gate 完全保留；effective=M3 仍强制 `supreme_governor`；兼容 006 CHECK；未注册规则项目零新增拒绝 |
| CI 头绑定 | 交付 `head_sha` 不可变 | CI 台账以 `delivery_id + head_sha` 为键；新 head 必须新台账 |
| 迁移纪律 | `001`–`008` 冻结、动态目录断言 | 新增 009；6 个硬断言文件共 18 行同步（§5.1） |
| 诚实证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]`；真实 GitHub/Actions 标 `[需开发]` |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `git_deliveries.changed_files_json` 为归一化路径列表 | `[实测]`：006 表结构与 S4 校验 | 推导前统一 `/`、拒绝绝对路径与 `..` |
| `acceptance_reviews` append-only 且唯一约束不可改 | `[实测]`：004 触发器与 UNIQUE | 层结果放独立新表，不 ALTER 004 |
| `create_merge` 既有顺序可保持 | `[实测]`：cabinet 546–733 | 新增检查插在 `evaluate_merge_gate` 之后、`_idempotent` 之前 |
| 既有 169 项可零退化 | `[文档依据·未实测]`：ST3-S3 回执 | 未注册规则项目推导为空，不触发新拒绝 |
| 6 个迁移断言文件可同步 | `[实测]`：行号已定位（§5.1） | S4-02 逐行改并全仓复查 |
| 临时多模块 Git 仓库可构造 | `[实测]`：S5/S3 已用 `tempfile` + `git config --local` | 不依赖真实远端 |
| `create_delivery` 可在同事务冻结快照 | `[实测]`：cabinet 交付写入为单事务 | 快照缺失时按空处理（零破坏）；规则变更不影响已冻结快照 |
| 006 CHECK 要求 M3 必带 `m3_approval_ref` | `[实测]`：006 表 CHECK | effective=M3 时自动写入匹配审批的 `approval_ref`，不改 006 表 |

## 5. 功能与流程

### 5.1 数据模型（009）

**`project_module_rules`**（项目级规则，可更新）：

| 列 | 说明 |
|---|---|
| `id` | `MOD-<uuid>` |
| `project_id` | 项目隔离 |
| `module_key` | 模块标识（`[a-z0-9][a-z0-9._-]{1,63}`） |
| `path_prefixes_json` | 预归一化相对前缀列表（非空、无 `..`、无绝对路径） |
| `required_ci_checks_json` | 必跑检查名列表（非空、去重、`[A-Za-z0-9._-]{1,64}`） |
| `required_review_layers_json` | 必需审查层列表（闭集子集） |
| `min_merge_tier` | `M1`/`M2`/`M3` |
| `version` / `created_by` / `created_at` / `updated_at` | CAS 与审计 |

- `UNIQUE(project_id, module_key)`；`CHECK (min_merge_tier IN ('M1','M2','M3'))`。
- 规则更新用 `version` CAS；删除为硬删除（规则非账本），每次变更写审计 `module.rule.created/updated/deleted`。

**`delivery_module_snapshots`**（交付级冻结快照，009 新增）：

| 列 | 说明 |
|---|---|
| `id` | `DMS-<uuid>` |
| `project_id` / `task_id` / `delivery_id` / `head_sha` | 绑定 |
| `matched_modules_json` | 命中模块 key 列表（可为空） |
| `required_ci_checks_json` | 冻结的必检 CI 并集 |
| `required_review_layers_json` | 冻结的必需审查层并集（含 `functional`） |
| `min_merge_tier` | 冻结的最低合并级别 |
| `created_at` | 时间 |

- `UNIQUE(delivery_id)`；append-only 触发器。由 `create_delivery` 在**同一事务**内按 `delivery_id` 冻结；之后规则修改/删除不改变该快照；无命中时四个列表为空、`min_merge_tier = "M1"`（门禁不新增拒绝）。
- `evaluate_multimodule_requirements` 优先读该快照；快照缺失（历史交付）按空处理，保证零破坏。

**`ci_check_results`**（交付级 CI 台账）：

| 列 | 说明 |
|---|---|
| `id` | `CIC-<uuid>` |
| `project_id` / `task_id` / `delivery_id` | 绑定 |
| `head_sha` | 40 位小写十六进制 |
| `check_name` | 检查名 |
| `status` | `pending`/`passed`/`failed` |
| `exit_code` | 整数；`passed` 必须 0 |
| `evidence_sha256` | 64 位小写十六进制 |
| `run_ref` | 运行引用（`[A-Za-z0-9._:/#-]{1,200}`） |
| `recorded_by` / `version` / `created_at` | 审计 |

- `UNIQUE(delivery_id, check_name, head_sha)`；`CHECK` status/hex/exit 一致性。
- 状态只能 `pending → passed|failed`（CAS `version`）；终态不可改写。**旧 `head_sha` 的行不参与新 head 门禁**。

**`review_layer_results`**（多层审查，append-only）：

| 列 | 说明 |
|---|---|
| `id` | `LYR-<uuid>` |
| `project_id` / `task_id` / `revision_id` / `revision_no` / `review_id` | 绑定功能主评审 |
| `layer` | `functional`/`security`/`architecture`/`regression` |
| `verdict` | `passed`/`failed` |
| `head_sha` | 40 位小写 |
| `reviewer_actor_id` | 审查人 |
| `evidence_sha256` / `failure_reason` / `created_at` | 证据 |

- `UNIQUE(review_id, layer, reviewer_actor_id)`；`CHECK layer IN (...)`；`CHECK` failed 必须有 `failure_reason`。
- `BEFORE UPDATE/DELETE` 触发器：`review_layer_results is append-only`。
- `functional` 层由创建 `acceptance_reviews` 时**自动派生**（同事务写一行）；派生前的独立性校验在交付快照非空时使用扩展身份集（原 6 身份 + 该 `head_sha` 对应 `git_deliveries.submitted_by`），冲突 → 403 `self_acceptance_forbidden` 且**整笔回滚（`acceptance_reviews` 与 `functional` 行均不落库）**；无快照保持原 6 身份与既有写入路径、不新增 403。不允许通过层端点重复提交 `functional`（409 `layer_reserved`）。
- **门禁聚合（写死）**：只认 `evaluate_merge_gate` 已选定的当前 `review_id`；某层在该 `review_id` 上**至少一条 `passed` 且零条 `failed`** 才算通过；旧 `review_id` 的通过/失败均不计入；同一 `review_id` 上任一 `failed` 不能被其他审查人的 `passed` 抵消。

**`merge_approvals`**（M3 审批，append-only）：

| 列 | 说明 |
|---|---|
| `id` | `M3A-<uuid>` |
| `project_id` / `task_id` / `delivery_id` / `head_sha` / `revision_no` | 精确绑定 |
| `approved_by` | 仅 `supreme_governor` |
| `approval_ref` | 审批引用（非空） |
| `created_at` | 时间 |

- `UNIQUE(task_id, delivery_id, head_sha, revision_no)`；append-only 触发器。换新 `head_sha` 或新 revision → 旧审批自然不匹配。

### 5.2 模块命中与需求推导（纯函数）

`evaluate_multimodule_requirements(session, task, delivery) -> dict`：

1. 读取交付的 `delivery_module_snapshots`（缺失按空处理）；`changed_paths = delivery.changed_files` 仅用于审计展示，不重新推导已冻结快照。
2. 快照中的 `matched_modules`/`required_ci`/`required_layers` 直接作为门禁需求；规则后续修改/删除不改变该交付。
3. `required_layers = 快照层并集 ∪ {functional}`；`required_tier = max(请求声明, 快照 min_merge_tier)`（`M1<M2<M3`）。
4. 快照为空（无命中）：返回空 CI/层、`required_tier=请求声明`（**零破坏**）。

### 5.3 CI 台账流程

- 登记：`POST /api/v1/git-deliveries/{delivery_id}/ci-checks`，动作键 `ci.check.record`。
  - 校验顺序：404（delivery/任务）→ 403（项目/角色）→ 幂等回放 → 缺键 422 → 业务 409/422。
  - 绑定：请求 `head_sha` 必须等于 delivery 当前 `head_sha`（否则 409 `head_sha_mismatch`）；`task_id`/`project_id` 由 delivery 推导，不接受客户端覆盖。
  - 状态写入：同名同 head 只允许 `pending→终态` 一次；**合法更新必须使用新的 `Idempotency-Key`**；同 key 不同 body → 409 `idempotency_conflict`；已终态再写不同值 → 409 `ci_check_final`。
- 查询：`GET .../ci-checks`（`ci.check.read`），返回全部状态与 run_ref/evidence。
- 门禁取值：严格取 `create_merge` 已选定的那条 delivery；`merge-gate-check` 用请求中的 `head_sha` 匹配当前 revision 的对应 delivery，**不得另选更新的 head**；旧 delivery/head 的绿灯不计数。

### 5.4 多层审查流程

- 端点：`POST /api/v1/acceptance-reviews/{review_id}/layers`（`acceptance.layer.review`），`GET` 同路径（`acceptance.read`）。
- 校验顺序：404（review）→ 403（项目/角色）→ 幂等回放 → 缺键 422 → 业务 409。
- `functional` 派生（写死）：创建 `acceptance_reviews` 时，若对应 `head_sha` 的交付快照非空，独立性校验使用**同一扩展身份集**（`_assert_isolation` 原 6 身份 + `git_deliveries.submitted_by`）；冲突 → 403 `self_acceptance_forbidden`，**本次 `acceptance_reviews` 与 `functional` 行均不落库**；无快照/无规则项目保持原 6 身份与既有写入路径、不新增 403。
- 业务规则：
  1. review 属于该任务且 `review.revision_no == task.current_revision_no`、`review.head_sha == 当前最新 delivery.head_sha`（否则 409 `stale_layer_review`）；
  2. `layer != functional`（functional 派生，重复 → 409 `layer_reserved`）；`layer` ∈ 闭集（否则 422）；
  3. `review.verdict == "passed"`（功能层未过不允许提交其他层 → 409 `functional_not_passed`）；
  4. 独立性：复用 `_assert_isolation` 的六个身份候选，**有快照（非空）时并入该 `head_sha` 对应 `git_deliveries.submitted_by`**，冲突 → 403 `self_acceptance_forbidden` 且**不得写入层行**；**同一 revision 不同层必须由不同 actor**（否则 403 `layer_reviewer_conflict`）；无规则项目保持原样、不新增 403。
  5. `head_sha`/`evidence_sha256` 校验；failed 必须带 `failure_reason`。
- 返工与聚合：任一层失败 → 任务不满足合并门禁；产生新 `head_sha` 后，所有必需层（含 functional）必须对新 head 重新通过；门禁只认当前 `review_id`，至少一条 `passed` 且零条 `failed`，旧 review 与同 review 的 failed 不可被抵消。

### 5.5 合并分级与 M3 审批

- `merge-gate-check`（既有 200 + reasons，不改变 HTTP 形状）新增统一原因码：
  `module_ci_missing`、`module_ci_failed`、`review_layer_missing`、`review_layer_failed`、`m3_approval_missing`、`m3_approval_stale`；**全量登记 `control_plane/xingbu.py::REASON_MESSAGES`**，与 `create_merge` 使用同一套码，禁止分裂命名。
- `create_merge` 顺序（**既有前置与位置完全不变**）：
  1. 既有 422/403（level/M3 角色）→ authorize → stale revision → delivery → sha → branch → review_ref 格式 → ci_summary → **`m3_approval_ref` 字段形状校验（唯一真实位置：SHA/分支/`xingbu_review_ref` 之后、自合并之前，不前移至 authorize 之前）** → self-merge → secret scan → review 绑定（404/409）→ S2 gate（既有 `merge_gate_denied`）；
  2. **新增检查严格插入在 `evaluate_merge_gate` 之后、`_idempotent` 之前**（仅当交付快照非空）：CI 全部 passed（缺失 409 `module_ci_missing`，失败 `module_ci_failed`）→ 必需层对当前 `review_id` 聚合通过（缺失 `review_layer_missing`，失败 `review_layer_failed`）；
  3. **effective=M3 防绕过**：算出 `effective_tier == "M3"` 后，无论请求声明 M1 还是 M2，创建人**仍必须是 `supreme_governor`**（否则 403 `m3_requires_governor`，防止 `agent_service` 写 M1 绕过）；必须存在绑定当前 `delivery_id/head_sha/revision_no` 的 `merge_approvals`（缺失 409 `m3_approval_missing`，换 head 后旧审批 409 `m3_approval_stale`）；
  4. **兼容 006 CHECK**：请求体仍按**原声明** `merge_level` 校验（M1/M2 请求携带 `m3_approval_ref` 继续 422）；当 effective 为 M3 且匹配到有效审批时，写入 `merge_records.merge_level = "M3"`，`m3_approval_ref` 自动取匹配 `merge_approvals.approval_ref` 的非空值，满足 006 CHECK 且不改 006 表；
  5. **防降级**：`effective_tier = max(请求声明, 快照 min_merge_tier)`；请求低于推导值**不拒绝**，自动提升并在响应与审计记录 `requested_merge_level`/`effective_merge_level`；`merge_records.merge_level` 写 effective 值。
- M3 审批端点：`POST /api/v1/tasks/{task_id}/m3-approvals`（`merge.approval.m3`，仅 `supreme_governor`）；body `{expected_revision_no, delivery_id, head_sha, approval_ref}`；绑定当前 delivery/head/revision，错配 409 `stale_m3_approval`；同键唯一，重复 409 `duplicate_m3_approval`。

### 5.6 动作键与权限（写死）

```text
module.rule.read      = {supreme_governor, developer, tester, agent_service, worker_service}
module.rule.manage    = {supreme_governor, developer}
ci.check.read         = {supreme_governor, developer, tester, agent_service, worker_service}
ci.check.record       = {supreme_governor, developer, agent_service}
acceptance.layer.review = {supreme_governor, tester}
merge.approval.m3     = {supreme_governor}
```

- 复用 `merge.gate.check` / `merge.record.create`，不新增角色；`supreme_governor` 免项目成员检查但项目隔离照旧。

### 5.7 端点清单与写锁纪律

| 端点 | 动作键 |
|---|---|
| `POST/GET /api/v1/projects/{id}/module-rules` | manage / read |
| `PATCH/DELETE /api/v1/module-rules/{rule_id}` | manage |
| `POST/GET /api/v1/git-deliveries/{id}/ci-checks` | record / read |
| `POST/GET /api/v1/acceptance-reviews/{id}/layers` | layer.review / acceptance.read |
| `POST/GET /api/v1/tasks/{id}/m3-approvals` | approval.m3 / merge.gate.check |

- 所有写端：404 → 403 → 幂等回放 → 缺键 422 → 业务 409/422；抢写锁严格在 404/403 之后；持锁后禁调 `_deny`/`_record_rejection`，锁内只抛 `DomainError`。
- **端点总数 10 个**（规则 4、CI 2、层 2、M3 审批 2）。

## 6. 验收标准

### 6.1 功能验收

- [ ] MIG-01：9 份迁移、`schema_version == "009_multimodule_ci_merge_tier"`。
- [ ] MM-01：规则注册/查询/更新/删除；跨项目 403、单对象 404。
- [ ] MM-02：`src/a/x.py` 命中 `src/a/` 但不命中 `src/ab/`；CI/层并集正确；`min_merge_tier` 取 max。
- [ ] CI-01：CI 登记/查询/幂等；同 head 同名 pending→passed 一次（**更新使用新 `Idempotency-Key`**）；旧 head 记录不满足新 head；同 key 不同 body 409 `idempotency_conflict`。
- [ ] LAYER-01：functional 自动派生；security/architecture/regression 通过；失败带原因；快照非空时派生冲突 → 403 `self_acceptance_forbidden` 且 `acceptance_reviews`/`functional` 行整笔不落库。
- [ ] LAYER-02：聚合规则：当前 `review_id` 上至少一条 `passed` 且零条 `failed`；同 review 任一 failed 不被他人 passed 抵消。
- [ ] LAYER-03：独立性：自审/同人跨层 403；有快照时交付提交人并入隔离集（403 且不写层行）；无规则项目行为不变。
- [ ] LAYER-04：返工后新 head 全层（含 functional）重提；旧 head 层结果不满足。
- [ ] LAYER-05：旧 `review_id` 的 passed/failed 均不计入当前门禁。
- [ ] TIER-01：请求 M1 + 命中 M2 → effective M2（响应/审计双记）。
- [ ] TIER-02：命中 M3 无审批 → 409 `m3_approval_missing`；有效审批后通过。
- [ ] TIER-03：换新 head 后旧 M3 审批 → 409 `m3_approval_stale`；旧审批不计。
- [ ] TIER-04：effective=M3 时 `agent_service` 请求写 M1/M2 → 403 `m3_requires_governor`；M1/M2 带 `m3_approval_ref` 仍 422；有效审批时 `merge_records.merge_level="M3"` 且 `m3_approval_ref` 自动取审批值（满足 006 CHECK）。
- [ ] MM-04：规则修改/删除后，已冻结的 `delivery_module_snapshots` 不变；新 delivery 按新规则冻结。
- [ ] MERGE-01：缺失/失败 CI、缺失/失败层、M3 缺失均在 `merge-gate-check` 与 `create_merge` 产生**同名**原因/409。

### 6.2 负向验收

- [ ] 自审/同人跨层 → 403 `self_acceptance_forbidden` / `layer_reviewer_conflict`；`functional` 派生自审冲突时整笔不落库（含 `acceptance_reviews`）。
- [ ] 非 tester 提交层审查 → 403；developer 批准 M3 → 403。
- [ ] 重复 M3 审批 409 `duplicate_m3_approval`；换 head 旧审批失效 → 409 `m3_approval_stale`。
- [ ] 同 CI 终态改写 → 409 `ci_check_final`；非当前 head 登记 → 409 `head_sha_mismatch`。
- [ ] **未注册规则项目**：既有 S2/S4/S5 用例行为与错误码完全不变（零新增拒绝）。

### 6.3 工程证据标准

```text
模块规则 → changed_paths 推导 → CI 台账(head_sha) → 多层审查(head_sha)
→ merge-gate-check(reasons) → create_merge(effective tier + M3 approval) → merge_records
```

- 测试：临时 SQLite + ASGI + 临时本地多模块 Git 仓库（`git config --local`）；命令见任务计划 §3。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| 009 迁移会打破 6 个断言文件 18 行 | 既有 169 项回归失败 | 哦鲸鲸 | S4-02 逐行同步并全仓复查 |
| 路径前缀误命中 | 需求推导错误 | 哦鲸鲸 | 路径段边界匹配 + MM-02 用例 |
| 层结果放新表而非 ALTER 004 | 与“review_layer 列”字面不同 | 哦鲸鲸 | 契约明确：004 append-only 不可重建，层结论独立台账 |
| 快照表与规则变更竞态 | 删除规则可能导致降级 | 哦鲸鲸 | `create_delivery` 同事务冻结；规则变更不影响已冻结快照 |
| effective=M3 绕过 | agent 以 M1 声明逃避审批 | 哦鲸鲸 | effective=M3 仍强制 `supreme_governor`（403 `m3_requires_governor`） |
| 未注册项目零破坏 | 若误触发新拒绝会破坏 169 | 哦鲸鲸 | 推导为空即跳过；REG 用例逐字对照 |
| 真实 GitHub PR/Actions/分支保护 | 自建门禁不等于原生保护 | 团队/环境 | `[需开发]`/`[待验证]` |
| M3 审批权集中 | 单点治理风险 | 所有者 | 仅 `supreme_governor`，审计留痕 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST4-S1-01）；代码与迁移 S4-02 起 |
| 测试与结果 | 本批未跑 pytest；仅文档检查（任务计划 §6） |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 全部实现、迁移、测试与 Grok 复核 |
| 阻塞原因 | 无（等待 ST4-S1-01 契约准入） |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：009 四表、规则推导、CI 台账、多层审查、M1–M3 门禁与 M3 审批、动作键与用例 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：层唯一键/聚合、快照表、M3 防绕过与 006 CHECK 兼容、交付提交人隔离、原因码统一与插入点、CI 终态新键、端点 10 个 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：`functional` 派生使用扩展身份集（6 身份 + `submitted_by`），冲突 403 且 `acceptance_reviews`/`functional` 行整笔不落库；§3 改为仅保留 004 列结构/触发器/无规则写入路径；§5.5 第 1 步移除形状校验前置；§4 插入点改 `evaluate_merge_gate` 后、`_idempotent` 前 | 待三次准入；不改变现有实现 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE（CORE-007 主；008/001/003/015 支撑）与阶段 4 路线
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变与合并分级边界已确认（新增动作键，不新增角色）
- [x] 非目标明确（不改 001–008、不重建 004、不接真实 GitHub）
- [x] 正常、失败、异常与零破坏路径均有可执行验收（§5–§6）
- [x] 工程证据链可采集（规则/CI/层/审批台账 + 审计 + task_event）
- [ ] 6 文件 18 行断言清单与源码行号需 Grok 复核确认（任务计划 §5）

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST4-S1-01 评审 | — |
| 治理批准（如需要） | 所有者 | M3 审批权仅 supreme_governor | — |
