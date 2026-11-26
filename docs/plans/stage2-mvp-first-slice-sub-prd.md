# 阶段 2 MVP 首切片子 PRD：正式下旨、讨论分流与 TaskRevision 写入契约

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.4（S1-02~S1-07 工程复核通过；本地提交 `b9246d0`） |
| 状态 | S1-02~S1-07 工程复核通过并已在 `feat/stage2-s1-intent-ledger` 本地提交 `b9246d0`；未合入 `main`；阶段 2 全 MVP/产品刑部不在范围，产品刑部通过前工程代码 PR 不合并 |
| Master PRD | V1.0（2026-11-20 批准） |
| CORE ID | CORE-002（主）；CORE-001/003/015（支撑） |
| 项目 ID | `<待任务创建>` |
| Task ID / TaskRevision | `<待账本创建>` |
| 当前人类主责 | 大肥龙规划师（规划；无额度期间由副总管哈基米代理总管统筹，边界与权限不变）；阶段 2 全 MVP 关口签署权属待裁决 |
| 执行 Agent 身份 | 哦鲸鲸（S1-02~S1-07 本地实现负责人；阶段 2 全 MVP 未开工） |
| 关联 BugCase / FixTask | 无 |
| 创建/更新 | 2026-11-23 |

本子 PRD 定义阶段 2 首个最小切片；S1-02~S1-07 已本地实现并经工程复核，**不改权限模型、不启动真实模型/Worker/Git、未合入 `main`**。不得把“文档已写”表述为能力已实现。

## 1. 目标与真实问题

- 用户问题：当前 GUI 只能创建结构化任务，无法区分“普通讨论/查询/正式下旨”，也缺少可按幂等键复现的 TaskRevision 写入契约；容易把讨论误当命令、重复下旨产生重复任务。
- 期望结果：在已授权项目内，调用方提交明确意图；系统稳定区分讨论/查询/命令；仅“命令”创建 Task + 首个 TaskRevision。分类理由/授权依据写入 TaskEvent/审计载荷（TaskRevision 现无这两字段）；同键同归一哈希回放原响应，同键异哈希 409；首次创建不使用 revision_conflict。
- 为什么现在做：CORE-002 是阶段 2 MVP 的入口，依赖最少；先做接口/账本契约，避免在真实模型/Worker/刑部未就绪时盲写端到端。
- 不做的后果：后续 MVP 容易把自然语言讨论误派单，或缺少可审计的 TaskRevision 起点。

## 2. 范围与非目标

### 2.1 本次范围

- 定义“正式下旨/讨论/查询”分类契约与最小确定性规则（不依赖真实模型）。
- 定义命令→Task + TaskRevision 原子写入、幂等回放/冲突、审计事件和错误码；首次创建不做修订版本前置，后续 TaskPatch/RevisionCreate 的 `revision_conflict` 另述。
- 定义 API 请求/响应/拒绝契约与服务层测试计划。
- 保留现有项目隔离、任务账本、审计与 idempotency 语义。

### 2.2 明确非目标

- 不做真实 LLM 意图识别、不调付费模型、不做自然语言润色。
- 不做 GUI 新页面、不做 Worker/租约/执行器/Git/PR/刑部。
- 不新增部门/角色/权限字段，不改 Master 状态语义或发布策略。
- 不做阶段 2 MVP-A/B/C 全闭环；本切片只是入口契约。

### 2.3 受影响模块/接口/数据（计划）

- `control_plane/service.py` 任务创建/幂等/审计逻辑（后续实现）。
- 任务 API 契约与测试（后续新增）；现有 `Task`/`TaskRevision`/`TaskEvent` 数据模型仅按需扩展，不破坏旧版本。
- 不触碰 `control_plane/web`、Worker、CI 或 `Plan/`。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、受限测试员 | 分类/写入均校验 actor 与 project_id；越权 403 并审计 |
| 账本与状态语义 | 唯一事实源、TaskRevision、版本前置 | Task+Revision 同事务；同键同归一哈希回放；同键异哈希 409 `idempotency_conflict`；首次创建无 `revision_conflict` |
| Git 与合并 | 独立 Worktree/分支、M1–M3 | 本切片不改 Git；实现走独立分支，按 M2/M3 判定 |
| 独立验收 | 工部不得自批，刑部独立证据 | 本切片仅工程测试；阶段 2 全 MVP 仍需产品刑部，不以 Grok 代替 |
| 模型与额度 | D1–D4 准入、账号授权、未知额度不当无限 | 不调用模型；分类为确定性规则，不产生费用 |
| GUI/视觉 | 御金×石墨黑、状态语义独立 | 不改 GUI；输出字段供后续 GUI 使用 |
| 安全与隐私 | 不记录长期密钥、最小权限、审计 | 不接收/记录 token 值；记录 actor_id、项目、结果码 |
| 资源硬限 | CPU/RAM/磁盘/并发上限 | 不启动 Worker/实例 |

## 4. 依赖与假设

