# Phase 7 GUI 与全系统工程验收最小契约（P7-S0 · FROZEN）

- **状态**：`FROZEN`（2026-12-13 经 `grok` 第 2 轮独立只读复审 PASS，`P0=0, P1=0, P2=0`，原审定稿 R3b SHA-256 `737660712b3da7b907236b9d6438a4d20479d2f0cde5c70e028846edb7bb684c`；总管仅执行状态切换为 `FROZEN` 并登记 `docs/governance/BASELINE_MANIFEST.json`，未改动任何技术契约条文与 DDL）
- **基线**：C35 `e7d0d857eb05b11204413952aeeee6ff6e124434`（分支 `v2.2-migration`，迁移工作树）
- **日期**：2026-12-13
- **性质**：Phase 7 接口先行冻结件。本轮只冻结契约与验收矩阵，**零业务代码、零迁移落盘、零测试改动、零提交、零推送**。

---

## 0. 文档控制、权威依据、继承约束与五态证据标签

### 0.1 权威顺序与基线绑定

1. 合法治理者授权与已确认决议（V3.1 自主研发总授权、ADR-08_FINAL、ADR-09_FINAL）
2. Master PRD V2.2（`Plan/Imperial_Harness_Master_PRD_V2.2(1).docx`）
3. Engineering Roadmap V2.2（`Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx`）
4. 本契约与既有各阶段冻结契约
5. 子 PRD / 技术设计
6. Agent 即时计划与聊天输出

基线绑定：本契约以 C35 提交 `e7d0d857eb05b11204413952aeeee6ff6e124434` 为唯一代码与文档基线。「Phase 7 前冻结 GUI 原型与完整验收矩阵」是 **Phase 7 进入前置（接口先行）**，由本文件承接，而非 Phase 6 工程退出条件。ADR-09 真实 GitHub `main` 外部分支保护证据已随 C35 提交入库；本地远程跟踪引用 `origin/v2.2-migration` 与 HEAD 一致（`[实测]`）；千巡的远端 `ls-remote` 与 HTTP 200 证据维持 `[文档依据·未实测]`；基线 C35 中的 `docs/progress/PROJECT_STATE.md` 在总管后续改写并完成治理核证前，Phase 6 工程退出仍保持 `blocked`。

### 0.2 权威依据清单

- `Plan/Imperial_Harness_Master_PRD_V2.2(1).docx`：§9 `GUI-001`–`GUI-018`、`E2E-GUI-A/B/C`、`GUI-P0/P1/P2`；§10–11 `CORE-001`–`020`；§12–14 `E2E-A`–`H` 与验收门禁。
- `Plan/Imperial_Harness_Engineering_Roadmap_V2.2.docx`：Phase 7 范围、接口先行、退出证据。
- `docs/adr/ADR-08_FINAL.md`：§4 Human Simplicity、5 主导航、`DeliverySummary`、三层风险分离；§5.2 两档模块边界；§5.4 不引入基础设施。
- `docs/adr/ADR-09_FINAL.md`：外部分支保护门禁阶段归属。
- `docs/standards/v2.2-coverage-matrix.md`：CORE / E2E 覆盖矩阵体例。
- `docs/contracts/phase2-runtime-gui-p0-contracts.md`：§4 GUI-P0 五项最小闭环入口、`DeliverySummary`。
- `docs/contracts/phase3-event-communication-contracts.md`：`router_inbox` 单套消息系统、Thread / Subscription / Reference。
- `docs/contracts/phase4-memory-context-contracts.md`：Inline & Spill、检查点、Session 轮转。
- `docs/contracts/phase5-autonomy-selfhealing-contracts.md`：Watchdog、接力、无主升级。
- `docs/contracts/phase6-governance-delivery-contracts.md`：工作量与交付账本、M/R 门禁、工具授权。
- 现行代码真相：`migrations/001`–`022`、`control_plane/api.py`、`control_plane/schemas.py`、`control_plane/service.py`、`control_plane/events.py`、`control_plane/memory.py`、`control_plane/autonomy.py`、`control_plane/watchdog.py`、`control_plane/bugs.py`、`control_plane/release.py`、`control_plane/knowledge.py`、`control_plane/tools.py`、`control_plane/org_governance.py`、`control_plane/router_runtime.py`、`control_plane/worker/`、`control_plane/web/{index.html,app.js,styles.css}`、`tests/test_phase2_gui_p0.py`、`tests/stage1_gui_v02/`。

### 0.3 继承约束（不可放宽）

1. **纯静态前端**：全部页面为 HTML/CSS/Vanilla JS，托管于 `control_plane/web/`，**零 Node / TypeScript 构建链、零 npm 依赖、零外部 CDN**（ADR-08 §5.4）。不得引入 React/Vue/Svelte、打包器、TS 编译器或运行时热卸载。
2. **单套事实源**：`tasks` / `task_revisions` / `task_events` / `execution_attempts` / `router_inbox` / `audit_events` 为唯一账本与事件真相源；GUI 只做投影，不得由前端自行推导「完成」「已合并」「已发布」。
3. **单套权限体系**：`ACTION_ROLES` + `ProjectMembership.project_role` + `PROJECT_ROLE_CAP` + `task_mandates` 交集；不新建第二套 RBAC，不新增审批 Agent。
4. **单套消息系统**：群聊消息复用 `router_inbox`，正文经 `payload_ref` 指向 Inline/Spill 存储；禁止新建第二套消息表或消息总线（ADR-08 §2.4、Phase 2 契约 §1.2）。
5. **内部核心模块**（`Ledger`、`RBAC / Mandate`、`Budget`、`Lease / Fencing`、`Scheduler`、`Event Engine`、`Memory Engine`、`Watchdog`、`Merge Gate`）为标准 Python 包结构，**禁止 `Protocol` / `ABC` / `ABCMeta`**；仅 5 类外部适配边界允许显式接口（ADR-08 §5.2）。
6. **事务纪律**：零嵌套写事务；禁止在持有 SQLite 写锁期间开第二连接写审计；拒绝审计在退出写锁后独立落账。
7. **历史不可改写**：`001`–`022` 任何字节零改动；`Plan/` 批准基线、`docs/progress/PROJECT_STATE.md`、`docs/governance/BASELINE_MANIFEST.json` 不由本契约改动。
8. **诚实边界**：未实测不标通过；不得以静态截图、Mock 数据、局部服务测试或本地绿灯冒充产品验收。

### 0.4 本轮「冻结」与「非冻结」边界

| 类别 | 内容 | 本轮状态 |
| --- | --- | --- |
| 冻结 | GUI-001–018 与 CORE-001–020 映射、验收红线、信息架构、视觉令牌 | 本文件冻结 |
| 冻结 | 唯一新增迁移 `023` 的完整 DDL 蓝图与对象清单 | 本文件冻结（不落盘 `.sql`；`TR-P7-MIGRATION-ASSERTIONS-001` 已签发于 `docs/plans/phase0-phase1-contract-prep.md`，`023` 待 P7-S1 按白名单落盘，此前迁移计数保持 22） |
| 冻结 | 新增路由、`ACTION_ROLES`、Schema、错误码、权限与 404 隔离规则 | 本文件冻结 |
| 冻结 | DOM 契约、`data-testid` 命名、六种强制状态、键盘与焦点规则 | 本文件冻结 |
| 冻结 | 原子切片 P7-S1..S8、1:1 TDD 用例 ID、退出门禁 | 本文件冻结 |
| 非冻结 | 真实像素值、动效时长、具体图标资产、分页默认条数 | 由 GUI 子 PRD / P7 实现阶段实测后冻结 |
| 非冻结 | 真实外部 KMS、生产部署、真实供应商计费、多物理机断电 | 本阶段保持 `[暂不可行]` / `[待验证]` |

### 0.5 五态证据标签（全文强制）

| 标签 | 含义 |
| --- | --- |
| `[实测]` | 在当前机器或当前会话实际执行并观察到结果 |
| `[文档依据·未实测]` | 来自官方文档、仓库说明或基线文档，未在本机验证 |
| `[需开发]` | 当前不具备，需要在 Phase 7 实现 |
| `[暂不可行]` | 现有约束或许可下不能按目标方式使用 |
| `[待验证]` | 信息不足或验证被阻塞，不能下结论 |

本文中凡 Phase 7 新增能力，除已注明基线实测项外，统一标 `[需开发]`。

### 0.6 诚实边界（必须与实现同步保留）

- GH006 直推 `main` / 强推的服务端行为保持 `[待验证]`；认证只读 `GET /branches/main/protection` HTTP 200 只证明**读取到**保护配置，不等于已实测拒绝直推或强推。
- PR #34 未合并；`mergeable_state=clean` 不作为放行依据。
- Phase 6 **产品级独立验收尚未完成**；Phase 7 工程退出亦不等于产品验收通过。
- 真实 KMS、真实生产部署、真实 MCP 供应商计费、真实多物理机并发与断电休眠、`TD-P0-GIT-001`（容器层 `git init` 不得以宿主 linked worktree 冒充）保持既有标签。
- 集中试用反馈与最终裁决属 Phase 8，不因 Phase 7 完成而提前宣称最终达标。

---

## 1. GUI-001–018 全量映射、CORE-001–020 回归范围与信息架构冻结

### 1.1 `GUI-001`–`GUI-018` 逐条映射（冻结）

