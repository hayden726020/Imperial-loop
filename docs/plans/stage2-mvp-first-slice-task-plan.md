# 阶段 2 MVP 首切片任务计划

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.4（S1-02~S1-07 工程复核通过；本地提交 `b9246d0`） |
| 日期 | 2026-11-23 |
| 关联子 PRD | [正式下旨、讨论分流与 TaskRevision 写入契约](stage2-mvp-first-slice-sub-prd.md) |
| 关联 CORE | CORE-002（主）；CORE-001/003/015（支撑） |
| 基线 | 本地 `main` `8111fec`（远端未复核） |
| 风险级 | 暂定 M2（工程接口/账本）；若修改权限模型/核心状态语义，按实质升 M3 |
| 当前状态 | S1-02~S1-06 已本地实现并提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`；S1-07 Grok 独立工程复核通过；未合入 `main`；`tests/stage1_worker` 27 项本地 TCP 用例 `[待验证]`；产品刑部通过前工程代码 PR 不合并 |

## 1. 切片目标与完成定义

在独立分支实现“意图分类 + 命令创建 Task/TaskRevision”的最小可验证契约，不接真实模型/Worker/Git，不改变权限模型。完成定义：

- 固定分类规则/理由码、查询读契约、TaskEvent/审计载荷形成可评审材料。
- 讨论/查询/歧义/空输入/缺字段无任务写入、无 Task ID、无派单；查询不复用 `task.create`。
- 同键同归一哈希回放原响应；同键异哈希 409 `idempotency_conflict`；首次创建不使用 `revision_conflict`；非 command 不查/写命令幂等。
- 命令幂等 scope 含 actor：`intent.command:<project_id>:<actor_id>`；其他 actor 同键不回放，未授权/失去创建权限不能拿到旧回放。
- TaskRevision 现字段不含分类理由/授权依据；用 TaskEvent/审计载荷承载，若入 Revision 另立迁移并重算 content_hash。
- 既有阶段 1 账本/权限/审计契约不退化。
- 工程复核通过；阶段 2 全 MVP 的产品刑部依赖仍单独保留。

### 1.1 当前项状态（2026-11-23）

| 项 | 状态 | 证据/限制 |
|---|---|---|
| S1-02 字段映射/兼容 | 实现完成 | Task+Revision 同事务；TaskRevision/content_hash 未改；服务层冒烟通过 |
| S1-03 分类器 | 实现完成 | 分类样例与候选提取脚本通过；`tests/stage2` 26/26 passed（23 项 ASGI + 3 项分类器/候选提取直调） |
| S1-04 原子写入/幂等 | 实现完成 | 服务层：命令/回放/冲突/非命令同键；同键并发同 Task；权限回收后 403；五类记录全回滚；恢复仍鉴权 |
| S1-05 API/鉴权 | 实现完成 | 新增 `/api/v1/intents`；Grok 复跑 `tests/stage2` 26/26 passed（其中 23 项走 ASGI、3 项为分类器与候选提取直接调用）；哈基米复跑 `tests/stage1`+`tests/stage2` 39/39 passed |
| S1-06 回归/证据 | 完成 | `tests/stage2` 分类/查询/幂等/权限/并发/兼容/回滚/恢复用例；26/26（23 ASGI + 3 直调）、39/39 passed；`tests/stage1_worker` 27 项 `[待验证]` |
| S1-07 独立工程复核 | 通过 | Grok 只读复核：`tests/stage2` 26/26 passed（23 ASGI + 3 直调），5.19s，EXIT=0；哈基米 `tests/stage1`+`tests/stage2` 39/39 passed，7.28s，EXIT=0 |
| S1-08 覆盖矩阵/交付记录回填 | 完成（待复审） | 本文件 v0.4 与补充协议/子 PRD/路线图/AGENTS/覆盖矩阵同步；治理树待 Grok 增量复审后提交 |

## 2. 任务分解

| ID | 任务 | 依赖 | 产出 | 验证/证据 | 责任 |
|---|---|---|---|---|---|
| S1-01 | 契约评审：分类规则/优先级/理由码、请求/响应/错误码、查询读契约、TaskEvent/审计载荷、幂等语义 | 子 PRD 准入 | 可评审契约材料/OpenAPI 草案 | 评审记录；与 CORE-002/001/003/015 对照 | 哦鲸鲸 + 大肥龙规划师 |
| S1-02 | 数据/账本映射：Task、TaskRevision、TaskEvent/AuditEvent 字段与迁移影响 | S1-01 | 字段映射与审计载荷方案；TaskRevision 扩展/content_hash 影响；读投影缺口 | 阶段 1 兼容检查；旧数据回放计划 | 哦鲸鲸 |
| S1-03 | 确定性分类器：discussion/query/command + 固定理由码 | S1-01 | 纯函数/服务层实现 | 单测覆盖歧义、空输入、跨项目 | 哦鲸鲸 |
| S1-04 | 原子写入：命令→Task+Revision+审计+幂等 | S1-02/S1-03 | 服务层实现 | 成功、同键同归一哈希回放、同键异哈希 409、非命令同键不查命令幂等、actor 隔离、事务回滚 | 哦鲸鲸 |
| S1-05 | API 与鉴权：401/403/422/409 真实响应 | S1-04 | API 路由/错误契约 | HTTP 测试；跨项目/无权；409 幂等冲突；422 细分；后续 revision_conflict 另测 | 哦鲸鲸 |
| S1-06 | 分类/幂等/查询/审计/恢复测试集 | S1-03~05 | `tests/stage2` 用例 | 全量 pytest + 失败保留；无跳过；跨项目不泄露 | 哦鲸鲸 |
| S1-07 | 独立工程复核 | S1-06 | Grok 只读复核记录 | diff、命令、退出码、证据一致 | Grok |
| S1-08 | 覆盖矩阵/交付记录回填 | S1-07 | 文档与证据索引 | CORE-002 状态、未完成项、风险 | 大肥龙规划师 |

## 3. 计划验收命令（实现后）

```text
python -m pytest tests/stage2 -q
python scripts/stage1_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
git diff --check
```

以上为计划命令；S1-02~S1-07 实施后的实测证据见 §6；`tests/stage1_worker` 27 项本地 TCP 用例仍 `[待验证]`；不得以“计划命令”冒充证据。

## 4. 关键验收用例（计划）

| 编号 | 输入 | 期望 | 证据 |
|---|---|---|---|
| A-01 | 普通讨论文本 | `discussion`；无 Task/Revision/Task ID；无派单 | 响应码、账本计数 0、审计 |
| A-02 | 自然语言带单 Task ID | `query`；授权 Task 详情投影；无新 Task ID | 响应、`read_objects`、账本计数 0 |
| A-03 | 第一句首位正式命令 + 分号字段标题/目标/验收 | 同事务创建 Task + Revision 1；`created` | Task/Revision ID、事件 |
| A-04 | 同键同归一哈希重复 | 回放原响应；不重复任务 | 两次响应、计数 1 |
| A-05 | 正式命令字段正文含问词 | 仍 command；无查询/无混合 | 响应、事件 |
| A-06 | 无 ID“列出/有哪些/查询” | 仅授权项目 Task 列表；无新 Task ID | 响应、`read_objects` |
| A-07 | 引号/条件中的正式命令 | 不创建；`quoted_or_conditional_command` | 响应、计数 0 |
| A-08 | 第一句首位命令 + 字段外讨论/查询 | `clarification_required`/`mixed_intent`；不创建 | 响应、计数 0 |
| A-09 | 命令 TaskEvent/审计载荷 | 仅白名单：分类/理由/授权/结果/对象关联/hash；无原文/token | 事件/审计 JSON |
| A-10 | 可达查询投影 | Task 列表/详情（含当前 Revision）、Attempt、Lease 仅白名单；evidence/payload 不返回 | 响应字段 |
| A-11 | `查询 + 单 Task ID` | 200；按 Task 详情处理，不强制列表；前缀不改变对象分流 | 响应、`read_objects` |
| N-01 | 未认证 | 401 | 响应/审计 |
| N-02 | 入口 `project_id` 访问被拒 | 403 `forbidden`；不泄露项目/对象数据；不得与对象越范围 404 混淆 | 响应/审计 |
| N-03 | 缺目标或缺验收 | 422 `validation_error`；`missing_goal`/`missing_acceptance`；不创建 | 响应/计数 0 |
| N-04 | 同键不同归一哈希 | 409 `idempotency_conflict`；无 Task/Revision/事件/审计/键写入 | 响应/计数/审计 |
| N-05 | 歧义输入 | `clarification_required`；无 Task ID/派单 | 响应/计数 0 |
| N-06 | 后续 TaskPatch/RevisionCreate 旧版本 | 409 `revision_conflict`；与首次创建分开 | 响应/版本 |
| N-07 | 引号/条件中的“创建任务” | 不创建；`quoted_or_conditional_command` | 响应/计数 0 |
| N-08 | 空输入/仅空白 | 422 `empty_input`；不创建 | 响应/计数 0 |
| N-09 | 仅缺验收 | 422 `missing_acceptance`；不创建 | 响应/计数 0 |
| N-10 | intent 层越项目/不存在 TASK/ATT/LSE | 404；`classification=query`、`task=null`、`revision=null`、`dispatch=false`、`read_objects=[]`、`items=[]`、`code=not_found`；无 id/title/payload/evidence | 响应/审计 |
| N-11 | 查询越权 | 不借 `task.create`；不新增 Task；按对应读动作拒绝 | 响应/账本计数/审计 |
| N-12 | Attempt evidence / payload 投影 | Attempt 不返回 evidence；Task 详情当前 Revision 按白名单；不可达 Event/Audit 不作本切片结果 | 响应字段 |
| N-13 | 提供标题，目标与验收都缺 | 422 `missing_goal`（标题→目标→验收只报第一个）；不创建 | 响应/计数 0 |
| N-14 | 未闭合/错配引号 | 200 `clarification_required`/`unbalanced_quote`；不创建 | 响应/计数 0 |
| N-15 | 非正式/词表外祈使 | `discussion`/`imperative_not_explicit`；不创建 | 响应/计数 0 |
| N-16 | 非句首“创建任务” | `discussion`/`command_not_at_start`；不创建 | 响应/计数 0 |
| N-17 | `状态`/`吗` 无问号或查询前缀 | `discussion`；不误判 query；不创建 | 响应/计数 0 |
| N-18 | 有效 + 畸形 ID | `invalid_object_id` 优先；不读任何对象 | 响应/`read_objects` |
| N-21 | 两个格式合法 ID | `multiple_object_ids`；不读 | 响应/`read_objects` |
| N-22 | 单个 REV/EVT/AUD | `unsupported_object_id`；不读 | 响应/`read_objects` |
| N-23 | actor A 成功后 actor B 同键同文本 | 不回放 A 的结果；B 按自身授权创建/拒绝，无跨 actor 回放 | 响应/任务数/键 |
| N-24 | 未授权/失去 task.create 的调用者同键重放 | 403/拒绝；不读旧回放、不新增任务 | 响应/任务数/审计 |
| N-25 | `下旨：`（标题/目标/验收全缺） | 422 `missing_title`（只报第一个）；不创建 | 响应/计数 0 |
| N-26 | 第一句首位 `派单`/`执行任务` | 200 `clarification_required`/`not_in_slice`；不创建、不派单 | 响应/任务数/审计 |
| N-27 | 普通讨论含“派单/创建任务” | `discussion`；不创建、不派单 | 响应/计数 0 |
| N-19 | 无 ID 的其他问句 | `answered`、空结果、`read_objects=[]`；不读对象 | 响应 |
| N-20 | 命令成功后同键发送讨论 | 200 `not_task`；无任务标识；任务数仍 1 | 响应/计数/审计 |

## 5. 依赖与阻塞

| 依赖 | 当前状态 | 阻塞处理 |
|---|---|---|
| 阶段 1 账本/权限/审计 | `[实测]` W12 最终冻结 run `45111553435` / PR #4 / main 8111fec（本地引用） | 不回退既有断言；改动需兼容 |
| `task.create` 角色/项目策略 | `[实测]` supreme_governor/developer + 项目成员策略 | 若改权限/项目策略，按 M3 特别审批 |
| 确定性分类规则评审 | `[实测]` S1-01 契约评审通过、S1-07 工程复核通过（未合入 `main`，产品刑部未验收） | 不接模型；本地实现已提交 `b9246d0` |
| M2/M3 定级 | 暂定 M2 | 若动权限/核心语义，升 M3 特别审批 |
| 产品刑部 | `[需开发]` | 本切片仅工程测试；阶段 2 全 MVP 不得冒充 |
| 现有读 API 缺口 | Attempt/Lease 无列表；REV/EVT/AUD 单 ID 无详情；详情存在性/ payload/evidence 投影缺口 | 不新增权限；intent 层统一空结果/白名单 |
| intent 命令幂等 | 与直接 `POST /tasks` 的 `task.create` scope 不共享键；使用 `intent.command:<project_id>:<actor_id>` | 共享键需裁决；老入口不改 |
| 真实模型/Worker/Git | 本切片不使用 | 后续切片单独准备 |

### 5.1 CORE 对照、定级与准入

| CORE | 本切片支撑 | 验证边界 |
|---|---|---|
| CORE-002 自然语言下旨 | 讨论/查询/命令分流、固定理由码、命令创建 TaskRevision 1 | 不接真实模型；本地实现并提交 `b9246d0`；`tests/stage2` 26/26 passed（23 ASGI + 3 直调），`tests/stage1`+`tests/stage2` 39/39 passed |
| CORE-001 中央任务账本 | 同事务 Task+Revision、幂等回放/冲突、TaskEvent/Audit | 不新增账本字段；TaskRevision/content_hash 不变 |
| CORE-003 多用户/项目权限 | 复用 `task.create`/读动作与项目成员策略 | 不新增角色/读权限；跨项目存在性泄漏为现有缺口 |
| CORE-015 安全审计/应急 | 固定分类/授权/结果码审计、最小化文本 | 不改审计 schema；投影/非命令幂等为缺口 |

定级：

- 暂定 **M2**：intent 入口、确定性分类、读查询编排、JSON 审计载荷；复用现有角色/项目策略。
- **需裁决或升 M3**：新增/修改角色或读权限、改变 `task.create` 全局语义、TaskRevision 增字段/改 `content_hash`、接真实模型、产品端到端 MVP 合并。
- 最窄方案：缺验收只在 intent 命令路径 422，直接 `POST /tasks` 不变；新增读权限一律不做，先报告缺口。

准入检查（编码前）：

- [x] S1-01 契约材料经规划师/Grok 评审
- [x] 分类规则/优先级/理由码与正负例冻结
- [x] 查询对象/ID/读动作/项目绑定/字段投影确认
- [x] TaskEvent/Audit 载荷、事务与幂等行为确认
- [x] 不新增角色/权限；跨项目存在性/投影缺口有明确实现方案或标记受阻
- [x] TaskRevision/content_hash 不变；若需变更另立任务
- [x] 产品刑部门禁仍保留；阶段 2 工程代码 PR 不提前合并

## 6. 证据与归档

- 代码/测试：`control_plane/intent.py`（新）、`control_plane/api.py`、`control_plane/schemas.py`、`tests/stage2/`（新）；本地提交 `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89`（6 files changed, 1438 insertions）。
- 服务层证据：命令 Task+Revision1/回放/冲突/非命令同键/查询详情/权限回收 403/同键并发同 Task/五类记录全回滚/恢复仍鉴权；临时 SQLite。
- 靶向测试：Grok 复跑 `python -B -m pytest -p no:cacheprovider tests/stage2 -v` 为 26/26 passed（其中 23 项走 ASGI、3 项为分类器与候选提取直接调用），5.19s，EXIT=0；哈基米复跑 `tests/stage1`+`tests/stage2` 为 39/39 passed，7.28s，EXIT=0。
- 基础回归：`stage1_checks` EXIT=0、`unittest` 25 OK、`verify_stage0` PASS、`git diff --check` EXIT=0。
- 未验证项：`tests/stage1_worker` 27 个本地 TCP 用例在沙箱被代理拦截，标 `[待验证]`。
- 非阻断后续项：幂等恢复补 `isinstance(exc.orig, sqlite3.IntegrityError)`。
- 独立复核：Grok S1-07 工程复核通过；不与开发同实例，不计产品刑部。
- 合并门禁：产品内刑部独立验收通过前，工程代码 PR 不合并；当前未合入 `main`。
- 阶段关口：按 §13.5 五项表；未满足不预填通过。

## 7. 明确不做

- 不改 DS Bot 本体/模型配置/DSH 核心。
- 不接付费模型、不启动 Worker/浏览器/服务、不触发 CI。
- 工程代码分支 `feat/stage2-s1-intent-ledger` 不推送、不开 PR、不合并（产品刑部独立验收通过前不合并）；纯文档/规划 PR 另按 M1 门禁执行。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 |
|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿；未开工 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 记录 S1-02~S1-06 本地准入（大肥龙规划师批准；Grok S1-01 复审通过；所有者 V1.0 授权） | 仅本地实现/自测；产品刑部/全 MVP/PR 合并除外 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 记录 S1-02~S1-06 本地实现、首轮靶向 7/2、两处修复与服务层/基础证据 | 靶向 pytest 待复跑；HTTP 未实测 |
| v0.4 | 2026-11-23 | 哦鲸鲸 | 记录 S1-07 Grok 独立工程复核通过、本地提交 `b9246d0`、26/26（23 ASGI + 3 直调）与 39/39 实测、stage1_worker 待验证 | 截至当时的状态：未合入 main、产品刑部通过前不合并；S1 后续随 PR #10 `ebbdb8c` 合入 `main`，但该合入不等于产品验收 |