| 依赖/假设 | 当前证据 | 不成立时 |
|---|---|---|
| 阶段 1 任务账本/权限/审计可用 | `[实测]` 最终冻结 run `45111553435` / PR #4 / main 8111fec（本地引用）；`stage1_checks` | 先补账本/权限，不进入实现 |
| 现有 `Task`/`TaskRevision` 可承载首个 revision | `[实测]` 服务层/迁移 | 提交正式数据模型变更，不就地破坏 |
| 幂等键语义可复用 | `[实测]` 服务层幂等 | 先统一幂等契约 |
| 意图分类可用确定性规则 | `[实测]` S1-01 契约评审通过、S1-07 工程复核通过并复跑（`tests/stage2` 26/26，其中 23 项 ASGI + 3 项直调）；不接模型、未合入 `main`、产品刑部未验收 | 不引入模型；记录歧义并返回需澄清 |
| 产品刑部可独立验收 | `[需开发]` 未实现 | 阶段 2 全 MVP 标记受阻；本切片不冒充 |
| `create_task` 同事务创建 Task + Revision 1 | `[实测]` `service.py:create_task`：同一 `session.begin()` 内写入两者并回填 `current_revision_id/no` | 改事务边界需正式迁移/复核 |
| 幂等键语义 | `[实测]` 现有 `_idempotent` 以请求体哈希回放/冲突；intent command 另用 `intent.command:<project_id>:<actor_id>` + 归一文本哈希 | 统一幂等契约后方可实现 |
| `task.create` 角色/项目策略 | `[实测]` `ACTION_ROLES["task.create"] = {SUPREME, DEVELOPER}`；非 supreme 需项目成员且项目角色映射允许 | 改权限模型按 M3，不在本切片 |
| TaskRevision 字段 | `[实测]` 现有字段无 `classification_reason`/`authorization_basis`；`content_hash` 覆盖 title/goal/constraints/acceptance/priority/difficulty | 用 TaskEvent/审计载荷承载；若入 Revision 需迁移并重算 hash |

## 5. 功能与流程

### 5.1 正常路径与响应契约

1. 已认证 actor 在授权项目提交 `intent_text`、`project_id`、`Idempotency-Key`。
2. 分类器输出 `discussion` / `query` / `command` 与固定理由码（不输出自由文本理由）。
3. `command`：同一事务创建 Task 与 `revision_no=1` 的 TaskRevision；不派 Worker，不写“已下旨”以外的执行语义。
4. `discussion`：不创建 Task/Revision，不返回 Task ID，不派单。
5. `query`：只读查询，不创建 Task/Revision，不派单。
6. 分类歧义：`clarification_required`，不创建 Task/Revision，不返回 Task ID。
7. 首次创建**不使用** `revision_conflict`；同键同归一哈希回放原响应；同键异哈希 409 `idempotency_conflict`。

| 分支 | HTTP/status | 响应字段（最小） | 账本/派单 |
|---|---|---|---|
| command | 200 / `created` | `classification=command`、`task`、`revision`、`dispatch=false`、`read_objects=[]` | Task + Revision 1 + `task.created` 事件/审计 |
| discussion | 200 / `not_task` | `classification=discussion`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]` | 无 Task/Revision、无 Task ID、无派单 |
| query | 200 / `answered` | `classification=query`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[{"type":"task|attempt|lease","id":"…"}]`（白名单投影）、`items=[投影]` | 无写入；可达对象仅 Task 列表/详情、Attempt 详情、Lease 详情；Task 当前 Revision 按白名单包含在 Task 详情 |
| 歧义 | 200 / `clarification_required` | `classification=ambiguity`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]` | 无 Task/Revision、无 Task ID、无派单 |
| 缺字段 | 422 / `validation_error` | `classification=invalid`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]`、`reason_code` | 无任务账本写入（无 Task/Revision/TaskEvent）；可写 `intent.rejected`；无 Task ID/派单 |

命令响应中的 `task/revision` 复用现有 `_task`/`_revision` 字段；分类理由与授权依据写入 `TaskEvent`/审计载荷，**不写入 TaskRevision 当前字段**。

### 5.1.1 确定性分类规则

#### 5.1.1.1 归一化、引号与句界

1. 归一化：Unicode NFKC → 去首尾空白 → 将空格/制表符/全角空白折叠为一个半角空格；保留换行作为句界。分类与命令幂等哈希使用同一归一文本。
2. 引号扫描：从左到右配对 `"..."`、`“...”`、`‘...’`、`「...」`、`『...』`、`` `...` ``；引号内文本不参与命令/查询/讨论标记匹配。支持不同成对引号，不支持交叉嵌套；任何未闭合、错配或无法配对的引号 → 200 `clarification_required` / `unbalanced_quote`，不创建任务。
3. 句界：仅 `。`、`！`、`？`、`!`、`?` 和换行。分号（全角 `；` 经 NFKC 后为 `;`）**仅作命令字段分隔**，不作句界；命令字段可跨多个分号直到句界。第一句（到第一个句界）是命令标记唯一允许位置；后续句只用于混合/查询/讨论识别。
4. 首位前缀：第一句字符 0 可带一个称呼前缀 `陛下` 或 `总管`，后接 `[:：,，\s]*`；**不把“请”作为命令前缀**。

#### 5.1.1.2 匹配与优先级

标记按归一文本做字面匹配；ASCII 标记不区分大小写；不扩展自由词表、不做模型判断。优先级自上而下，命中即停止：