| GUI | PRD 验收要点 | 既有 Phase 1–6 后端能力 | Phase 7 增量 | 关联 CORE | 标签 |
| --- | --- | --- | --- | --- | --- |
| `GUI-001` | 工作台/群聊/任务中台三视图；同一任务同 ID、Revision、状态；刷新重连不生成第二条任务 | `tasks` / `task_revisions` / `task_events`；`GET /tasks/{task_id}`；`POST /intents` 幂等 | 统一三视图投影、跨视图一致性校验接口、客户端幂等键持久化 | CORE-001 / 002 / 012 | `[需开发]` |
| `GUI-002` | 导航与功能域；原消息可回溯任务/节点/Agent/证据；无权限对象不出现在列表、搜索、深链接 | 各域读接口已有，但无统一导航与统一授权过滤层 | 5 主导航 + 3 次级域；统一 `scope_guard` 过滤；搜索/深链接 404 统一 | CORE-003 / 012 | `[需开发]` |
| `GUI-003` | Imperial Minimal；深浅模式、键盘焦点、缩放、低动态、对比度；无重复标识与装饰性冗余 | `styles.css` 已有基础配色、`focus-visible`、`prefers-reduced-motion`、三档断点 | 令牌化视觉基线、状态色独立、对比度校验、无 CDN 资产 | CORE-012 | `[需开发]` |
| `GUI-004` | 个人工作台默认打开；新建对话、历史侧栏、切换授权项目、自然语言、附件、关联产物；对话/Thread/Session/Task/项目独立标识 | `router_inbox`（会话引用）、`router_scope_sessions`、`POST /router/messages`、`POST /intents`、`memory_artifacts` | `workbench_conversations` 侧栏元数据；会话消息分页；附件引用投影 | CORE-002 / 012 / 018 | `[需开发]` |
| `GUI-005` | Router 区分讨论/查询/执行/修订/暂停/取消/恢复/审批；讨论不误派单；重复提交幂等；取消后旧结果不得写入；对话关闭任务继续 | `intent_route` 快路径、`tasks/{id}/pause|resume|cancel`、`cancellation_state` 三态、`fencing_token` | 统一控制快路径投影；取消后 UI 撤权门闩；审计事实回显 | CORE-002 / 016 / 020 | `[需开发]` |
| `GUI-006` | 团队群聊、历史、引用、@成员、消息搜索、附件、任务卡片、站内通知；工部/刑部不得以自身身份发言或 @人；重复发送不重复派单 | `router_inbox` 唯一消息实体、`event_threads(thread_kind='channel')`、`event_references`、`GET /router/inbox/{event_id}` | `team_channels` 频道元数据；消息发送/分页/引用投影；`chat.cabinet.speak` 唯一 AI 发言硬门禁 | CORE-002 / 013 | `[需开发]` |
| `GUI-007` | 接手、提交审查、验收/合并、可复测、结案/重开、异常需人处理为重要事件；去重、可重试、断线同步；多个 BugReport 聚一 Case 保留报告人 | `event_deliveries` 持久投递与重试、`bug_reports` 报告人、`cabinet_reports` | `team_notifications` + `notification_read_cursors` 已读水线；按 `seq_id` 补拉；去重键 | CORE-013 / 017 | `[需开发]` |
| `GUI-008` | 我的任务优先；按项目/成员/Profile/优先级/状态/时间筛选；六维状态独立；未验收提交不显示已交付；旧版本可查不覆盖 | `tasks` 六维状态列、`task_revisions`、`acceptance_reviews`、`git_deliveries`、`merge_records`、`release_*` | `gui_views.task_board` 聚合；我的任务排序；六维角标 | CORE-001 / 003 / 012 | `[需开发]` |
| `GUI-009` | 动态流转图：真实节点/并行/汇聚/依赖/返工/接力；父子任务与 Agent 关系；Reference Graph；干预以服务端确认为准；旧 Revision/lease 干预拒绝 | `delegation_records`（同任务父子实例）、`event_references`、`memory_references`、`lease_handoffs`、`execution_attempts` | `task_links`（跨任务父子/依赖）；`get_task_graph` 投影；干预确认态 | CORE-001 / 004 / 017 / 018 | `[需开发]` |
| `GUI-010` | Profile/Instance/Session/Node 分层；同 Profile 多实例；轮转可追溯；回收实例不误显示在线 | `agent_profiles` / `agent_instances` / `agent_sessions` / `worker_instances` / `node_lifecycle_states` | `agent_detail` 投影；生命周期与 Session 链 | CORE-004 / 016 | `[需开发]` |
| `GUI-011` | 活动时间线含真实事件、公开理由、工具调用、结果码、失败、恢复、Git SHA/PR/测试、交接包；inline/spill/recall/轮转原因；不得展示不可见推理、密钥、私人文件 | `audit_events` / `task_events` / `async_tool_calls` / `memory_artifacts` / `memory_references` / `session_handoff_packets` | 统一事件时间线；脱敏断言；诊断导出 | CORE-011 / 013 / 015 / 018 | `[需开发]` |
| `GUI-012` | Bug 全生命周期筛选；原报告、根问题、修复单关联；环境、复现、截图/录屏/日志、报告人、修复实例、Commit/PR/CI、目标版本、独立证据、复测窗口、结案依据、原群消息 | `bug_cases` / `bug_reports` / `bug_case_fix_tasks` / `bug_retest_records` / `bug_target_releases` / `git_deliveries` | `bug_center` / `bug_detail` 聚合；原群消息引用 | CORE-009 / 010 / 011 | `[需开发]` |
| `GUI-013` | 受限测试员仅访问授权报告、目标版本、复测材料与必要证据；可提交日志/录屏/环境/仍复现/重开请求；不得下开发任务、看凭据、改 Mandate、批合并；菜单/API/附件/搜索/深链接均隔离 | `bug.retest.create` / `bug.reopen` 仅 SUPREME/TESTER；`PROJECT_ROLE_CAP`；`visibility_scope='restricted_test'` | `restricted_tester_scope` 统一过滤；404 防探测；导出/搜索/附件拒绝 | CORE-003 / 009 / 015 | `[需开发]` |
| `GUI-014` | 交付证据与恢复：分支/Worktree/基线/Head/Merge SHA、PR、独立审查、CI、M1–M3、R0–R3、制品哈希、环境生效与回滚、多模块兼容、外保护可用性、恢复链 | `git_deliveries` / `merge_records` / `merge_approvals` / `remote_ci_evidence` / `branch_protection_evidence` / `release_*` / `lease_handoffs` | `delivery_center` 聚合；真实状态角标；缺失保护显式示警 | CORE-007 / 008 / 010 / 014 | `[需开发]` |
| `GUI-015` | Agent Registry：Profile、职责、能力/工具/模型与项目、认证依据、历史表现、动态实例；知识按授权查看架构/规则/决策/契约/来源/版本/失效 | `agent_profiles` / `org_agent_rosters` / `capability_evidence_records` / `knowledge_entries` / `knowledge_entry_versions` | `agent_registry` 聚合；知识版本与失效投影 | CORE-004 / 011 | `[需开发]` |
| `GUI-016` | Skill 同屏：候选/提炼/待验证/已发布/更新/暂停/退役；S1–S3；源任务/Bug/证据；输入输出、依赖工具、授权范围、验证状态、反馈、退役原因 | `skills` / `skill_versions` / `skill_review_events` / `skill_security_reviews` / `knowledge_skill_refs` | `knowledge_skill_board` 同屏投影；未发布能力不计正式 | CORE-011 | `[需开发]` |
| `GUI-017` | 节点在线/离线/排空、CPU/RAM/磁盘、执行槽、兼容 CLI/API、Daemon 与 Agent；队列等待原因/候选/租约/接力；账号池分账/限流/预算/暂停/撤销且不显示密钥；Token 看板区分 Session 与任务预算、账号额度，标注实际/估算/未知 | `workers` / `worker_instances` / `worker_heartbeats` / `worker_pool_queue` / `node_lifecycle_states` / `account_pool_entries` / `quota_*` / `budget_*` / `execution_leases` | `resources_overview` / `token_board` 聚合；密钥零回显；未知不当零 | CORE-005 / 006 / 014 | `[需开发]` |
| `GUI-018` | 待办/授权/审计/Watchdog 统一；超时不等于批准；最高管理员唯一最高控制角色、无摄政界面；健康面板真实操作者/策略版本/越权阻断/服务/数据库/队列/备份/节点异常/Watchdog；全局搜索覆盖可见对话/群消息/任务/Bug/Agent/Skill/Git/CI/授权事件 | `acceptance_reviews` / `merge_approvals` / `release_approvals` / `bug_retest_records` / `watchdog_findings` / `unowned_claim_queue` / `audit_events` / `health` | `todo_center` / `governance_health` / `global_search` / `diagnostics_export` 聚合；搜索权限过滤 | CORE-003 / 013 / 015 / 019 | `[需开发]` |

编号纪律：本表与全文一律保留 `GUI-0xx` / `CORE-0xx` / `E2E-` 前缀，不省略、不混称、不降级为 `GUI-P0` 优先级标签。

### 1.2 `CORE-001`–`CORE-020` Phase 7 回归范围（冻结）

| CORE | 能力 | Phase 7 回归方式 | 既有承载 |
| --- | --- | --- | --- |
| CORE-001 | 中央任务账本 | 重启、重复写入、旧版本拒绝；三视图同源 | `tasks` / `task_revisions` / `task_events` / `idempotency_keys` |
| CORE-002 | 自然语言任务入口 | 讨论/查询不误派；真实自然语言立案；重复幂等 | `intent_route` / `router_inbox` / `POST /intents` |
| CORE-003 | 多用户与项目权限 | 跨项目、受限测试员越权拒绝；搜索/深链接不可绕过 | `project_memberships` / `PROJECT_ROLE_CAP` |
| CORE-004 | 组织与 Agent | 同 Profile 多实例并发与独立权限；Registry 投影 | `agent_profiles` / `agent_instances` / `org_roster` |
| CORE-005 | 分布式计算 | 节点在线/离线/排空、租约接力；真实多机部分保持外部标签 | `workers` / `worker_instances` / `execution_leases` / `lease_handoffs` |
| CORE-006 | 执行器与调度 | D1–D4、候选交集、预算拒绝；真实 CLI 调用负向 | `execution_attempts` / `budget_*` / adapters |
| CORE-007 | Git 与受控合并 | M1–M3 Merge Gate、旧 SHA 拒绝、真实 PR 证据边界 | `git_deliveries` / `merge_records` / `merge_approvals` / `remote_ci_evidence` |
| CORE-008 | 独立刑部验收 | 开发/验收隔离、自批拒绝、失败返工新证据复验 | `acceptance_reviews` / `review_layer_results` |
| CORE-009 | Bug 自动闭环 | 去重、派单、目标版本复测、关闭/重开 | `bug_cases` / `bug_reports` / `bug_case_fix_tasks` / `bug_retest_records` |
| CORE-010 | 构建发布回滚 | R0–R3、哈希/签名、环境生效与回滚；真实发布保持外部标签 | `release_builds` / `release_deployments` / `release_rollbacks` |
| CORE-011 | 知识记忆与 Skill | 轮转恢复、授权召回、S1–S3 审核 | `memory_*` / `knowledge_*` / `skills` |
| CORE-012 | 统一 GUI | 真实 DOM、跨视图一致、六态、键盘与窄屏 | `control_plane/web/` + 本契约 |
| CORE-013 | 内阁群聊与通知 | 唯一正式 AI 发言者；通知幂等与断线同步 | `router_inbox` + `023` 通知表 |
| CORE-014 | 账号池与额度 | 原子预留、真实调用对账、未知不当无限、跨机并发不超额 | `account_pool_entries` / `quota_*` / `budget_*` |
| CORE-015 | 安全审计与可靠性 | Mandate、执行点鉴权、Watchdog、最高管理员负向 | `audit_events` / `watchdog_findings` / `mandate_events` |
| CORE-016 | Runtime | Router 不阻塞、递归委派、动态实例 | `router_runtime` / `delegation_records` |
| CORE-017 | 事件通信 | 重投幂等、订阅恢复、取消、未匹配路由 | `event_*` / `router_inbox` |
| CORE-018 | 上下文治理 | 原文持久、超限拒绝、可恢复、Recall 授权 | `memory_artifacts` / `session_*` |
| CORE-019 | 自主与自愈 | 故障注入、确定性恢复优先、明确受阻 | `watchdog_findings` / `side_effect_checks` |
| CORE-020 | 授权与合并强制 | 原子预算、未知用量、撤销、越权、伪证据、旧 SHA 拒绝 | `task_mandates` / `budget_*` / Merge Gate |

### 1.3 信息架构冻结（ADR-08 §4.2）

主导航固定 5 个入口，顺序固定：

1. **工作台**（个人对话、历史侧栏、当前任务与下一步）
2. **团队**（群聊频道、通知、重要事件）
3. **任务**（我的任务优先、全局任务、动态任务图、干预）
4. **问题反馈**（Bug 报告、Case、修复、复测、结案/重开）
5. **成果**（可试用版本、变更摘要、已知问题、交付证据、发布与恢复）

次级/上下文域固定 3 个，收入顶部二级菜单或上下文检查器，不占主导航：

- **资源中心**（节点、队列、账号池、Token 看板）
- **Agent & 知识**（Profile/Instance/Session、Registry、知识、Skill）
- **治理与健康**（待办/授权/审计、Watchdog、平台健康、全局搜索、诊断导出）

融合约束：

- 工程详情（Git SHA、CI、Merge Gate、Worktree、预算计量来源）默认折叠，按权限渐进披露，但**不得仅隐藏在高级详情中**（风险提示必须默认可见）。
- 不允许出现第二套「完成/已交付/已验收」推导逻辑；所有角标读取服务端权威字段。

### 1.4 Imperial Minimal 视觉令牌冻结（PRD §9.2）

| 令牌 | 值 | 用途 |
| --- | --- | --- |
| 品牌名 | `Imperial Harness` | 对外品牌；仓库工程标识 `Imperial-loop` 不更名 |
| 御金 | `#C4A052` | 少量强调、焦点环、关键品牌线 |
| 御金（深色态） | `#D6B36A` | 深色模式强调 |
| 石墨黑 | `#202428` | 深色主背景 |
| 深底 | `#171A1D` | 深色更深层背景 |
| 暖瓷白 | `#F7F7F5` | 浅色主背景 |
| 雾灰 | `#E7E8E6` / `#8D918F` | 分隔线 / 次级文本 |
| 状态色 | 独立于品牌色：成功、进行、警告、阻断、禁止、过期 | 不得用御金冒充状态色 |
| 字体 | 系统 UI 字体栈（无外部字体文件） | 零 CDN |
| 间距 | 4 / 8 / 12 / 16 / 24 / 32 基准 | 统一间距节奏 |
| 断点 | 1180 / 900 / 560 | 桌面三栏 → 双栏 → 单栏 |
| 动效 | 默认 ≤ 200ms；`prefers-reduced-motion: reduce` 时禁用非必要动画 | 不得以动画替代真实状态 |

附加硬约束：

- 深色/浅色双模式可切换且持久化到本机存储（不写服务端）；
- 全部可交互元素有可见键盘焦点；
- 对比度满足正文 ≥ 4.5:1、大字 ≥ 3:1；
- 200% 缩放不出现内容截断或横向滚动（数据表可局部滚动，但页面不整体横滚）；
- 无重复用户标识、无装饰性冗余信息。

### 1.5 Human Simplicity 与三层风险分离（ADR-08 §4.1–4.5）