| 优先级 | 规则 | 唯一结果/理由码 | 任务行为 |
|---|---|---|---|
| 1 | 空字符串/仅空白 | 422 `empty_input` | 无 Task/Revision、无 Task ID、无派单 |
| 2 | 引号未闭合/错配/无法配对 | 200 `clarification_required` / `unbalanced_quote` | 无写入、无 Task ID |
| 3 | 创建或保留标记（派单/执行任务）只出现在引号或条件范围内，引号/条件外无此类标记 | `discussion`；若第一句为问句则 `query`，理由码 `quoted_or_conditional_command` | 无写入、无 Task ID |
| 4 | 第一句首位主动提出 `派单`/`执行任务`（引号/条件外） | 200 `clarification_required` / `not_in_slice` | 无写入、无 Task ID、无派单 |
| 5a | 创建/保留标记在引号/条件外、非首位，且同句有查询标记 | `query` / `question_marker` | 只读；无写入 |
| 5b | 创建/保留标记在引号/条件外、非首位，且同句有讨论标记 | `discussion` / `discussion_marker` | 无写入、无 Task ID |
| 5c | 创建/保留标记在引号/条件外、非首位，且无查询/讨论标记 | `discussion` / `command_not_at_start` | 无写入、无 Task ID |
| 6 | 第一句首位创建标记 + 命令字段外的查询/讨论/条件标记（含后续句） | 200 `clarification_required` / `mixed_intent` | 无写入、无 Task ID |
| 7 | 第一句首位创建标记，解析字段后缺必填项 | 422 `validation_error` / 按标题→目标→验收只报第一个：`missing_title` 或 `missing_goal` 或 `missing_acceptance` | 无写入、无 Task ID |
| 8 | 第一句首位创建标记且字段完整 | 200 `created` / `explicit_command_marker` | 创建 Task+Revision 1 |
| 9 | 明确查询标记（见 5.1.1.3） | `query` / `question_marker` | 只读；无写入 |
| 10 | 非正式祈使（`请开发/请修复/请实现` 或词表外祈使） | `discussion` / `imperative_not_explicit` | 无写入、无 Task ID |
| 11 | 普通讨论/无命令标记 | `discussion` / `discussion_marker` 或 `no_command_marker` | 无写入 |
| 12 | 仍无法唯一归类 | 200 `clarification_required` / `ambiguous` | 无写入、无 Task ID |

#### 5.1.1.3 标记与命令字段

- 创建标记（仅第一句首位有效）：`下旨`、`立案`、`创建任务`、`新建任务`。
- 保留标记：`派单`、`执行任务`。第一句首位主动提出时 → 200 `clarification_required` / `not_in_slice`，不创建、不派单；出现在引号/条件内时按 `quoted_or_conditional_command`；普通讨论中不触发任务。
- 非正式祈使：`请开发`、`请修复`、`请实现`，以及以 `请/麻烦/帮忙` 开头但不在创建词表内的祈使句；统一 `imperative_not_explicit`，不创建。
- 查询标记（仅第一句生效）：
  - 第一句末尾为 `?`/`？`（引号外最后一个非空白字符）；
  - 第一句以 `查询`、`查看`、`列出`、`有哪些`、`显示`、`请列出` 开头；
  - 第一句以 `如何`、`怎么`、`为什么`、`是否`、`能否`、`有哪些`、`在哪里` 开头。
  - **移除 `状态`、`吗` 的子串触发**；`状态` 仅可作为普通内容/命令字段值。
- 条件词：`如果`、`假设`、`假如`、`若`、`要是`，仅在第一句句首或后续句句首生效；作用域到下一个句界；作用域内的创建/保留标记不创建。
- 讨论标记：`讨论`、`建议`、`引用`、`据说`、`方案`、`风险`、`先不`、`不要执行`；只在引号外、命令字段外参与混合/讨论判断。
- 命令字段：创建标记后仅识别 `标题：`、`目标：`、`验收：`、`约束：`（中/英文冒号均可）。顶层 `;` 是字段分隔符；句界仅 `。！？!?` 和换行。字段值从标签后到下一个顶层 `;`、下一个标签或句界。
  - 字段值内的成对引号保留引号内文本、去掉外层引号；引号内的 `;`、问词、`状态` 不参与分隔/查询/混合判断；引号内未闭合按全局 `unbalanced_quote`。
  - 未加引号的句界符号会结束字段；字段值内的问词/`状态`不触发查询/混合。
  - 未知标签、重复标签或空标签值 → 422 `validation_error` / `invalid_field`。
- 必填校验顺序固定为标题 → 目标 → 验收，**只报第一个缺失**：缺标题 `missing_title`；标题有、缺目标 `missing_goal`（即使验收也缺）；标题/目标有、缺验收 `missing_acceptance`。所有 422 统一 `result_code=validation_error`。
- 混合只在“第一句首位创建标记 + 命令字段之外的查询/讨论/条件标记”时成立；命令字段正文里的问词不算混合。创建/保留标记不在首位时：有查询标记按 `query`，有讨论标记按 `discussion`，两者都没有才 `command_not_at_start`；不升级为混合。

#### 5.1.1.4 最小正负例