- **默认视图**：Agent 显示「正在做什么、进展、失败原因、下一步、成果」；Bug 显示「一句话反馈、附件、直白状态」；成果显示「可试用版本、变更摘要、已知问题、风险」。Report/Case/FixTask、Git/CI/哈希/证据收进工程详情。
- **风险提示**（默认可见，不需重复确认）：展示当前风险、审批状态与限制，例如 M3/R3 待批、外部分支保护缺失、预算未知保守占用、Watchdog 未确认恢复。
- **操作确认**（仅高影响动作）：发起 M3/R3 审批、回滚、撤销授权、批量关闭 Bug、归档频道时展示影响范围并二次确认（频道仅可归档，不提供硬删）。
- **硬阻断**（不可确认绕过）：无权限、门禁未通过、SHA 不匹配、受限测试员越权、凭据泄露风险。前端只负责呈现服务端拒绝，不得本地放行。

`DeliverySummary` 复用 Phase 2 契约固定字段：`delivery_id`、`artifact_ref / build_ref`、`source_revision`、`plain_summary`、`try_entry`、`unavailable_reason`、`risk_plain_warning`、`evidence_refs`。`plain_summary` 必须绑定真实 `diff_stat` 与 `evidence_refs`，卡片旁固定并排 1 行机器状态角标（变更文件数、自动检查/门禁状态）。

### 1.6 全页面 6 种强制状态（冻结）

| 状态 | `data-testid` | 触发 | 呈现要求 |
| --- | --- | --- | --- |
| Loading | `state-loading` | 首次加载或显式刷新 | 骨架或文案，不用假数据填充 |
| Empty | `state-empty` | 查询成功但零对象 | 明确说明原因与下一步动作 |
| Partial Degradation | `state-partial` | 部分子资源失败/超时 | 展示可用部分；失败部分标注不可用原因，不显示假绿 |
| Forbidden | `state-forbidden` | 403 或受限对象 | 不泄露对象是否存在；给出申请路径 |
| Stale-Pending Sync | `state-stale` | 断线、待同步、旧 Revision | 标注「待同步」，禁用依赖最新状态的动作 |
| Retryable Error | `state-retryable` | 网络/5xx/超时 | 保留已加载数据，提供重试；不自动重复写操作 |

---

## 2. 数据层与迁移边界实测评估（零猜测）

### 2.1 现有 `001`–`022` 表清单与 Phase 7 承载映射

`001`–`022` 的表计数据三套口径分别精确核记（`[实测]`）：① **纯业务表**（排除 `sqlite_sequence` 与 `schema_migrations`）为 **89 张**，叠加 `023` 五张新表后为 **94 张**；② **纯 SQL 脚本实测 `sqlite_master WHERE type='table'`**（含因 `task_events AUTOINCREMENT` 生成的 `sqlite_sequence`，不含 `db.py` 所建 `schema_migrations`）为 **90 张**，叠加 `023` 后为 **95 张**；③ **`db.py` 正式迁移器全量未过滤计数**（含 `schema_migrations` 与 `sqlite_sequence`）为 **91 张**，叠加 `023` 后为 **96 张**。逐域映射（业务表）：

| 功能域 | 承载表 | 结论 |
| --- | --- | --- |
| 项目 / 成员 / 身份 / 审计 | `projects`、`project_memberships`、`agent_identities`、`audit_events`、`idempotency_keys` | 完整承载 |
| 任务账本 | `tasks`、`task_revisions`、`task_events`、`execution_attempts`、`execution_leases` | 完整承载；无跨任务父子关系列 |
| Worker / 节点 / 队列 | `workers`、`worker_instances`、`worker_heartbeats`、`worker_pool_queue`、`node_lifecycle_states` | 完整承载 |
| 事件 / 群聊消息实体 | `router_inbox`、`router_scope_sessions`、`event_threads`、`event_thread_events`、`event_subscriptions`、`event_deliveries`、`event_references`、`async_tool_calls` | 消息实体与引用完整承载；无频道/会话元数据、无通知与已读水线 |
| 记忆 / 上下文 | `memory_artifacts`、`memory_references`、`context_assessments`、`session_budget_configs`、`session_checkpoints`、`session_context_states`、`session_handoff_packets` | 完整承载；附件可作 `memory_artifacts` + `memory_references` |
| 预算 / 额度 | `budget_pools`、`task_budget_envelopes`、`budget_reservations`、`budget_ledger_events`、`account_pool_entries`、`quota_policies`、`quota_usage_ledger` | 完整承载 |
| Git / CI / 合并 | `git_deliveries`、`merge_records`、`cabinet_reports`、`project_module_rules`、`delivery_module_snapshots`、`ci_check_results`、`review_layer_results`、`merge_approvals`、`remote_ci_evidence`、`branch_protection_evidence` | 完整承载 |
| 验收 / 刑部 | `acceptance_reviews` | 完整承载 |
| Bug | `bug_cases`、`bug_reports`、`bug_case_fix_tasks`、`bug_retest_records`、`bug_target_releases` | 完整承载 |
| 发布 / 回滚 | `release_builds`、`release_build_events`、`release_approvals`、`release_deployments`、`release_rollbacks`、`environment_active_releases` | 完整承载 |
| 组织 / 认证 | `org_departments`、`org_agent_rosters`、`org_certification_events` | 完整承载 |
| 知识 / Skill | `knowledge_entries`、`knowledge_entry_versions`、`skills`、`skill_versions`、`skill_review_events`、`skill_security_reviews`、`knowledge_skill_refs`、`knowledge_skill_events` | 完整承载 |
| Profile / Instance / Session / Mandate | `agent_profiles`、`task_mandates`、`mandate_events`、`agent_instances`、`agent_sessions` | 完整承载 |
| 能力 / 自主 / Watchdog | `capability_evidence_records`、`runtime_capability_admissions`、`scheduler_fairness_states`、`project_autonomous_policies`、`unowned_claim_queue`、`delegation_records`、`watchdog_findings`、`side_effect_checks` | 完整承载；`delegation_records` 仅同任务父/子实例，不含跨任务任务树 |
| Tools / MCP | `tool_registry_entries`、`tool_authorization_grants` | 完整承载 |
| 租约交接 | `lease_handoffs` | 完整承载 |

### 2.2 缺口判定与最小化决策（冻结）

坚持「能用现有表就不新增」。逐项判定：

| 候选缺口 | 现有能力核验 | 判定 |
| --- | --- | --- |
| 群聊消息正文 | `router_inbox.payload_ref` + `payload_sha256`，正文可存 `memory_artifacts`（`storage_mode='spill'` 或 `inline`），`event_references` 记录引用 | **不新增消息表**，复用单套消息系统 |
| 群聊频道元数据 | `event_threads(thread_kind='channel')` 只有 `thread_key`，无显示名/状态/创建者 | 新增 `team_channels`（5 表之一） |
| 个人工作台会话侧栏 | `event_threads(thread_kind='conversation')` 只有 `thread_key`，无标题/置顶/归档/所有者/最后消息 | 新增 `workbench_conversations` |
| 站内通知与已读水线 | 全库扫描无 `notification` / `read_at` / `unread` / `watermark` 字段 | 新增 `team_notifications` 与 `notification_read_cursors` |
| 跨任务父子/依赖关系 | `tasks` 无 `parent_task_id`；`delegation_records` 仅同任务实例委派 | 新增 `task_links` |
| 待办中心 | `acceptance_reviews` / `merge_approvals` / `release_approvals` / `bug_retest_records` / `watchdog_findings` / `unowned_claim_queue` 可聚合 | **零新增** |
| 全局搜索 | 跨表投影 + 既有索引；全局搜索复用既有索引与新表 7 条索引 | **零新增表** |
| 诊断导出 | 读取既有表 + 运行时健康，流式输出，审计落 `audit_events` | **零新增表** |
| 资源 / Token 看板 | `workers` / `worker_instances` / `worker_heartbeats` / `worker_pool_queue` / `node_lifecycle_states` / `account_pool_entries` / `quota_*` / `budget_*` | **零新增表** |
| Bug 中心 / 受限测试员 | `bug_*` / `bug_target_releases` / `visibility_scope='restricted_test'` | **零新增表** |
| 交付中心 / 恢复链 | `git_deliveries` / `merge_records` / `merge_approvals` / `remote_ci_evidence` / `branch_protection_evidence` / `release_*` / `lease_handoffs` / `session_handoff_packets` | **零新增表** |
| Agent Registry / 知识 Skill | `agent_*` / `org_*` / `capability_evidence_records` / `knowledge_*` / `skills*` | **零新增表** |

结论：**Phase 7 仅需 1 份纯追加迁移 `migrations/023_phase7_gui_observability.sql`，新增 5 张表、7 条索引、22 个触发器；迁移总数由 22 增至 23。**

### 2.3 `023` 完整 DDL 蓝图（纯追加，落盘前冻结）

约束：零 `ALTER`、零 `DROP`、全部外键 `ON DELETE RESTRICT`、全部状态与时间一致性 CHECK 闭合（无 NULL 绕过）、唯一约束与小写哈希/键约束齐备、全员具名对象。SQLite `executescript` 逐句执行。

```sql
-- Phase 7 P7-S1 唯一单份纯追加迁移（蓝图，DRAFT）
-- 契约：docs/contracts/phase7-gui-system-acceptance-contracts.md §2.3
-- 只新增对象，零 ALTER / 零 DROP / 零改写 001–022 任何字节。

CREATE TABLE workbench_conversations (
    conversation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    thread_id TEXT NOT NULL UNIQUE REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    owner_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'personal_private')
    ),
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    last_message_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_message_seq >= 0),
    last_message_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(trim(title)) BETWEEN 1 AND 200),
    CHECK (
        (last_message_seq = 0 AND last_message_at IS NULL)
        OR (last_message_seq > 0 AND last_message_at IS NOT NULL)
    )
);

CREATE TABLE team_channels (
    channel_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    thread_id TEXT NOT NULL UNIQUE REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    channel_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    visibility_scope TEXT NOT NULL DEFAULT 'channel_public'
        CHECK (visibility_scope = 'channel_public'),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(channel_key) BETWEEN 2 AND 64),
    CHECK (channel_key = lower(channel_key)),
    CHECK (channel_key NOT GLOB '*[^a-z0-9._-]*'),
    CHECK (channel_key GLOB '[a-z0-9]*'),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    UNIQUE (project_id, channel_key),
    UNIQUE (project_id, channel_id)
);

CREATE TABLE team_notifications (
    notification_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    channel_id TEXT NOT NULL,
    recipient_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    event_id TEXT NOT NULL REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    notification_kind TEXT NOT NULL CHECK (
        notification_kind IN (
            'handoff', 'review_submitted', 'acceptance_or_merge',
            'release_retestable', 'bug_closed', 'bug_reopened',
            'human_action_required', 'watchdog_blocked',
            'ownership_changed', 'approval_required'
        )
    ),
    dedupe_key TEXT NOT NULL,
    seq_id INTEGER NOT NULL CHECK (seq_id >= 1),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'delivered', 'read', 'dismissed')
    ),
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    read_at TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(trim(dedupe_key)) BETWEEN 8 AND 200),
    CHECK (
        (status = 'pending' AND delivered_at IS NULL AND read_at IS NULL)
        OR (status = 'delivered' AND delivered_at IS NOT NULL AND read_at IS NULL)
        OR (status = 'read' AND delivered_at IS NOT NULL AND read_at IS NOT NULL)
        OR (status = 'dismissed' AND read_at IS NULL)
    ),
    UNIQUE (project_id, recipient_actor_id, dedupe_key),
    UNIQUE (project_id, recipient_actor_id, seq_id),
    FOREIGN KEY (project_id, channel_id)
        REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT
);

CREATE TABLE notification_read_cursors (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    recipient_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    channel_id TEXT NOT NULL,
    last_read_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_read_seq >= 0),
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    PRIMARY KEY (project_id, recipient_actor_id, channel_id),
    FOREIGN KEY (project_id, channel_id)
        REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT
);

CREATE TABLE task_links (
    link_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    parent_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    child_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    link_kind TEXT NOT NULL CHECK (
        link_kind IN ('subtask', 'dependency', 'follow_up', 'rework')
    ),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (parent_task_id != child_task_id),
    UNIQUE (project_id, parent_task_id, child_task_id, link_kind)
);

CREATE INDEX idx_workbench_conversations_sidebar
    ON workbench_conversations(project_id, owner_actor_id, archived, pinned, updated_at);
CREATE INDEX idx_team_channels_project
    ON team_channels(project_id, status);
CREATE INDEX idx_team_notifications_inbox
    ON team_notifications(project_id, recipient_actor_id, status, seq_id);
CREATE INDEX idx_team_notifications_event
    ON team_notifications(event_id);
CREATE INDEX idx_notification_read_cursors_channel
    ON notification_read_cursors(project_id, channel_id);
CREATE INDEX idx_task_links_parent
    ON task_links(project_id, parent_task_id, link_kind);
CREATE INDEX idx_task_links_child
    ON task_links(project_id, child_task_id, link_kind);

CREATE TRIGGER trg_workbench_conversations_immutable
BEFORE UPDATE ON workbench_conversations
WHEN OLD.conversation_id != NEW.conversation_id
  OR OLD.project_id != NEW.project_id
  OR OLD.thread_id != NEW.thread_id
  OR OLD.owner_actor_id != NEW.owner_actor_id
  OR OLD.visibility_scope != NEW.visibility_scope
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_immutable_field');
END;

CREATE TRIGGER trg_workbench_conversations_version_monotonic
BEFORE UPDATE ON workbench_conversations
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_version_not_advanced');
END;

CREATE TRIGGER trg_workbench_conversations_last_msg_monotonic
BEFORE UPDATE OF last_message_seq ON workbench_conversations
WHEN NEW.last_message_seq < OLD.last_message_seq
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_last_message_seq_regression');
END;

CREATE TRIGGER trg_workbench_conversations_no_delete
BEFORE DELETE ON workbench_conversations
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_archive_only');
END;

CREATE TRIGGER trg_workbench_conversations_thread_integrity
BEFORE INSERT ON workbench_conversations
WHEN NOT EXISTS (
    SELECT 1 FROM event_threads
    WHERE thread_id = NEW.thread_id
      AND project_id = NEW.project_id
      AND thread_kind = 'conversation'
      AND visibility_scope = NEW.visibility_scope
)
OR EXISTS (SELECT 1 FROM team_channels WHERE thread_id = NEW.thread_id)
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_thread_invalid');
END;

CREATE TRIGGER trg_team_channels_immutable
BEFORE UPDATE ON team_channels
WHEN OLD.channel_id != NEW.channel_id
  OR OLD.project_id != NEW.project_id
  OR OLD.thread_id != NEW.thread_id
  OR OLD.channel_key != NEW.channel_key
  OR OLD.visibility_scope != NEW.visibility_scope
  OR OLD.created_by != NEW.created_by
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'team_channel_immutable_field');
END;

CREATE TRIGGER trg_team_channels_version_monotonic
BEFORE UPDATE ON team_channels
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'team_channel_version_not_advanced');
END;

CREATE TRIGGER trg_team_channels_thread_integrity
BEFORE INSERT ON team_channels
WHEN NOT EXISTS (
    SELECT 1 FROM event_threads
    WHERE thread_id = NEW.thread_id
      AND project_id = NEW.project_id
      AND thread_kind = 'channel'
      AND visibility_scope = 'channel_public'
)
OR EXISTS (SELECT 1 FROM workbench_conversations WHERE thread_id = NEW.thread_id)
BEGIN
    SELECT RAISE(ABORT, 'team_channel_thread_invalid');
END;

CREATE TRIGGER trg_team_channels_no_delete
BEFORE DELETE ON team_channels
BEGIN
    SELECT RAISE(ABORT, 'team_channel_archive_only');
END;

CREATE TRIGGER trg_team_notifications_immutable
BEFORE UPDATE ON team_notifications
WHEN OLD.notification_id != NEW.notification_id
  OR OLD.project_id != NEW.project_id
  OR OLD.channel_id != NEW.channel_id
  OR OLD.recipient_actor_id != NEW.recipient_actor_id
  OR OLD.event_id != NEW.event_id
  OR OLD.notification_kind != NEW.notification_kind
  OR OLD.dedupe_key != NEW.dedupe_key
  OR OLD.seq_id != NEW.seq_id
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'team_notification_immutable_field');
END;

CREATE TRIGGER trg_team_notifications_insert_guard
BEFORE INSERT ON team_notifications
WHEN NEW.status != 'pending'
  OR NOT EXISTS (
      SELECT 1 FROM router_inbox
      WHERE event_id = NEW.event_id AND project_id = NEW.project_id
  )
BEGIN
    SELECT RAISE(ABORT, 'team_notification_insert_guard');
END;

-- 仅允许 pending→delivered|dismissed、delivered→read|dismissed 的正向跃迁；同态空写与状态回退一律拒绝。
CREATE TRIGGER trg_team_notifications_status_forward
BEFORE UPDATE OF status ON team_notifications
WHEN NOT (
    (OLD.status = 'pending' AND NEW.status IN ('delivered', 'dismissed'))
    OR (OLD.status = 'delivered' AND NEW.status IN ('read', 'dismissed'))
)
BEGIN
    SELECT RAISE(ABORT, 'team_notification_invalid_status_transition');
END;

CREATE TRIGGER trg_team_notifications_version_monotonic
BEFORE UPDATE ON team_notifications
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'team_notification_version_not_advanced');
END;

CREATE TRIGGER trg_team_notifications_no_delete
BEFORE DELETE ON team_notifications
BEGIN
    SELECT RAISE(ABORT, 'team_notification_append_only');
END;

CREATE TRIGGER trg_team_notifications_timestamps_immutable
BEFORE UPDATE ON team_notifications
WHEN (OLD.delivered_at IS NOT NULL AND (NEW.delivered_at IS NULL OR NEW.delivered_at != OLD.delivered_at))
  OR (OLD.read_at IS NOT NULL AND (NEW.read_at IS NULL OR NEW.read_at != OLD.read_at))
BEGIN
    SELECT RAISE(ABORT, 'team_notification_timestamp_immutable');
END;

CREATE TRIGGER trg_read_cursor_immutable
BEFORE UPDATE ON notification_read_cursors
WHEN OLD.project_id != NEW.project_id
  OR OLD.recipient_actor_id != NEW.recipient_actor_id
  OR OLD.channel_id != NEW.channel_id
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_immutable_field');
END;

CREATE TRIGGER trg_read_cursor_monotonic
BEFORE UPDATE OF last_read_seq ON notification_read_cursors
WHEN NEW.last_read_seq < OLD.last_read_seq
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_regression');
END;

CREATE TRIGGER trg_read_cursor_version_monotonic
BEFORE UPDATE ON notification_read_cursors
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_version_not_advanced');
END;

CREATE TRIGGER trg_read_cursor_no_delete
BEFORE DELETE ON notification_read_cursors
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_no_delete');
END;

CREATE TRIGGER trg_task_links_no_update
BEFORE UPDATE ON task_links
BEGIN
    SELECT RAISE(ABORT, 'task_links_append_only');
END;

CREATE TRIGGER trg_task_links_no_delete
BEFORE DELETE ON task_links
BEGIN
    SELECT RAISE(ABORT, 'task_links_append_only');
END;

CREATE TRIGGER trg_task_links_project_integrity
BEFORE INSERT ON task_links
WHEN NOT EXISTS (
    SELECT 1 FROM tasks WHERE id = NEW.parent_task_id AND project_id = NEW.project_id
)
OR NOT EXISTS (
    SELECT 1 FROM tasks WHERE id = NEW.child_task_id AND project_id = NEW.project_id
)
BEGIN
    SELECT RAISE(ABORT, 'task_link_cross_project_forbidden');
END;
```

表职责与写入规则：

- `workbench_conversations`：人类会话侧栏元数据；消息实体仍在 `router_inbox`（写入时 `conversation_ref = "conversation:" + conversation_id`，精确一个冒号，遵循 Phase 2 §1.1.1 `scope_key` 文法）。`title`/`pinned`/`archived`/`last_message_*`/`updated_at`/`version` 可变；`last_message_seq/at` 由服务端在同一事务随消息入队刷新；`last_message_seq` 单调不减，回退由触发器拒绝；会话账本不硬删（`BEFORE DELETE` 拒绝），以 `archived=1` 归档；`thread_id` 必须指向同项目、`thread_kind='conversation'`、`visibility_scope` 相同的 `event_threads`，且未被任何 `team_channels` 认领（`trg_workbench_conversations_thread_integrity`）。
- `team_channels`：频道元数据；`thread_id` 必须指向同项目、`thread_kind='channel'`、`visibility_scope='channel_public'` 的 `event_threads`，且未被任何 `workbench_conversations` 认领（`trg_team_channels_thread_integrity`）；`channel_key` 小写稳定键、首字符 `[a-z0-9]` 且整段限 `[a-z0-9._-]`；`display_name` 与 `status` 可变；`version` 必须递增；`(project_id, channel_id)` 复合唯一，供通知与已读水线复合外键引用；频道不硬删（`trg_team_channels_no_delete` 强制归档制），仅 `status='archived'` 归档。
- `team_notifications`：重要事件通知，按 `(project_id, recipient_actor_id, dedupe_key)` 幂等；`seq_id` 由服务端按收件人分配并与 `notification_read_cursors.last_read_seq` 对齐；初始插入只允许 `status='pending'`，且 `event_id` 必须属于同项目 `router_inbox`（`trg_team_notifications_insert_guard`）；状态只允许 `pending → delivered → read|dismissed` 或 `pending → dismissed`，禁止回退与同态空写；`version` 必须递增；通知 append-only（`BEFORE DELETE` 拒绝）；`delivered_at`/`read_at` 一旦非空不可改写或清空。
- `notification_read_cursors`：每成员 × 频道已读水线；`last_read_seq` 单调不减，回退由触发器拒绝；`version` 必须递增；水线行不硬删（`trg_read_cursor_no_delete` 拒绝删除，防止重置为 0）。
- `task_links`：跨任务父子/依赖边；全 append-only（无更新、无删除）；父/子任务必须同项目（`trg_task_links_project_integrity`）；防环由服务层祖先检查 + 深度上限保证（见 §3.9）。

### 2.4 与 `001`–`022` 冲突自检（冻结结论）

- 对象名冲突：`workbench_conversations` / `team_channels` / `team_notifications` / `notification_read_cursors` / `task_links` 与既有 89 张业务表零同名（本机只读解析 `[实测]`）。
- 路由名冲突：既有 `POST/GET /api/v1/projects/{project_id}/channels` 与 `GET/PATCH /api/v1/channels/{channel_id}` 已被 `execution_channels`（`005`，admission 域）占用，Phase 7 群聊频道改走 `team-channels` 前缀，零冲突（本机只读核对 `[实测]`）。
- 外键方向：新表只引用既有表，既有表不引用新表，故 `023` 可独立回滚（SQLite 中删除新增对象不影响 `001`–`022`），但生产回滚仍按“先备份、再校验、再执行”的既有迁移纪律。
- Thread 跨域互斥与归属闭合：`event_threads` 的唯一索引 `uq_event_threads_project_key`（`project_id, thread_key`）仅保证同项目 `thread_key` 唯一，不区分域。跨域互斥、同项目及 `thread_kind`/`visibility_scope` 一致由两个 `BEFORE INSERT` 触发器强制：`trg_workbench_conversations_thread_integrity`（要求 `event_threads` 同项目、`thread_kind='conversation'`、`visibility_scope` 与 `NEW.visibility_scope` 相同，且该 `thread_id` 未被 `team_channels` 认领）与 `trg_team_channels_thread_integrity`（要求同项目、`thread_kind='channel'`、`visibility_scope='channel_public'`，且该 `thread_id` 未被 `workbench_conversations` 认领）；再配合两表各自的 `thread_id`/`project_id`/`visibility_scope` 不可变触发器，杜绝一条 Thread 被两个域重复认领。
- 不改既有列：`tasks` 无 `parent_task_id` 属既有事实，本契约用 `task_links` 补边而不改 `tasks`。

### 2.5 `TR-P7-MIGRATION-ASSERTIONS-001`（已签发于 `docs/plans/phase0-phase1-contract-prep.md`）

`023` 落盘必须由 P7-S1 在总管签发本白名单后执行，白名单精确限定以下断言更新，**不得扩大**：

1. `migrations/023_phase7_gui_observability.sql` 新增（恰 1 份，`[需开发]`）。
2. 既有迁移测试中硬编码的“最新 schema 版本”字面量由 `022_phase6_governance_delivery` 更新为 `023_phase7_gui_observability`，迁移计数由 `22` 更新为 `23`；本机实测全库精确命中 **19 份** 测试文件，仅限下列（一次性列全，不遗漏、不扩围）：
   - `tests/test_phase1_budget.py`
   - `tests/test_phase1_migration_017.py`
   - `tests/test_phase1_migration_recovery.py`
   - `tests/test_phase2_migration_018.py`
   - `tests/test_phase3_migration_019.py`
   - `tests/test_phase4_migration_020.py`
   - `tests/test_phase5_migration_021.py`
   - `tests/test_phase6_migration_022.py`
   - `tests/stage2_cabinet/test_git_merge_cabinet.py`
   - `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
   - `tests/stage2_xingbu/test_xingbu_acceptance.py`
   - `tests/stage3_worker_daemon/test_daemon_fencing.py`
   - `tests/stage3_worker_fencing/test_fencing_concurrency.py`
   - `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
   - `tests/stage4_multimodule_ci/test_multimodule_ci.py`
   - `tests/stage5_bug_lifecycle/test_bug_migrations.py`
   - `tests/stage5_release_rollback/test_migrations.py`
   - `tests/stage6_org_governance/test_migrations.py`
   - `tests/stage7_knowledge_skill/test_migrations.py`