| 输入 | 结果 | 理由码 | 任务 |
|---|---|---|---|
| `下旨：标题：修复登录；目标：修复 500；验收：返回 200` | command | `explicit_command_marker` | 创建 |
| `请修复登录 500，目标：…，验收：…` | discussion | `imperative_not_explicit` | 不创建 |
| `我想创建任务，标题：…` | discussion | `command_not_at_start` | 不创建 |
| `我们讨论一下派单方案` | discussion | `discussion_marker` | 不创建 |
| `麻烦你开发登录功能` | discussion | `imperative_not_explicit` | 不创建 |
| `如果我说“下旨：标题：…”，会发生什么？` | query | `quoted_or_conditional_command` | 不创建 |
| `下旨：标题：修复登录；目标：分析为什么失败；验收：返回 200` | command | `explicit_command_marker` | 创建（字段内问词不误触） |
| `下旨：标题：修复登录；目标：修复 500；验收：返回 200。另外讨论风险` | clarification_required | `mixed_intent` | 不创建 |
| `下旨：标题：修复登录“`（未闭合引号） | clarification_required | `unbalanced_quote` | 不创建 |
| `任务 TASK-… 现在是什么状态？` | query | `question_marker` | 不创建 |
| `查看任务列表` | query | `question_marker` | 查询（不创建） |
| `状态` / `这是真的吗`（无问号/查询前缀） | discussion | `no_command_marker` | 不创建 |
| `""` | 422 | `empty_input` | 不创建 |
| `下旨：标题：修复登录`（目标、验收都缺） | 422 | `missing_goal` | 不创建 |
| `下旨：标题：修复登录；目标：修复 500`（缺验收） | 422 | `missing_acceptance` | 不创建 |
| `下旨：目标：修复 500；验收：返回 200`（缺标题） | 422 | `missing_title`（先报标题） | 不创建 |
| `派单：把任务交给 Worker` | clarification_required | `not_in_slice` | 不创建、不派单 |
| `执行任务：TASK-…` | clarification_required | `not_in_slice` | 不创建、不派单 |
| `下旨：标题：“修复；登录”；目标：修复 500；验收：返回 200` | command | `explicit_command_marker` | 创建（引号内分号不切分） |

扫描顺序人工推导（正例）：

1. 输入 `下旨：标题：修复登录；目标：修复 500；验收：返回 200`。
2. NFKC/裁剪/折叠空白；无引号；第一句无 `。！？!?`，分号不结束句子。
3. 第一句字符 0 为 `下旨` → 创建标记；无引号/条件外的查询/讨论标记。
4. 顶层 `;` 切分字段：`标题：修复登录`、`目标：修复 500`、`验收：返回 200`。
5. 标题/目标/验收均非空，无未知/重复标签 → command，创建 Task+Revision 1。

HTTP 语义：command 200 `created`；discussion/query 200；歧义/引号未闭合/`派单`/`执行任务` 200 `clarification_required`；校验失败统一 422 `validation_error`。任何非 command 分支不得返回 Task ID、不得派单、不得使用“已下旨”。

### 5.1.2 查询读契约

入口与授权：

- intent 入口先要求已认证 actor + 已授权 `project_id`（`project.read`；非 supreme 需项目成员）；查询使用既有读动作，**绝不使用 `task.create`**，不新增角色/权限/枚举接口。
- 两步 ID 识别，不做整段锚定：
  1. 候选 token 提取（`search`，非整段锚定）：`(?:(?i:(?<![A-Za-z0-9_-])(?:TASK|ATT|LSE|REV|EVT|AUD)-(?:[0-9A-Fa-f]{4,}(?:-[0-9A-Fa-f]{4,}){2,}|[A-Za-z]{4})(?![A-Za-z0-9_-]))|(?<![A-Za-z0-9_-])[A-Za-z]{2,10}-[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(?![A-Za-z0-9_-]))`；完整 token 边界，不从更长/坏 token 截取合法片段；成对引号内文本跳过，不提取 ID；已知前缀大小写不敏感以便抓住 `ATT-zzzz`，未知前缀只匹配完整 UUID 形状，普通连字符词不进入候选。
  2. 单 token 整串校验：`^(TASK|ATT|LSE|REV|EVT|AUD)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`（前缀大写、UUID 小写 8-4-4-4-12）。
- 候选判定：
  - 小写前缀、UUID 大小写不符、畸形分组、未知前缀 → `invalid_object_id`；只要出现一个畸形/未知候选，优先该结果，不读任何对象。
  - 全部候选格式合法且至少 2 个 → `multiple_object_ids`，不读。
  - 单个合法 `REV/EVT/AUD` → `unsupported_object_id`，不读；这些类型无单 ID 读取 API。
  - 单个合法 `TASK/ATT/LSE` → 只读该对象；即使文本含 `查询/列出` 前缀也按详情处理，不强制列表。
  - 没有任何候选 → 按无 ID 规则分流。
- 无 ID：第一句以 `列出/有哪些/查询` 开头 → 仅列出已授权项目 Task；其他无 ID 问句 → 200 `answered`、空结果，不读对象。
- ID 可来自此前已授权响应、事件或审计记录；服务端只校验格式/前缀/存在性与项目授权，**不能证明客户端来源**。
- 引号内 ID 不激活；若正文无其他候选，按无 ID 规则处理（`查询` 前缀可列 Task，其他问句空结果）。

可达查询对象（本切片结果）：