3. 新增 `tests/test_phase7_migration_023.py`：覆盖 `P7-MIG-POS-01..03` / `P7-MIG-NEG-01..05`，并断言 `001`–`022` 原始字节 SHA-256 零变化。
4. 白名单在 `023` 合入后自动失效，不得沿用至 P7-S2 及以后。

### 2.6 `023` 正负向 SQLite 实测（本机）

执行方式：内存 SQLite `:memory:`、`PRAGMA foreign_keys=ON`，先按文件名顺序执行 `001`–`022`，再执行本契约 §2.3 的 `023` DDL。结果：`[实测]`

- 基础迁移加载 22 份；`023` 加载成功。
- 三套表计数实测（`sqlite_master`）：纯业务表 89→94；纯 SQL 未过滤（含 `sqlite_sequence`）90→95；`db.py` 全量未过滤（含 `schema_migrations`）91→96；触发器 96→118；具名索引 151→158。
- 正向：`workbench_conversations`、`team_channels`、`team_notifications`、`notification_read_cursors`、`task_links` 插入成功；通知 `pending → delivered → read` 合法；已读水线 `5 → 7` 合法；会话标题与 `last_message_seq` 前进合法；频道 `version` 前进合法。
- 负向（R3 共 33 项，全部被 SQLite 约束或触发器以 `IntegrityError` 拒绝）：在原 R2 22 项之外新增——同一 Thread 跨域双认领、跨项目 Thread、`thread_kind` 错配、`visibility_scope` 错配、`channel_key` 首字符 `.hidden`/`-bad`、删除 `team_channels`、直接插入 `status='read'` 通知、通知引用跨项目 `router_inbox`、删除 `notification_read_cursors`、`task_links` 跨项目父/子任务。
- 对象统计：96 张表（含 `schema_migrations` 与 `sqlite_sequence`）、118 个触发器、158 个具名索引（含 SQLite 内部索引之外的具名对象）。EXIT=0。

诚实边界：该实测只证明 DDL 语法、约束与触发器在 SQLite 中成立，不证明 ORM 映射、服务层事务、HTTP 行为或生产迁移备份流程；后者由 P7-S1 与总管原生回归验证。

---

## 3. 后端投影、聚合与控制接口契约

### 3.1 公共接口纪律（冻结，沿用 Phase 6 §4.1）

- 所有新增路由挂在模块级 `router = APIRouter(prefix="/api/v1")`，**禁止**在 `create_app()` 内定义业务路由；`create_app()` 只负责装配与内核守卫。
- 新增模块（均为内部核心包结构，**禁 `Protocol` / `ABC`**）：
  - `control_plane/gui_views.py`：工作台、任务中台、待办、健康、资源、Token、交付、Registry、知识 Skill、Bug 中心的只读聚合投影。
  - `control_plane/team_chat.py`：频道、消息、通知、已读水线、唯一 AI 发言门禁。
  - `control_plane/task_graph.py`：`task_links` 写入与任务图投影（防环、深度上限）。
  - `control_plane/diagnostics.py`：全局搜索与脱敏诊断导出。
- 写入口签名统一：`def <name>(service, actor, <scope...>, *, payload: dict, idempotency_key: str | None) -> dict`；读入口至少含分页或查询条件（`limit` / `offset` / `after_seq` / `q`）。
- 所有新增 Schema 继承 `BaseModel` 且 `model_config = ConfigDict(extra="forbid")`；长度、枚举、哈希、ID 格式在 Schema 与服务层双重校验。
- 固定校验顺序：**身份预检 403 → 形式参数/空幂等键 422 → 项目/对象存在性与归属 404（跨项目同 404）→ 写授权 403 → 幂等回放（同键同载荷 `deduped`；同键异载荷 `idempotency_conflict` 409）→ 业务/策略/状态/CAS 403/422/409 → 写事务**。
- 上条为通用顺序；唯一例外是受限测试员（`GUI-013`：`actor_type=TESTER` 且项目角色 `tester`）访问群聊频道与普通工作台会话路由：为防探测频道/会话存在性，优先按作用域隔离返回 404（`restricted_scope_forbidden`）并落 `auth.forbidden` 拒绝审计，不暴露对象存在性。
- 拒绝审计在退出写锁后独立落账；禁止持写锁开第二连接写审计。
- 所有新增 `ACTION_ROLES` 键必须登记；未登记动作默认 `forbidden` 403。
- 只读投影路由零审计、零写事务；唯一例外是诊断导出（敏感动作，需写 `gui.diagnostics.exported` 审计）。

### 3.2 路由总表（全部在 `create_app()` 前，`[需开发]`）

> 路径冲突已核对：群聊频道使用 `team-channels`，避开既有 `execution_channels` 的 `/channels`。

#### 3.2.1 个人工作台（`gui_views.py` + `team_chat.py`）

| 方法 | 路径 | 服务入口 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/projects/{project_id}/workbench/conversations` | `create_workbench_conversation` | 创建会话 + 对应 `event_threads(thread_kind='conversation')`，同一事务 |
| GET | `/api/v1/projects/{project_id}/workbench/conversations` | `list_workbench_conversations` | 侧栏；`owner` 默认本人，`SUPREME` 可查项目内全部；支持 `archived` / `pinned` / `limit` / `offset` |
| PATCH | `/api/v1/workbench/conversations/{conversation_id}` | `update_workbench_conversation` | `title` / `pinned` / `archived`；CAS `expected_version` |
| GET | `/api/v1/workbench/conversations/{conversation_id}/messages` | `list_conversation_messages` | 按 `seq_id` 升序分页；`after_seq` 增量 |

工作台发送消息**复用既有 `POST /api/v1/projects/{project_id}/router/messages`**（`RouterMessageCreate` 现有字段已含 `conversation_ref`、`thread_id`、`references`、`payload_ref`、`payload_sha256`、`idempotency_key`），不新增独立发送路由。写消息时 `conversation_ref = "conversation:" + conversation_id`（精确一个冒号，遵循 Phase 2 §1.1.1 `scope_key` 文法）；服务端解析冒号后的 `<conversation_id>` 查询 `workbench_conversations` 并核对 `project_id` 与 `owner_actor_id`（`SUPREME` 例外），在同一事务中单调刷新 `last_message_seq` / `last_message_at` / `updated_at` / `version`。

#### 3.2.2 团队群聊（`team_chat.py`）

| 方法 | 路径 | 服务入口 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/projects/{project_id}/team-channels` | `create_team_channel` | 创建频道 + `event_threads(thread_kind='channel')` |
| GET | `/api/v1/projects/{project_id}/team-channels` | `list_team_channels` | 项目内可见频道 |
| GET | `/api/v1/team-channels/{channel_id}` | `get_team_channel` | 频道详情 + 成员可见性 |
| PATCH | `/api/v1/team-channels/{channel_id}` | `update_team_channel` | 改 `display_name` 或 `status='archived'`；CAS `expected_version`；无硬删 |
| POST | `/api/v1/team-channels/{channel_id}/messages` | `post_channel_message_human` | 仅人类角色；正文经 `payload_ref` + `payload_sha256` |
| POST | `/api/v1/team-channels/{channel_id}/cabinet-messages` | `post_cabinet_message` | 唯一 AI 正式发言入口；服务层核验内阁 Router 身份 |
| GET | `/api/v1/team-channels/{channel_id}/messages` | `list_channel_messages` | 按 `seq_id` 分页；`after_seq` |

群聊人类消息与内阁消息写入 `router_inbox` 时 `conversation_ref = "channel:" + channel_id`（精确一个冒号，遵循 Phase 2 §1.1.1 `scope_key` 文法）；`workbench:<actor_id>` 继续表示行动者作用域（`<actor_id>` 为 `agent_identities.id`）。三者统一遵循既有 `scope_key` 文法。

#### 3.2.3 通知与已读水线（`team_chat.py`）

| 方法 | 路径 | 服务入口 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/projects/{project_id}/notifications` | `list_notifications` | 仅本人收件；`status` / `after_seq`；跨项目 404 |
| POST | `/api/v1/notifications/{notification_id}/read` | `mark_notification_read` | `delivered → read`（`pending` 先置 `delivered`）；幂等 `deduped`；按对象归属跨项目/非收件人 404 |
| POST | `/api/v1/projects/{project_id}/team-channels/{channel_id}/read-cursor` | `advance_read_cursor` | 单调推进；回退 422 |
| POST | `/api/v1/notifications/{notification_id}/dismiss` | `dismiss_notification` | `pending|delivered → dismissed`；与 `/read` 对称，按对象归属跨项目/非收件人 404 |

#### 3.2.4 任务中台与任务图（`gui_views.py` + `task_graph.py`）

| 方法 | 路径 | 服务入口 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/projects/{project_id}/task-board` | `get_task_board` | 本人优先排序；六维状态；筛选 `member_id` / `profile_id` / `priority` / `status` / `time_from` / `time_to` |
| GET | `/api/v1/tasks/{task_id}/graph` | `get_task_graph` | 真实节点/边/并行/汇聚/依赖/返工/接力 + Reference Graph 引用；只读 |
| POST | `/api/v1/tasks/{task_id}/links` | `create_task_link` | `task_links` 写入；防环与深度上限；幂等 |

#### 3.2.5 只读聚合视图（`gui_views.py`）

| 方法 | 路径 | 服务入口 |
| --- | --- | --- |
| GET | `/api/v1/projects/{project_id}/workbench-dashboard` | `get_workbench_dashboard` |
| GET | `/api/v1/projects/{project_id}/todo-center` | `get_todo_center` |
| GET | `/api/v1/projects/{project_id}/governance/health` | `get_governance_health` |
| GET | `/api/v1/projects/{project_id}/resources/overview` | `get_resources_overview` |
| GET | `/api/v1/projects/{project_id}/token-board` | `get_token_board` |
| GET | `/api/v1/projects/{project_id}/delivery-center` | `get_delivery_center` |
| GET | `/api/v1/projects/{project_id}/agent-registry` | `get_agent_registry` |
| GET | `/api/v1/projects/{project_id}/knowledge-skill-board` | `get_knowledge_skill_board` |
| GET | `/api/v1/projects/{project_id}/bug-center` | `get_bug_center` |
| GET | `/api/v1/bug-cases/{case_id}/detail` | `get_bug_case_detail` |

#### 3.2.6 搜索与诊断（`diagnostics.py`）

| 方法 | 路径 | 服务入口 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/projects/{project_id}/search` | `global_search` | `q` / `kinds` / `limit`；服务端逐对象鉴权过滤，不可见对象 404 语义（结果中不出现） |
| GET | `/api/v1/projects/{project_id}/diagnostics/export` | `export_redacted_diagnostics` | 流式 JSON/ZIP；写审计；零凭据；跨项目 404 |

路由零冲突核对（本机只读检索 `[实测]`）：既有 `control_plane/api.py` 共 220 条 HTTP 路由（218 条 `@router` + 2 条 `@app`）；新增 30 条路径（10 条写路由 + 19 条只读投影 + 1 条写审计脱敏导出）与既有定义无同方法同路径冲突；`/projects/{project_id}/channels`、`/channels/{channel_id}` 保持 `execution_channels` 语义不变。

### 3.3 `ACTION_ROLES` 增量（冻结）

| 动作 | 允许 `actor_type` | 入口 | 备注 |
| --- | --- | --- | --- |
| `workbench.conversation.create` | SUPREME / DEVELOPER | 创建会话 | 不开放 TESTER（`GUI-013` 受限测试员不进入普通个人工作台下单，与 `chat.channel.create` 一致） |
| `workbench.conversation.read` | SUPREME / DEVELOPER / AGENT / WORKER | 侧栏/消息 | 不开放 TESTER；仅本人或被授权项目范围 |
| `workbench.conversation.update` | SUPREME / DEVELOPER | 标题/置顶/归档 | 仅所有者；`SUPREME` 可管理；不开放 TESTER |
| `chat.channel.create` | SUPREME / DEVELOPER | 创建频道 | 不开放 TESTER |
| `chat.channel.update` | SUPREME / DEVELOPER | 改名/归档频道 | 不开放 TESTER；归档制，无硬删 |
| `chat.channel.read` | SUPREME / DEVELOPER / AGENT / WORKER | 频道/消息读 | `channel_public` 内按项目成员；不开放 TESTER |
| `chat.message.create` | SUPREME / DEVELOPER | 人类发言 | **AGENT / WORKER 一律 403**；受限测试员按 §3.6 防探测统一 404（`restricted_scope_forbidden`）且零入队 |
| `chat.cabinet.speak` | AGENT | 唯一 AI 发言 | 额外核验内阁 Router 身份，非内阁 AGENT / DEVELOPER / WORKER 403；受限测试员按 §3.6 防探测统一 404（`restricted_scope_forbidden`）且零入队 |
| `chat.notification.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 通知列表 | 仅本人收件 |
| `chat.notification.mark` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 已读/忽略 | 仅本人收件 |
| `chat.read_cursor.advance` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 已读水线 | 仅本人 |
| `task.link.write` | SUPREME / DEVELOPER / AGENT | 任务边 | 需任务写权 + Mandate 覆盖 |
| `task.graph.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 任务图 | 只读 |
| `gui.workbench.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 工作台聚合 | 只读零审计 |
| `gui.task_board.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 任务中台 | 只读零审计 |
| `gui.todo.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 待办中心 | 只读零审计 |
| `gui.health.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 治理健康 | 只读零审计；密钥零回显 |
| `gui.resources.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 资源中心 | 只读零审计 |
| `gui.token_board.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | Token 看板 | 只读零审计；未知不当零 |
| `gui.delivery.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 交付中心 | 只读零审计 |
| `gui.registry.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | Agent Registry | 只读零审计 |
| `gui.knowledge_skill.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 知识 Skill | 只读零审计；项目隔离 |
| `gui.bug_center.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | Bug 中心 | 受限测试员收窄 |
| `gui.bug_detail.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | Bug 详情 | 受限测试员收窄 |
| `gui.search.read` | SUPREME / DEVELOPER / TESTER / AGENT / WORKER | 全局搜索 | 逐对象过滤 |
| `gui.diagnostics.export` | SUPREME / DEVELOPER | 诊断导出 | 写审计；TESTER / AGENT / WORKER 403 |

约束：

- 所有动作仍叠加项目成员与 `PROJECT_ROLE_CAP`；`WORKER` 不得创建会话/频道、不得发言、不得写任务边、不得导出诊断。
- `AGENT` 不得创建人类会话或人类群聊消息；其唯一正式群聊写入口是 `chat.cabinet.speak`。
- `SUPREME` 是唯一最高控制角色；不新增摄政、继承、代理审批动作。
- 受限测试员（`actor_type=TESTER` 且项目角色 `tester`）访问群聊频道（列表/详情/人类发言/内阁发言）及普通工作台会话时，依据 §3.6 防探测规则统一返回 404（`restricted_scope_forbidden`）并落 `auth.forbidden` 拒绝审计，优先于 `ACTION_ROLES` 的 403 判定；其余禁止动作（如 `gui.diagnostics.export`）仍遵循 `ACTION_ROLES` 返回 403。

### 3.4 Schema 清单（全部 `extra="forbid"`）

| Schema | 关键字段与约束 |
| --- | --- |
| `WorkbenchConversationCreate` | `title` 1–200；`visibility_scope` ∈ `project_internal/personal_private`；`idempotency_key` 非空 |
| `WorkbenchConversationUpdate` | `title` 可空 1–200；`pinned` / `archived` 布尔；`expected_version` ≥1 |
| `TeamChannelCreate` | `channel_key` 2–64 小写 `^[a-z0-9][a-z0-9._-]{1,63}$`；`display_name` 1–100；`idempotency_key` 非空 |
| `TeamChannelUpdate` | `display_name` 可空 1–100；`status` 可空 ∈ `active/archived`；`expected_version` ≥1 |
| `ChannelMessageCreate` | `body` 1–20000；`reference_event_ids` 列表 ≤20，每项 `EVT-...` ID；`mention_actor_ids` 列表 ≤20；`attachment_artifact_ids` 列表 ≤10；`task_id` 可空；`idempotency_key` 非空 |
| `CabinetMessageCreate` | 同 `ChannelMessageCreate`，另 `cabinet_report_ref` 可空 1–200 |
| `NotificationActionRequest` | 覆盖 `read` 与 `dismiss` 两个动作；`expected_version` ≥1；`idempotency_key` 非空 |
| `ReadCursorAdvanceRequest` | `last_read_seq` ≥0；`expected_version` 可空 |
| `TaskLinkCreate` | `child_task_id` 必填；`link_kind` ∈ `subtask/dependency/follow_up/rework`；`idempotency_key` 非空 |
| `TaskGraphQuery` | `max_depth` 1–8；`include_references` 布尔默认 `true` |
| `TaskBoardQuery` | `member_id` / `profile_id` / `priority` / `status` / `time_from` / `time_to` / `limit` / `offset` |
| `NotificationQuery` | `status` ∈ `pending/delivered/read/dismissed`；`after_seq` ≥0；`limit` / `offset` |
| `GlobalSearchQuery` | `q` 1–200；`kinds` 列表 ⊆ `conversation/channel_message/task/bug/agent/skill/git_ci/authorization`；`limit` 1–100 |
| `DiagnosticsExportQuery` | `sections` 列表 ⊆ `health/tasks/events/audit/watchdog/budgets`；`from` / `to` 可空 ISO-8601；`limit` 1–5000 |

长度、枚举、ID 模式在 Schema 与服务层双重校验；哈希字段统一 64 位小写十六进制，Git SHA 统一 40 位小写十六进制。

### 3.5 权限、项目隔离与 404 防探测（冻结）

1. 所有路径含 `project_id` 的入口必须先校验项目存在且调用者为成员；非成员统一 `project_not_found` 404，不区分“项目不存在”与“无权访问”。
2. 路径含具体对象 ID（`conversation_id` / `channel_id` / `notification_id` / `task_id` / `case_id`）时，对象不存在、跨项目、被可见性限制统一 404；禁止 403 泄露存在性。
3. `personal_private` 会话只对 `owner_actor_id` 与 `SUPREME` 可见；`WORKER` 访问一律 404。
4. `restricted_test` 可见性对象（含 Bug、复测证据、附件 artifact）对 `WORKER` 一律 404；对 `TESTER` 仅在 `bug_case` 授权范围内可见。
5. 只读投影路由不得写审计、不得开写事务；响应中不得包含 `credential_ref` 明文、Token、私钥、绝对路径、内部主机名或未脱敏日志。
6. `task_links` 与 `team_notifications.event_id` 的服务层写入前须校验父/子任务与事件同项目归属，跨项目统一 404 防探测；DB 触发器（`trg_task_links_project_integrity`、`trg_team_notifications_insert_guard`）再兜底杜绝跨项目脏写。

### 3.6 受限测试员（`GUI-013`）全栈隔离（冻结）

受限测试员在本系统中以 `actor_type = TESTER` 且项目角色 `tester` 表达；隔离在服务端统一实现，前端只呈现结果：

| 面 | 规则 |
| --- | --- |
| 菜单 | `/auth/me` 返回 `gui_capabilities`；受限测试员仅含 `bug-center`、`bug-detail`、`bug-retest`，不含 `task-create`、`merge-approve`、`mandate-edit`、`workbench-admin`、`chat-channel-read`、`workbench-conversation` |
| 列表 | `bug-center` 只返回其被授权 `bug_case`（`bug_target_releases` 与 `bug_reports.reporter_actor_id` 或显式授权）；其余项目任务/群聊/Agent 列表不出现；频道列表/频道详情与普通工作台会话对项目角色 `tester` 一律 404 防探测 |
| 群聊 | 频道列表、频道详情、频道人类发言、频道内阁发言对项目角色 `tester` 一律 404 防探测且 `router_inbox` 零入队；越权写 `auth.forbidden` 拒绝审计 |
| 搜索 | `global_search` 对 `TESTER` 强制 `kinds ⊆ {bug}` 且逐对象鉴权；命中未授权对象时该对象不返回，不报数量差 |
| 深链接 | 直接访问未授权 `case_id` / `artifact_id` / `delivery_id` → 404；不得回显标题 |
| 附件 | 仅返回复测必需附件（日志/录屏/截图 artifact）；`credential_ref` 永不返回 |
| 导出 | `gui.diagnostics.export` 对 `TESTER` 403 |
| 写操作 | 允许 `bug.retest.create`（既有 SUPREME/TESTER）、`bug.reopen`（既有 SUPREME/TESTER）、`bug.report.create`（既有含 TESTER）；禁止 `task.create` / `task.update` / `merge.approval.m3` / `mandate` 写 / `workbench.conversation.create` / `workbench.conversation.update`（受限测试员不进入普通个人工作台，与 §2.3 / §3.3 / §3.4 一致） |
| 审计 | 越权尝试写 `auth.forbidden` 拒绝审计；不向目标项目写“对象存在”提示 |

### 3.7 群聊唯一正式 AI 发言硬门禁（`cabinet_router`，冻结）

`post_cabinet_message` 必须在写事务前完成确定性核验，任一不满足即 403 `cabinet_speaker_forbidden`，零脏写、零消息入队：

1. `actor.actor_type == AGENT`；
2. 以 `actor.actor_id` 对应 `agent_identities.id`，经 `agent_profiles.agent_identity_id = actor.actor_id` 且 `agent_profiles.project_id = target_project_id` 命中 `role_kind = 'router'` 且 `status = 'active'`（`ActorContext` 字段为 `actor_id` / `actor_type` / `name`，无 `actor.agent_identity_id`）；
3. 该 Profile 经 `agent_profiles.roster_id = org_agent_rosters.id`（`org_agent_rosters.certification_status = 'certified'`、`org_agent_rosters.agent_identity_id = actor.actor_id`、`org_agent_rosters.project_id = target_project_id`）关联到本人且同项目的网格记录，且 `org_agent_rosters.department_id = org_departments.id` 命中 `org_departments.department_key = 'cabinet'`、`org_departments.project_id = target_project_id` 且 `org_departments.status = 'active'`（`org_agent_rosters` 无 `department_key` 列，其外键为 `department_id -> org_departments(id)`）；
4. 项目内当前只有一个 active cabinet Router（多个则 `cabinet_router_ambiguous` 409，人工处置）；
5. 消息 `sender_actor_id`、`permission_source` 与 Router Session 绑定一致。

工部（`works`）、刑部（`justice`）等非内阁 Agent 调用 `post_channel_message_human` 或 `post_cabinet_message` 均被拒绝；`WORKER` 任何群聊写均 403。人类消息与内阁消息由服务端将 `speaker_kind`（`human` / `cabinet`）写入 `payload_ref` 指向的载荷 JSON 对象内；`router_inbox.payload_ref` 仍仅保存 Inline/Spill 存储引用；客户端不得提交或伪造该字段，防止身份混淆。

### 3.8 脱敏诊断导出规则（冻结）

`export_redacted_diagnostics` 输出必须是可机读的 JSON（或 JSONL ZIP），**默认拒绝**以下内容：

- Token、Cookie、私钥、`credential_ref` 明文、账号口令、一次性引导 Token；
- 宿主绝对路径、用户目录、SSH 别名、内网地址、回环端口、真实会话/线程 ID；
- 不可见推理、模型私有思维链、未公开草稿；
- 未授权项目的任何对象。

允许输出：任务/Revision/状态、事件类型与时间、审计动作（省略 payload 中敏感键）、Watchdog finding 状态与错误码、预算计量来源与实际/估算/未知、Git SHA/PR 编号/CI 结论（不导出证据 URL 中的凭据参数）。

实现要求：逐行/逐对象脱敏，白名单字段投影；导出写 `gui.diagnostics.exported` 审计（含 `sections`、`row_counts`、`redaction_version`，不含内容）。导出失败不得留下半截可下载文件。

### 3.9 状态与判定（冻结）