| 对象 | 输入/过滤 | 列表/详情 | 读动作 | 项目/对象绑定 | 投影字段 |
|---|---|---|---|---|---|
| Task 列表 | `project_id`（`PRJ-<uuid>`，来自授权项目）、`lifecycle_status`、`limit` 1–200、`offset`≥0 | 列表 | `task.list` | Task.project_id；非 supreme 需成员 | `id`、`project_id`、`title`、`lifecycle_status`、`execution_status`、`test_status`、`merge_status`、`build_status`、`release_status`、`acceptance_status`、`current_revision_no`、`version`、`updated_at` |
| Task 详情 | 单 `TASK-…` | 详情 | `task.read` | Task.project_id | Task 投影 + 当前 Revision 投影 |
| Task 当前 Revision | 由 Task 详情带出，不单独路由 | 子对象 | `task.read` | 经 Task.project_id | `id`、`task_id`、`revision_no`、`created_by`、`created_at`、`content_hash` |
| Attempt 详情 | 单 `ATT-…` | 详情 | `attempt.read` | Attempt.task_id→Task.project_id | `id`、`task_id`、`revision_id`、`status`、`attempt_no`、`started_at`、`finished_at`；**不返回 evidence** |
| Lease 详情 | 单 `LSE-…` | 详情 | `lease.read` | Lease.task_id→Task.project_id | `lease_id`、`task_id`、`revision_id`、`attempt_id`、`status`、`epoch`、`acquired_at`、`expires_at`、`version` |

现有 API 能力但**不属于本切片查询结果**：Revision 列表/详情（需 `task_id+revision_no`）、TaskEvent 列表、Audit 列表。它们保留既有 API/权限，不新增路由，不列入本切片测试通过项；payload/evidence 投影缺口如下。

统一响应：

| 情形 | HTTP/响应 |
|---|---|
| Task 列表/详情、Attempt/Lease 详情成功 | 200；`classification=query`、`status=answered`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[{type,id}]`、`items=[投影]`、`code=answered` |
| 无 ID 其他问句 | 200；`classification=query`、`status=answered`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]`、`code=answered_empty` |
| 入口有项目访问权，但对象不存在/越项目/越范围 | 404；精确键值 `classification=query`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]`、`code=not_found`；不含 id/title/payload/evidence |
| 入口项目访问被明确拒绝 | 403；同 404 的空键值，`code=forbidden`；不回项目/对象数据 |
| 多个/畸形/未知/不支持 ID | 200；`classification=query`、`status=clarification_required`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]`、对应 `reason_code` |

示例：

| 输入 | 结果 |
|---|---|
| `帮我看看 TASK-<uuid> 现在到哪了？` | 单 Task 详情；授权则投影，否则统一 404 |
| `查询 TASK-<uuid>` | 单 Task 详情（前缀不强制列表） |
| `查询 TASK-<uuid> 和 ATT-<uuid>` | `multiple_object_ids`；不读 |
| `查询 TASK-<uuid> 和 ATT-xyz` | `invalid_object_id`（畸形优先）；不读 |
| `查询` | 已授权项目 Task 列表 |
| `为什么失败` | 空结果；不读 |
| `TASK-<uuid>` 放在引号内且无其他候选 | 按无 ID 规则；不激活引号内 ID |

候选提取实跑样例（合成数据，使用上方实际正则）：

| 输入 | 实际候选列表 | 预期分支 |
|---|---|---|
| `帮我看看 TASK-12345678-1234-1234-1234-123456789abc 现在到哪了？` | `TASK-12345678-1234-1234-1234-123456789abc` | 单合法 TASK → 详情 |
| `查询 TASK-12345678-1234-1234-1234-123456789abc` | `TASK-12345678-1234-1234-1234-123456789abc` | 单合法 TASK → 详情（前缀不强制列表） |
| `查询 TASK-12345678-1234-1234-1234-123456789abc 和 ATT-zzzz` | `TASK-12345678-1234-1234-1234-123456789abc`、`ATT-zzzz` | 有坏候选 → `invalid_object_id`，零读取 |
| `state-of-the-art design` | `[]` | 无候选 → 无 ID 分流（非问句按 discussion，不创建） |

约束与缺口：

- 列表只返回已授权项目/对象；非 supreme 无项目时按成员项目过滤。跨项目不得返回对象、详情、结果字段或存在性。
- **现有缺口 1**：`GET /tasks/{id}`、`/attempts/{id}`、`/leases/{id}` 先 `_require` 再 `_authorize`，跨项目已存在对象 403、缺失对象 404；intent 层必须包装成统一 404/空结果，现有 GET 不改，也不得声称已修复。
- **现有缺口 2**：`REV/EVT/AUD` 单 ID 无详情 API；无 Task→Attempt/Lease 列表；intent 层不支持，不新增枚举/权限/路由。
- **现有缺口 3**：现有 `_attempt.evidence`、`_event.payload`、`_audit.payload` 返回整包；intent 层不返回 evidence，且只使用上表白名单；当前未实现投影。
- Task 事件/Audit 不属于本切片结果；Query 只写 `read_object_types`，不写对象详情。
- 不新增 `intent.read`/`query.read` 等权限；查询按既有动作执行。

### 5.1.3 TaskEvent/审计载荷与幂等

现有 `TaskRevision` 无分类/授权字段；`TaskEvent`/`AuditEvent` 的 `payload` 是现有 JSON 字段，可承载固定码，不改 TaskRevision/content_hash。以下为**计划新增**载荷，不是现存能力：