- **任务三视图一致**：`task_id + current_revision_no + lifecycle_status` 为跨视图一致键；任何视图显示冲突时以服务端 `GET /tasks/{task_id}` 为准并标 `state-stale`，禁止前端自行修复。
- **任务图**：节点来自 `tasks` / `agent_instances` / `execution_attempts` / `delegation_records` / 门禁事件；边来自 `task_links` 与 `event_references`。`task_links` 写入前检查祖先链，出现环 → `task_link_cycle` 422；深度超过 8 → `task_link_depth_exceeded` 422；同边重复 → `task_link_exists` 409；父/子任务必须同项目，服务层跨项目统一 404，且 DB `trg_task_links_project_integrity` 兜底。
- **通知**：`seq_id` 按收件人单调；客户端以 `after_seq` 补拉；同一 `dedupe_key` 重放返回既有通知（`deduped`），不重复提醒、不重复派单。
- **已读水线**：`last_read_seq` 只能前进；客户端回退请求 422 `read_cursor_regression`，服务端保持原值。
- **未读判定**：某条通知仅当 `status IN ('pending', 'delivered')` **且** `seq_id > notification_read_cursors.last_read_seq`（按 `(project_id, recipient_actor_id, channel_id)` 定位游标，无游标记录视为 0）时判定为未读；单条 `mark_notification_read` 更新该行 `status='read'`，推进频道水线使 `seq_id <= last_read_seq` 一并视为已读。
- **取消后旧结果**：所有写回前校验 `revision_no`、`attempt_id`、`fencing_token`；旧值 409 且 UI 不得渲染旧结果。
- **超时不等于批准**：待办中心对 `merge_approvals` / `release_approvals` / 人工决策项显示「等待中」，不得因超时自动置为通过；M3/R3 离线挂起保持。

### 3.10 错误码增量（冻结）

`chat_channel_conflict`(409)、`chat_message_conflict`(409)、`cabinet_speaker_forbidden`(403)、`cabinet_router_ambiguous`(409)、`restricted_scope_forbidden`(404)、`notification_conflict`(409)、`notification_not_found`(404)、`read_cursor_regression`(422)、`task_link_cycle`(422)、`task_link_depth_exceeded`(422)、`task_link_exists`(409)、`task_link_task_not_found`(404)、`conversation_not_found`(404)、`conversation_owner_required`(403)、`search_scope_invalid`(422)、`diagnostics_export_forbidden`(403)、`diagnostics_export_empty`(422)。

既有错误码（`project_not_found`、`idempotency_conflict`、`stale_version`、`forbidden`、`validation_error`）保持不变，不重命名、不复用新语义。

---

## 4. 前端原型、DOM 契约与交互状态机冻结

### 4.1 视图清单与旧视图迁移

| 主导航 | 次级/上下文 | 旧 `data-view` | 迁移方式 |
| --- | --- | --- | --- |
| 工作台 `workbench` | — | `workbench` | 保留并扩为会话侧栏 + 对话 + 待办摘要 |
| 团队 `team` | — | 无 | 新增群聊频道 + 消息 + 通知 |
| 任务 `tasks` | 任务图 | `console` | 重建为我的任务/全局任务 + 动态图 + 详情检查器 |
| 问题反馈 `bugs` | — | 无 | 新增 Bug 中心 + 详情 + 复测 |
| 成果 `outcomes` | — | 无 | 新增成果卡片 + `DeliverySummary` + 版本/恢复 |
| — | 资源中心 `resources` | `workers` | 重建为节点/队列/账号/Token |
| — | Agent & 知识 `agent-knowledge` | 无 | 新增 Registry + 知识 + Skill 同屏 |
| — | 治理与健康 `governance` | 无 | 新增待办/授权/审计/健康/搜索/导出 |

所有导航按钮使用 `data-nav="<name>"`；当前项 `aria-current="page"`；键盘 `Enter`/`Space` 激活；`Escape` 关闭上下文检查器并把焦点归还触发元素。

### 4.2 稳定 `data-testid` 契约（冻结）

命名规范：`<域>-<元件>`，只增不改；既有 `data-testid` 若存在不得重命名。

| 域 | 必需 `data-testid` |
| --- | --- |
| 导航 | `nav-workbench`、`nav-team`、`nav-tasks`、`nav-bugs`、`nav-outcomes`、`nav-resources`、`nav-agent-knowledge`、`nav-governance` |
| 状态 | `state-loading`、`state-empty`、`state-partial`、`state-forbidden`、`state-stale`、`state-retryable` |
| 工作台 | `workbench-session-sidebar`、`workbench-session-item`、`workbench-thread`、`workbench-message`、`workbench-composer`、`workbench-send`、`workbench-new-conversation` |
| 团队 | `team-channel-list`、`team-channel-item`、`team-message-list`、`team-message-item`、`team-composer`、`team-send`、`team-mention-picker`、`team-attachment-picker`、`team-notification-badge`、`team-notification-panel` |
| 任务 | `task-board`、`task-card`、`task-filter`、`task-graph`、`task-graph-node`、`task-graph-edge`、`task-intervention`、`task-pending-confirm` |
| 问题反馈 | `bug-center-list`、`bug-card`、`bug-detail`、`bug-report-form`、`bug-retest-form`、`bug-status` |
| 成果 | `outcome-card`、`delivery-summary`、`machine-status-badge`、`release-history`、`recovery-chain` |
| 资源 | `resources-nodes`、`resources-queue`、`resources-accounts`、`resources-token-board` |
| Agent & 知识 | `agent-registry-list`、`agent-detail`、`knowledge-list`、`skill-board`、`skill-status` |
| 治理 | `todo-center`、`governance-health`、`audit-log`、`global-search`、`diagnostics-export`、`risk-banner`、`confirm-dialog`、`hard-block-banner` |

### 4.3 DOM 结构与可访问性（冻结）

- 每页必须存在 `<main id="main-content">`，页首 `skip-link` 指向它；现有 `skip-link` 保留。
- 列表页必须有且仅有一个 `aria-live="polite"` 结果摘要区；错误用 `role="alert"`。
- 表格/列表使用语义元素（`table` / `ul` / `li`）或 ARIA `row`/`listitem`；每行可聚焦。
- 上下文检查器为 `aside` + `aria-label`；打开后焦点进入检查器，`Escape` 关闭并归还焦点。
- 所有按钮有可读文本或 `aria-label`；图标按钮不得只有图形。
- 深浅模式切换按钮 `aria-pressed` 反映真实状态；主题写入 `localStorage` 键 `imperial-theme`。
- 禁止仅靠颜色传达状态：状态同时有文本标签与形状/图标差异。
- 静态资源只用同源 `/assets/*`；`index.html` 不出现 `http://` / `https://` 外链脚本、样式、字体。

### 4.4 三视图一致性契约

同一任务出现在工作台、任务中台、群聊任务卡片时：

- 每张卡片必须携带 `data-task-id`、`data-revision-no`、`data-status`；
- 三者必须与服务端同一响应快照一致；任一视图收到不同值即进入 `state-stale`，显示「待同步」并禁止依赖最新状态的动作；
- 任务卡片上的「已交付」「已验收」角标只读取 `delivery-summary` / `acceptance_reviews` 权威字段，不由前端推断；
- 旧 Revision 可查但不得覆盖当前 Revision；列表默认显示当前 Revision，历史在详情内可展开。

### 4.5 断线、重连与幂等提交

- 客户端为每条**写操作**生成 `client_request_id`（UUID v4），在同一会话内持久化到 `sessionStorage`，重试复用同一值；服务端 `Idempotency-Key` 由该值映射。
- 断线恢复：
  - 会话消息 / 频道消息使用 `after_seq` 补拉，不重复渲染；
  - 通知使用 `after_seq` 补拉，已读状态以服务端 `notification_read_cursors` 为准；未读判定：仅 `status IN ('pending','delivered')` 且 `seq_id > notification_read_cursors.last_read_seq`（无游标视为 0）为未读，`mark_notification_read` 置 `read` 并推进水线使 `seq_id <= last_read_seq` 视为已读；
  - 任务/聚合视图重新拉取全量快照并以 `task_id + revision_no` 对齐。
- 重连成功后不得自动重放写操作；仅对用户显式点击「重试」的操作复用同一 `client_request_id`。
- 同一 `client_request_id` 重复提交返回首次结果（`deduped`）；同键异载荷 `chat_message_conflict` 409，UI 提示冲突而非静默覆盖。

### 4.6 取消、撤销与旧结果拒绝渲染

- 任务卡与详情显示 `cancellation_state` 三态：已受理 / 正在停止 / 执行已终止；三态不得合并。
- 取消受理后：隐藏或禁用编辑/提交动作；旧 attempt 的写回在服务端被 `fencing_token` / `revision_no` 拒绝。
- 前端收到旧结果（`attempt_id` 非当前、`revision_no` 非当前、`lease` 已失效）时**不得渲染为最新结果**，显示 `state-stale` 并提示以服务端当前状态为准。
- 干预动作（暂停/恢复/取消/接手/转派）提交后先显示 `task-pending-confirm`，收到服务端 2xx 后才转正式状态；失败则回退并显示 `state-retryable`。

### 4.7 六态状态机（UI 级）

| 当前状态 | 事件 | 下一状态 |
| --- | --- | --- |
| Loading | 成功有数据 | 正常 / Empty |
| Loading | 403 | Forbidden |
| Loading | 网络/5xx | Retryable Error |
| 正常 | 部分子请求失败 | Partial Degradation |
| 正常 | 断线或版本不一致 | Stale-Pending Sync |
| Retryable Error | 重试成功 | 正常 / Empty |
| Stale-Pending Sync | 补齐成功且版本一致 | 正常 |
| Partial Degradation | 失败子项恢复 | 正常 |

任何写操作在 `State-Stale` / `Forbidden` 下禁用；在 `Partial Degradation` 下仅允许与可用子资源无关的动作。

---

## 5. Phase 7 原子切片计划、1:1 TDD 矩阵与系统验收退出门禁

### 5.1 原子切片（P7-S1..S8，冻结）

| 切片 | 范围 | 独占文件（实现时） | 关键交付 |
| --- | --- | --- | --- |
| P7-S1 | 迁移与数据层 | `migrations/023_*.sql`、`control_plane/db.py`、`control_plane/models.py`、`tests/test_phase7_migration_023.py` + §2.5 白名单 | 5 表 + 7 索引 + 22 触发器；ORM 映射；迁移字节零改 |
| P7-S2 | 工作台会话与控制投影 | `control_plane/gui_views.py`、`control_plane/team_chat.py`（会话部分）、`schemas.py`、`api.py`、`web/*` | 会话侧栏、消息分页、控制快路径、六态骨架 |
| P7-S3 | 团队群聊与通知 | `team_chat.py`、`schemas.py`、`api.py`、`web/*` | 频道、消息、@/引用/附件、唯一 AI 发言门禁、通知与已读水线 |
| P7-S4 | 任务中台与任务图 | `task_graph.py`、`gui_views.py`（任务）、`schemas.py`、`api.py`、`web/*` | 我的任务/全局任务、六维状态、动态图、三视图一致 |
| P7-S5 | 问题反馈与受限测试员 | `gui_views.py`（Bug）、`schemas.py`、`api.py`、`web/*` | Bug 中心/详情/复测；受限测试员全栈隔离 |
| P7-S6 | 成果、资源、Registry、知识 Skill | `gui_views.py`（成果/资源/Registry/知识）、`schemas.py`、`api.py`、`web/*` | `DeliverySummary`、发布/恢复链、Token 看板、知识 Skill 同屏 |
| P7-S7 | 治理、待办、搜索、诊断导出 | `gui_views.py`（治理/待办）、`diagnostics.py`、`schemas.py`、`api.py`、`web/*` | 待办中心、健康、全局搜索、脱敏导出 |
| P7-S8 | 真实 E2E 与全量回归 | `tests/stage7_gui_e2e/*`、Playwright 脚本、证据目录 | `E2E-GUI-A/B/C`、`E2E-H`、CORE-001–020 回归、产品刑部包 |

纪律：

- 每切片严格红灯先行：先写失败测试并冻结快照，再实现，再跑绿灯。
- 每切片独立 `grok` 只读复审通过后才进入下一片；不合并、不推送由总管另行决定。
- 切片间共享契约以本文件为准；任何偏离须正式修订本文件，不得由子 PRD 静默改写。

### 5.2 1:1 TDD 用例矩阵（冻结编号，共 50 条）