| 场景 | TaskEvent | AuditEvent | 最小固定字段 | 幂等/事务 |
|---|---|---|---|---|
| command | `task.created` | `task.created` | `classification_code=intent.command`、`reason_code`、`authorization_action=task.create`、`authorization_basis=role+project_membership`、`object_type=task`、`object_id=task_id`、`result_code=created`、`intent_text_sha256`（可选） | Task/Revision/TaskEvent/Audit/IdempotencyKey 同一事务；同键同哈希回放原响应、不新增行；同键异哈希 409 无写入 |
| discussion | 无（无 task_id） | `intent.classified` | `classification_code=intent.discussion`、`reason_code`、`authorization_action=project.read`、`authorization_basis=role+project_membership`、`object_type=intent`、`object_id=<authorized project_id>`、`result_code=not_task`、`intent_text_sha256`（可选） | 无 Task/Revision；审计单独事务；可随重试重复，不进入命令幂等 |
| query | 无 | `intent.classified` | `classification_code=intent.query`、`reason_code`、`authorization_action=project.read`、`object_type=intent`、`object_id=<authorized project_id>`、`read_object_types`、`result_code=answered`、`intent_text_sha256`（可选） | 无 Task/Revision；审计单独事务；不进入命令幂等 |
| ambiguity | 无 | `intent.classified` | `classification_code=intent.ambiguity`、`reason_code`、`authorization_action=project.read`、`object_type=intent`、`object_id=<authorized project_id>`、`result_code=clarification_required` | 无 Task/Revision、无 TASK 标识 |
| 空输入/缺字段 | 无 | `intent.rejected` | `classification_code=intent.invalid`、`reason_code`、`authorization_action=project.read`、`object_type=intent`、`object_id=<authorized project_id>`、`result_code=validation_error` | 无任务账本写入（无 Task/Revision/TaskEvent）；可写此审计；422 |
| 未认证/越权 | 无 | 既有 `auth.forbidden` | 既有审计；不回项目/对象数据 | 既有拒绝路径；不写 intent 载荷 |

命令幂等与作用域：

- 只有当前调用者通过现有 `task.create` 授权与字段校验后，才读写命令幂等；actor 取已认证身份，分类与幂等使用同一归一文本。
- intent 命令幂等 scope：`intent.command:<project_id>:<actor_id>`；哈希输入规范化为 `{"project_id": project_id, "normalized_intent_text": normalized_text}`。现有 helper 只按 scope/key 查找，因此 actor 写入 scope 本身实现调用者隔离。
- 同一 actor/project 同键同哈希才回放原响应；同键异哈希 409 `idempotency_conflict`，不新增 Task/Revision/TaskEvent/Audit/键记录。其他 actor 的同键请求互不回放；未授权或已失去创建权限的调用者在授权阶段失败，不能读取/复用任何旧回放。
- 现有直接 `POST /tasks` 继续使用 `task.create` scope 与其原 payload 哈希；**键与 scope 不跨入口复用**，老入口语义不变。intent 命令哈希固定 `{project_id, normalized_intent_text}`。若要求共享键，另立裁决。
- command 创建、TaskEvent、Audit、幂等键必须同一事务原子；原响应回放不重复写。
- 非 command 绝不查询/写入命令幂等记录；命令成功后用同一键发送讨论 → 200 `not_task`，无任务标识，任务数仍为 1。
- 合法但校验失败（422）可写 `intent.rejected` 审计；统一措辞为“无任务账本写入”（无 Task/Revision/TaskEvent）。鉴权失败走既有 `auth.forbidden`，不回项目/对象数据、不写 intent 载荷。
- 非 command 审计允许随重试重复，不新增 `intent.classify` scope。
- 不保存原始意图/token/凭据；只存可选 `intent_text_sha256` 与固定码。不改 TaskRevision/content_hash。

### 5.1.4 CORE 对照与定级

| CORE | 本切片支撑 | 证据边界 |
|---|---|---|
| CORE-002 自然语言下旨 | 主目标：讨论/查询/命令分流与 TaskRevision 1 写入 | 不接真实模型；固定规则；本地实现完成并提交 `b9246d0`；`tests/stage2` 26/26 passed，`tests/stage1`+`tests/stage2` 39/39 passed |
| CORE-001 中央任务账本 | 任务+Revision 同事务、幂等回放/冲突、审计 | 不新增账本字段；TaskRevision 不变 |
| CORE-003 多用户/项目权限 | 复用 `task.create`/读动作与项目成员策略 | 不新增角色/权限；越权 403、跨项目不泄露目标（现有详情存在性泄漏为缺口） |
| CORE-015 安全审计/应急 | 分类/授权/结果码审计载荷、最小化文本 | 不改审计 schema；投影/非命令幂等为缺口 |

定级：