| 用例 ID | 类型 | 覆盖 | 断言要点 |
| --- | --- | --- | --- |
| `P7-MIG-POS-01` | 迁移 | 全新库 `001`→`023` | 23 份迁移、`/health.schema_version=023_...` |
| `P7-MIG-POS-02` | 迁移 | `022`→`023` 升级 | 幂等重复 migrate；旧数据保留 |
| `P7-MIG-POS-03` | 迁移 | ORM 往返 | 5 表插入/查询/更新（可变列）成功 |
| `P7-MIG-NEG-01` | 迁移 | `001`–`022` 字节 | SHA-256 零变化 |
| `P7-MIG-NEG-02` | 迁移 | 约束 | 重复频道键、通知未知 kind、自环任务边被拒 |
| `P7-MIG-NEG-03` | 迁移 | 触发器 | append-only、状态回退、水线回退、不可变列被拒 |
| `P7-MIG-NEG-04` | 迁移 | 外键 | `ON DELETE RESTRICT` 阻断删除被引用对象 |
| `P7-MIG-NEG-05` | 迁移 | 零 ALTER/DROP | `023` 文本零 `ALTER`/`DROP` 既有对象 |
| `P7-UI-POS-01` | UI | `GUI-003` Imperial Minimal | 深浅模式、键盘焦点、缩放、低动态、对比度、无重复标识与装饰冗余 |
| `P7-WB-POS-01` | 工作台 | 建会话 + 发消息 | 会话与 Thread 同事务；侧栏可见 |
| `P7-WB-POS-02` | 工作台 | 重连补拉 | `after_seq` 不重复、不丢消息 |
| `P7-WB-NEG-01` | 工作台 | 跨项目/他人私有会话 | 404，不泄露标题 |
| `P7-WB-NEG-02` | 工作台 | 同键异载荷 | `idempotency_conflict` 409 |
| `P7-CHAT-POS-01` | 群聊 | 人类发消息 + 引用 + @ + 附件 | 消息落 `router_inbox`，正文 `memory_artifacts`，引用边正确 |
| `P7-CHAT-POS-02` | 群聊 | 内阁 Router 发言 | 成功且 `speaker_kind='cabinet'` |
| `P7-CHAT-NEG-01` | 群聊 | 工部/刑部 Agent 发言 | `cabinet_speaker_forbidden` 403，零入队 |
| `P7-CHAT-NEG-02` | 群聊 | Worker 发言 | 403 `forbidden`，零入队 |
| `P7-CHAT-NEG-03` | 群聊 | 通知重复 `dedupe_key` | 返回既有通知，不重复提醒、不重复派单 |
| `P7-CHAT-NEG-04` | 群聊 | 两个内阁 Router | `cabinet_router_ambiguous` 409 |
| `P7-CHAT-NEG-05` | 群聊 | 群聊消息复用 `(scope_key, idempotency_key)` 幂等 | 同键同载荷回放不重复派单；同键异载荷 409 `chat_message_conflict` |
| `P7-NOTIFY-POS-01` | 通知 | `pending→delivered→read` | 时间戳与状态一致 |
| `P7-NOTIFY-POS-02` | 通知 | 断线 `after_seq` 补拉 | 遗漏事件全部可见，无重复 |
| `P7-NOTIFY-NEG-01` | 通知 | 水线回退 | 422 `read_cursor_regression`，原值保持 |
| `P7-NOTIFY-NEG-02` | 通知 | 他人通知已读 | 404 |
| `P7-TASK-POS-01` | 任务 | 我的任务排序 | 本人发起/负责/参与优先 |
| `P7-TASK-POS-02` | 任务 | 任务图父子/并行/返工 | 节点与边来自真实账本 |
| `P7-TASK-NEG-01` | 任务 | 任务边成环 | `task_link_cycle` 422，零落库 |
| `P7-TASK-NEG-02` | 任务 | 超过深度 | `task_link_depth_exceeded` 422 |
| `P7-TASK-NEG-03` | 任务 | 三视图版本不一致 | 服务端为准，UI `state-stale` |
| `P7-AGT-POS-01` | Agent | `GUI-010` Profile/Instance/Session/Node 分层 | 同 Profile 多实例、轮转可追溯、回收实例不误显示在线 |
| `P7-TL-POS-01` | 活动时间线 | `GUI-011` 时间线 | 真实事件/工具调用/结果码/Git SHA/PR/测试/交接包；脱敏、不显推理密钥与私人文件 |
| `P7-REG-POS-01` | Registry | `GUI-015` Agent Registry | Profile/职责/能力/认证/历史/动态实例与知识版本失效 |
| `P7-SKL-POS-01` | Skill | `GUI-016` Skill 同屏 | 候选/发布/更新/退役与 S1–S3、源证据、未发布不计正式 |
| `P7-BUG-POS-01` | Bug | 三报告聚一 Case | 保留三方报告人，单修复单 |
| `P7-BUG-POS-02` | Bug | 目标版本复测通过/失败 | 关闭/重开正确 |
| `P7-BUG-NEG-01` | Bug | 受限测试员越权任务/合并 | 403/404，零写 |
| `P7-BUG-NEG-02` | Bug | 受限测试员搜索/深链接/附件/导出 | 全部隔离；导出 403 |
| `P7-BUG-NEG-03` | Bug | 受限测试员访问频道列表/详情与尝试人类/内阁发言 | 一律 404 且 `router_inbox` 零入队 |
| `P7-OUT-POS-01` | 成果 | `DeliverySummary` 真实字段 | `plain_summary` 绑定 `diff_stat` + `evidence_refs` |
| `P7-OUT-NEG-01` | 成果 | 分支保护缺失/未核验 | 显式示警，不显示绿色 |
| `P7-RES-POS-01` | 资源 | 节点/队列/账号/Token 投影 | 实际/估算/未知三态正确，零密钥 |
| `P7-RES-NEG-01` | 资源 | 无权限控制他人设备 | 403 |
| `P7-GOV-POS-01` | 治理 | 待办聚合 | 审批/验收/复测/异常齐全，超时不等于批准 |
| `P7-GOV-NEG-01` | 治理 | 全局搜索越权 | 不可见对象不返回 |
| `P7-GOV-NEG-02` | 治理 | 诊断导出含敏感键 | 被脱敏或拒绝；导出审计落账 |
| `P7-E2E-GUI-A` | E2E | 个人研发全链 | 对话→Router→Mandate/分级→任务图→Agent→审查/Merge Gate→回奏 |
| `P7-E2E-GUI-B` | E2E | 群内 Bug 全链 | 原消息→Case 去重→FixTask→目标版本→复测→关闭/重开→回奏 |
| `P7-E2E-GUI-C` | E2E | 夜间离线 | 掉线→租约失效→等待/检查点恢复→新实例/Session→状态同步；取消与旧结果拒绝 |
| `P7-E2E-H` | E2E | 工程级体验 | 五人授权场景、受限测试员、真实 DOM、跨视图状态 |
| `P7-REG-CORE` | 回归 | CORE-001–020 | 既有 532+ 测试零回归；新增用例全绿 |

### 5.3 单机可真实执行 vs 必须保留外部标签（冻结）

单机可实测（Phase 7 工程验收范围）：

- 真实 FastAPI HTTP（TestClient 或回环）下的新增路由、权限、404、幂等、CAS；
- 真实 Playwright 浏览器 DOM：键盘、焦点、深浅色、窄屏、六态、五角色权限隔离、三视图一致；
- 真实 SQLite 迁移（全新库/升级/回滚演练）；
- 全量既有 532+ 测试回归与新增 Phase 7 测试；
- `E2E-GUI-A/B/C` 在单机真实服务 + 本地隔离 Git 仓库 + 模拟执行器上可执行的部分；
- `E2E-H` 工程级体验（不含 Phase 8 集中试用反馈）。

必须保留标签（不得在 Phase 7 标 PASS）：

| 项 | 标签 | 原因 |
| --- | --- | --- |
| 真实多物理机并发、断电休眠、网络分区 | `[暂不可行]` / `[待验证]` | 需要多台真实设备与故障注入 |
| 真实 KMS / 真实生产部署 | `[暂不可行]` | 无生产环境与密钥服务 |
| 真实 MCP 供应商计费 | `[暂不可行]` | 无付费调用授权 |
| PR #34 负向 A（HTTP 405）/ 负向 B（自批拒）/ 正向 C（三项 CI `success`）、认证只读 `/branches/main/protection` HTTP 200 | `[文档依据·未实测]` | 千巡已实测取证（`[文档依据·未实测]`）；Phase 7 不重复采集 |
| GH006 直推 `main` / 强推服务端拒绝探测、PR #34 未实际合并 | `[待验证]` | 写探测未执行、PR 未合并，与 §0.6 一致 |
| `TD-P0-GIT-001` 容器层 `git init` | `[待验证]` | 不得以宿主 linked worktree 冒充 |
| Phase 8 五人集中试用反馈 | 属 Phase 8 | 不在 Phase 7 范围 |

### 5.4 Phase 7 退出条件（冻结）

必须同时满足：

1. `GUI-001`–`GUI-018` 全部有实现与 1:1 用例证据；
2. `CORE-001`–`CORE-020` 全部工程回归通过；
3. `E2E-GUI-A/B/C` 与 `E2E-H` 真实 DOM 与真实链路证据齐备（外部项按 §5.3 保留标签）；
4. 六态、键盘、深浅色、窄屏、五角色权限隔离通过；
5. 既有 532+ 测试与 Phase 1–6 边界零回归；
6. `grok` 独立只读终审 PASS（P0=0 / P1=0 / P2=0）；
7. 产品刑部独立验收通过（工程验收不等于产品验收）；
8. 无未关闭工程门禁；
9. 证据绑定准确 SHA、环境、命令、退出码、产物、授权；
10. 未把外部待验证项标为通过，未以演示或 Mock 替代。

---

## 6. 冻结清单与自检记录

### 6.1 本文件冻结项

- GUI-001–018 与 CORE-001–020 全量映射与验收红线；
- 5 主导航 + 3 次级域、Imperial Minimal 令牌、Human Simplicity、三层风险、六态；
- 唯一新增迁移 `023` 的 5 表 / 7 索引 / 22 触发器完整 DDL；
- 26 个新增 `ACTION_ROLES` 键、14 个新增 Schema、17 个新增错误码；
- 30 条新增路由（10 条写路由 + 19 条只读投影 + 1 条写审计脱敏导出）、404 隔离、受限测试员全栈规则、内阁发言硬门禁；
- DOM `data-testid` 契约与三视图一致性、断线幂等、取消撤权；
- 8 个切片与 50 条 TDD 用例编号；单机实测与外部标签边界；退出条件。

### 6.2 本轮验证记录（本机）

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 基线核对 | `git -C .runtime/worktrees/v22-migration rev-parse HEAD` | `e7d0d857eb05b11204413952aeeee6ff6e124434`，分支 `v2.2-migration`；起草前基线工作区干净 `[实测]` |
| 迁移表清单 | 只读解析 `migrations/001`–`022` | 22 份；纯业务 89、纯 SQL `sqlite_master` 90、`db.py` 全量未过滤 91 张 `[实测]` |
| `023` 正负向 | 内存 SQLite 加载 `001`–`022` + `023` | 全绿，EXIT=0，96 表 / 118 触发器 / 158 索引（三套表 89→94 / 90→95 / 91→96）；33 项负向全拒绝 `[实测]` |
| 路由冲突 | 只读检索 `@router` 定义 | 无同方法同路径冲突；`/channels` 保持 `execution_channels` `[实测]` |
| 基线清单 | `python -B scripts/verify_baseline_manifest.py` | 见 §6.3 回执 |
| 文档检查 | `python -B scripts/verify_stage0.py` | 见 §6.3 回执 |
| 工作区 | `git -C .runtime/worktrees/v22-migration status --porcelain -uall` | 起草前基线工作区干净；修订落盘后仅有唯一未跟踪文件 `?? docs/contracts/phase7-gui-system-acceptance-contracts.md`；`git diff --check` 针对已追踪变更 EXIT=0，本新文件的无 BOM / 0 CRLF / 末尾单 LF / 0 行尾空白由独立字节校验脚本实测通过 |
| 空白错误 | `git -C .runtime/worktrees/v22-migration diff --check` | EXIT=0 |

### 6.3 交付回执（填写实际输出）

- 文件：`docs/contracts/phase7-gui-system-acceptance-contracts.md`
- 编码：UTF-8 无 BOM、纯 LF、0 处 CRLF、末尾单 LF。
- 字节数：见本轮最终回执。
- SHA-256：见本轮最终回执。
- 是否需要 `023` 迁移：是（1 份，5 表）。
- 拟定切片数：8（P7-S1..P7-S8）。
- 冻结清单自哈希：本文件落盘后计算并登记。

### 6.4 未决与风险

- `TR-P7-MIGRATION-ASSERTIONS-001` 已签发于 `docs/plans/phase0-phase1-contract-prep.md`；`023` 仍须由 P7-S1 在白名单生效后按白名单落盘，此前迁移计数保持 22。
- 真实 Playwright 浏览器在受限沙箱可能不可用；若被拒，按纪律记录“浏览器 DOM 未实测”，不得以静态截图替代 `[待验证]`。
- 真实多机、KMS、生产部署、供应商计费、Phase 8 试用反馈保持外部标签。
- 本文件状态为 `FROZEN`，自 P7-S1 起作为实现依据；§2.3 DDL 蓝图字节保持 SHA-256 `84f5dd54e154a9778315a9c79d1d2f367af577f689705eefcfcf215288af348d` 不变。

---

**END OF FROZEN CONTRACT**