- 暂定 **M2**：新增 intent 入口、确定性分类、读查询编排、JSON 审计载荷；复用现有角色与项目策略。
- **不得自行归 M2、需裁决/升级**：新增/修改角色或读权限、改变 `task.create` 全局语义、给 TaskRevision 增字段或改 `content_hash`、接真实模型、进入产品端到端 MVP 合并门禁。
- 最窄方案：缺验收条件只在 intent 命令路径返回 422，直接 `POST /tasks` 保持现有语义；如产品要求全局收紧，另立任务与裁决。
- 阶段边界：S1-02~S1-07 工程复核通过，并已在 `feat/stage2-s1-intent-ledger` 本地提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`（未合入 `main`）；`tests/stage1_worker` 27 项 `[待验证]`；阶段 2 全 MVP 未开工；产品内刑部独立验收通过前工程代码 PR 不合并；阶段 3–9 未开工。

### 5.2 失败与返工路径

- 分类歧义/未闭合引号：返回 `clarification_required`，不创建任务、不返回 Task ID、不派单。
- 缺少字段：按 §5.1.1.3 的标题→目标→验收顺序只报第一个；统一 422 `validation_error`；可写 `intent.rejected` 审计，但无任务账本写入。
- 幂等：intent command 同键同归一哈希回放原响应；同键异哈希 `409 idempotency_conflict`；非 command 同键不查/写命令幂等记录，不产生任务。
- 首次创建：不检查/不使用 `revision_conflict`；修订版本前置只适用于后续 TaskPatch/RevisionCreate。
- 后续修订并发/旧版本：`409 revision_conflict`，不覆盖；与首次创建的幂等冲突分开测试。
- 入口 `project_id` 访问被拒：403 `forbidden`，不返回项目/对象数据；已获入口项目访问权但对象越范围/不存在：intent 层统一 404 精确空结果（N-10）；两者不混淆。
- 校验失败写 `intent.rejected`（可重复），鉴权失败走既有 `auth.forbidden`；两者均无 Task/Revision/TaskEvent 任务账本写入。

### 5.3 异常恢复

- 中央短暂不可用：command 可安全重试同键同归一哈希；服务恢复后回放原响应，不重复创建。
- 非 command 重试：不进入命令幂等，审计可重复；不产生任务。
- 本切片无 Worker/租约/Git，不涉及离线执行；阶段 2 全 MVP 再覆盖。

## 6. 验收标准

### 6.1 功能验收

- [ ] 讨论/查询/歧义/空输入/缺字段不创建任务/Revision；命令创建唯一 Task + Revision 1（同一事务）。
- [ ] TaskRevision 使用现有字段（title/goal/constraints/acceptance/created_by/content_hash）；分类理由/授权依据在 TaskEvent/审计载荷，不冒充 Revision 字段。
- [ ] 分类理由只使用固定码，不依赖自由文本/模型；命令字段正文问词不误触查询。
- [ ] command 同键同归一哈希回放原响应；同键异哈希 409 `idempotency_conflict`；非 command 同键不创建任务、不查/写命令幂等。
- [ ] intent 命令 scope 含 actor；其他 actor 同键不回放，未授权/失去 task.create 的调用者不能读取旧回放。
- [ ] 查询仅读取授权项目内可达对象：Task 列表/详情（含当前 Revision 投影）、Attempt 详情、Lease 详情；无 ID 列表只列 Task；404 精确键值为空且无 id/title/payload/evidence。
- [ ] TaskEvent/审计只含必要安全白名单；Attempt evidence 不返回；非命令审计 object_type=intent/object_id=项目 ID。

### 6.2 异常/边界/负向验收

- [ ] 未认证 401；入口 `project_id` 访问被拒 403 `forbidden`；对象越范围/不存在按 N-10 的 404 精确空结果；两者不混淆。
- [ ] 空输入 422 `empty_input`；缺字段按标题→目标→验收顺序只报第一个；无任务账本写入。
- [ ] 非正式祈使（请开发/请修复/请实现/词表外祈使）不创建；`reason_code=imperative_not_explicit`。
- [ ] 非句首“创建任务”不创建；`reason_code=command_not_at_start`。
- [ ] 第一句首位 `派单`/`执行任务` → 200 `clarification_required`/`not_in_slice`；不创建、不派单。
- [ ] 未闭合/错配引号 200 `clarification_required`/`unbalanced_quote`；不创建。
- [ ] 引号/条件中的命令不创建；`quoted_or_conditional_command`。
- [ ] 第一句首位命令 + 字段外讨论/查询标记 → `mixed_intent`；命令字段内问词不误触。
- [ ] 有效 + 畸形 ID → `invalid_object_id`；两个合法 ID → `multiple_object_ids`；单个 REV/EVT/AUD → `unsupported_object_id`；均不读。
- [ ] 无 ID“列出/有哪些/查询”仅列已授权 Task；其他无 ID 问句返回空结果；引号内 ID 不激活。
- [ ] intent 详情越项目/不存在：404 精确键值 `classification=query/task=null/revision=null/dispatch=false/read_objects=[]/items=[]/code=not_found`，无 id/title/payload/evidence；入口项目访问拒绝 403；旧 GET 不改。
- [ ] 同键不同哈希 409 `idempotency_conflict`；首次创建不出现 `revision_conflict`；后续 TaskPatch/RevisionCreate 旧版本 409 单独覆盖。
- [ ] 命令成功后同键发送讨论：200 `not_task`、无任务标识、任务数仍为 1。
- [ ] 失败不显示“已下旨/已完成”；讨论/查询/歧义无 Task ID、无派单。

### 6.3 工程证据标准

```text
Task ID → TaskRevision → TaskEvent/审计 → 测试退出码
（本切片无 Worker/租约/Git；阶段 2 全 MVP 再接 Attempt/Git/Review/Merge）
```

- 已复跑测试：Grok 执行 `python -B -m pytest -p no:cacheprovider tests/stage2 -v` 26/26 passed；其中 23 项走 ASGI、3 项为分类器/候选提取直接调用；哈基米执行 `tests/stage1`+`tests/stage2` 39/39 passed。`tests/stage1_worker` 27 项 `[待验证]`；产品刑部未验收。
- 证据路径：`docs/reports/stage2/` 与脱敏日志（未来）。
- 审查：工程复核 Grok；产品刑部未实现前不冒充。

## 7. 风险与未决

| 风险/未决 | 影响 | 责任 | 处理阶段 |
|---|---|---|---|
| 分类规则歧义 | 误判命令/讨论 | 开发/规划 | 首切片设计评审 |
| 新接口触碰权限模型 | 可能升级 M3 | 规划/所有者 | 准入前按实质定级，不强行 M2 |
| 产品刑部缺失 | 阶段 2 全 MVP 无法独立验收 | 组织/治理 | 最小刑部或标受阻 |
| 真实模型/额度 | 本切片不调用；后续需授权 | 所有者 | 阶段 2 后续 |
| 账本契约变更 | 影响阶段 1 兼容 | 开发/复核 | 正式 TaskRevision/迁移评审 |
| TaskRevision 字段扩展 | 分类/授权依据若需入 Revision，将影响 content_hash、迁移与旧数据 | 开发/复核 | 首切片用审计载荷；扩展另立迁移 |
| 读 API 缺口 | Attempt/Lease 无列表、REV/EVT/AUD 无单 ID 详情、详情存在性泄漏、payload/evidence 未投影 | 开发/复核 | intent 层统一空结果/白名单；不新增权限 |
| intent 命令幂等 scope | 与直接 `POST /tasks` 的 `task.create` scope 不共享键；需单独验证回放/冲突 | 开发/复核 | 首切片用 `intent.command:<project_id>:<actor_id>`；共享键需裁决 |
| 非命令审计重复 | 重试可重复写 `intent.classified`；不新增 classify 幂等 | 开发/复核 | 接受重复或另立 scope（待裁决） |
| 已知前缀五字母畸形片段 | 如 `TASK-abcde` 未必成为候选，属防御观察；本批按审定定义/示例实现 | 复核 | 后续版本扩展候选规则，本批不改 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码/文档/构建 | `control_plane/intent.py`（新）、`control_plane/api.py`、`control_plane/schemas.py`、`tests/stage2/`（新）；本地提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`（6 files changed, 1438 insertions） |
| 测试与结果 | Grok S1-07 复跑 `tests/stage2` 26/26 passed（其中 23 项走 ASGI、3 项为分类器/候选提取直接调用；5.19s，EXIT=0）；哈基米复跑 `tests/stage1`+`tests/stage2` 39/39 passed（7.28s，EXIT=0）；`stage1_checks`/`unittest` 25/`verify_stage0`/`git diff --check` EXIT=0；服务层临时 SQLite 冒烟通过命令/回放/查询/并发/权限回收 |
| 合并链接/SHA | 本地提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`；未推送、未开 PR、未合入 `main`；产品刑部独立验收通过前工程代码 PR 不合并 |
| 未完成项 | `tests/stage1_worker` 27 项 `[待验证]`；产品刑部独立验收、阶段 2 全 MVP |
| 阻塞原因 | `tests/stage1_worker` 本地 TCP 用例被沙箱代理拦截；产品刑部/真实模型/Worker 未就绪 |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿 | 待准入；不启动编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 记录 S1-02~S1-06 本地开发准入、Grok S1-01 复审通过、授权与受限 | 仅本地实现/自测；全 MVP/PR 合并除外 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 记录本地实现、首轮靶向 7/2、两处修复与服务层/基础证据 | 靶向 pytest 待复跑；HTTP 未实测 |
| v0.4 | 2026-11-23 | 哦鲸鲸 | 记录 S1-07 Grok 工程复核通过、本地提交 `b9246d0`、26/26 与 39/39 实测、stage1_worker 待验证；同步 §8 交付记录 | 截至当时的状态：未合入 main、产品刑部通过前不合并；S1 后续随 PR #10 `ebbdb8c` 合入 `main`，但该合入不等于产品验收 |

## 10. 准入检查（编码前）

- [x] CORE-002 有效且未被过期基线覆盖
- [x] 权限/项目隔离/账本契约确认无 M3 冲突
- [x] 非目标明确，未扩大产品范围
- [x] 正常/失败/负向验收可执行
- [x] 证据链可采集
- [x] 产品刑部/阶段 2 全 MVP 依赖已记录

## 11. 批准与交接

| 角色 | 姓名/Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师 | 2026-11-23 批准 S1-02~S1-06 本地实现与自测；CORE-002 主，CORE-001/003/015 支撑；沿用项目/RBAC/账本/content_hash；M2 | 2026-11-23 |
| 独立审查 | Grok | S1-01 第三次返工复审通过 | 2026-11-23 |
| 授权依据 | 所有者《全项目自主研发授权与执行总指令 V1.0》 | 仅本地实现；产品刑部、阶段 2 全 MVP、PR 合并除外 | 2026-11-23 |
| 受限依赖 | 产品刑部 / 真实模型 / 真实 Worker/Git | 仍受限；本批不接入、不冒充 | 2026-11-23 |
