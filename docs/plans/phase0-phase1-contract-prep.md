# Phase 1 契约冻结准备

状态：待 Phase 0 执行器、数据库证据（外部分支保护正式配置及真实正负向验收已按 [ADR-09_FINAL](../adr/ADR-09_FINAL.md) 后移 Phase 6，Phase 0 仅保留可行性调查+风险登记+临时研发隔离方案真实验证）。依据 [有效 PRD 与路线图](../governance/BASELINE_MANIFEST.json) 以及 [V3.1 第九章](../governance/V3.1_AUTONOMY_MANDATE.md)。大白龙不是大肥龙已静态核对旧实现，资源参数与接口细节等实测收敛后冻结。此表用于选择最小完整切片及负向验收。

| 冻结项 | 复用与设计边界 | Phase 1 必须验证 |
| --- | --- | --- |
| Node、Daemon、Profile、Instance、Session | 复用 Worker 设备身份和 boot 代际；分别定义五种对象身份、关联、失联保护和重建 | 同节点多实例共存；守护进程换代后拒绝旧世代写入；轮转保留工作及授权关联 |
| RBAC 与 Task Mandate | 复用身份、项目成员和拒绝审计；冻结所有者授权、项目 RBAC、Profile、任务限制的交集及撤销重验 | 越项目、无有效 Mandate、子任务扩大权限和授权撤销后继续执行均被拒绝 |
| 多维预算 | 复用事务、幂等键、租约占槽及追加审计；冻结槽位、次数、可强制上界、精确 Token/金额、原子预留、父子归集、幂等结算和释放、未知用量占用、恢复与对账。执行器不可强制限制的调用保持阻断 | 两个并发申请竞争同一预算时整笔拒绝超限方；父子避免重复计费；重复回执幂等；确认停止后释放执行槽，未知消耗保留至可信对账 |
| Task 生命周期 | 复用修订、事件和租约；冻结暂停、取消、修订失效和重启后协同 | 用新修订、取消和异常退出分别验证旧写拒绝及任务接力 |
| Agent 生命周期 | 冻结创建、启动、运行、空闲、暂停、恢复、回收及失败状态，让 Daemon、Profile、Instance、Session 保持各自寿命 | 节点失联后停止分配，恢复重验授权与预算；失败轮转仍可查旧 Session 证据 |
| 兼容迁移 | 保留已批准迁移和校验；冻结追加顺序、旧 ID/FK、运行中租约、客户端兼容及故障恢复策略 | 以临时库验证旧版本升级、失败中断和备份恢复，验证历史数据及保留的旧接口 |

旧配额评估的并发测试允许两个竞争者都通过评估。原子预留需要可执行的事务契约及测试，保留旧评估接口原行为。[旧并发评估测试](../../tests/stage6_org_governance/test_org_governance.py)

探针按 Roadmap 以 1–2 天作为候选时间盒，受阻时保留真实证据。证据就绪后由总管组织契约冻结，大白龙不是大肥龙负责 D3/D4 核心切片，Grok 独立复核。资源计划按可验证的并发、调用和模型许可逐切片记录。

2026-11-27 所有者签发 [ADR-08_FINAL](../adr/ADR-08_FINAL.md)（[权威索引](../governance/BASELINE_MANIFEST.json) 第 9 条目 architecture_delta，ACTIVE）后，按其 §6 在契约冻结前同步补充下列 Phase 1 增量冻结项；既有六项冻结项与状态行不变，不推倒现有合规控制面资产。

同日所有者签发 [ADR-09_FINAL](../adr/ADR-09_FINAL.md)（manifest kind architecture_delta，version ADR-09_FINAL，ACTIVE，条目生效日期 2026-11-27）：按其 §1.3，Phase 1–5 在安全隔离迁移环境正常推进，须确保研发 Agent 无法绕过隔离改正式分支（禁直推 `main`、禁强推、禁改写已推送历史）；按其 §1.1/§1.2，Phase 0 仅保留外部分支保护可行性调查、风险登记与临时研发隔离方案真实验证，正式配置及真实正负向验收后移 Phase 6 承接（见下表 Phase 6 行）；临时研发隔离方案真实验证仍为 Phase 0 待验证项，不以流程记录冒充强制隔离。

| ADR-08 增量冻结项 | 复用与设计边界 | Phase 1 必须验证 |
| --- | --- | --- |
| T 停止准入与能力证据 | 取消固定 T1–T4 作为运行时准入与 GUI 强制标签（ADR §1.1）；准入由 Agent Profile、当前模型能力、可用工具、执行环境、已验证能力证据与当前任务授权共同决定；历史 T 字段停止参与新任务准入，不改已应用迁移（ADR §1.2） | 同一 Profile 切换模型、工具或执行环境后准入结果允许变化；缺能力证据时拒绝放行；历史数据库与回归保持兼容 |
| P 三档与公平性 | P0–P3 收敛为 Urgent/Normal/Background（ADR §1.3）；Urgent 优先获得下一可用且合规的执行槽，不建设强制抢占、检查点迁移与恢复机制；Background 防止持续负载下永久饥饿；不得借优先级提升突破权限、预算与资源上限 | 加急任务优先获得下一可用槽且不中断运行中任务；Background 持续负载不永久饥饿；提权突破被拒绝 |
| D/M/R 正交 | D1–D4（难度与模型/上下文预算）、M1–M3（合并风险）、R0–R3（构建发布风险）独立保留，不得合并（ADR §1.4）；准入与门禁由确定性策略与真实证据判定 | D1 简单修改可触发 M3 高风险合并判断；三维度互不吞并 |
| 人类归属与授权分离 | initiator_id 永久可追溯、current_owner_id 默认发起人（ADR §3.2）；项目内有权成员自然接手与转接走同一确定性归属变更服务，原子更新加版本校验（ADR §3.3/3.4）；目标修订与主责归属解耦（ADR §3.5）；任何归属变化不得扩大 Task Mandate、工具、数据访问、预算、项目权限或 M3/R3 审批（ADR §3.8） | 默认主责正确；原主责离线不阻塞接手与转接；单纯归属变更不中断 Worker；并发接手无静默覆盖；归属变化不扩大任何权限 |
| 无主任务策略与资源结算 | Agent 基于已授权事件主动立案允许 current_owner_id 为空，Task Mandate 封顶于项目级预授权自主策略，默认仅只读诊断、巡检与低风险修复（ADR §3.6）；阻塞、预算告警或需人工决策时路由团队群聊/待认领队列，超时自动挂起并安全停止；释放可回收执行槽与未消耗预算，已消耗额度正常结算，未知消耗保守占用至可靠对账 | 无主任务超出封顶策略被拒绝；阻塞正确路由与超时挂起；可回收资源释放、已消耗结算与未知保守占用正确 |
| 5 类外部边界可替换接口 | 仅 Executor Adapters、Tools/MCP、Skills、Git/CI Adapter、LLM/Model Client 五类定义 Protocol/ABC 可替换边界（ADR §5.2）；内部核心模块保持标准包结构，禁止多余动态装配层与无意义接口转发层 | 五类外部边界按契约独立替换与测试；仓库无多余动态插件基础设施 |
| 核心共享事务与失效阻断 | Ledger、RBAC/Mandate、Budget Engine、Lease/Fencing、Scheduler、Event Engine、Memory Engine、Watchdog、Merge Gate 共享同一数据库事务上下文（ADR §5.2）；身份、RBAC、原子预算、Lease/Fencing、账本一致性、执行点鉴权、Merge Gate 与审计为强制边界；核心强制服务初始化失败或缺失必须阻断相关运行（ADR §5.3） | 适配器替换不破坏权限、预算、Merge Gate 与核心数据库事务原子性；核心服务缺失时相关运行启动即阻断 |

## 后续契约增量（Phase 2–8 契约入口）

各 Phase 负责人在契约冻结时以下列裁决为入口。全部条目已由 ADR-08_FINAL 批准；阶段门禁归属增量由 [ADR-09_FINAL](../adr/ADR-09_FINAL.md)（2026-11-27 所有者裁决）批准，实现与验收状态按各切片另行登记，不在此写成已实现。

| Phase | 契约入口（ADR-08_FINAL / ADR-09_FINAL 条款） | 冻结/实施/验收状态 |
| --- | --- | --- |
| Phase 2 | scope_key 映射独立 Router Session ID，不提前建设多租户上下文容器（ADR §2.3）；轻量 router_inbox 复用中央数据库，直接共享 Phase 3 事件表 event_id 主键与基础字段，支持持久入队、原子领取、去重、崩溃重领、幂等处理与作用域内顺序（ADR §2.4）；批处理保留每条消息独立事件身份、发送者、到达顺序、作用域、权限来源与引用关系（ADR §2.1）；暂停、取消、状态查询与合法接手走确定性控制快路径，不等待 Router 推理（ADR §2.5）；最小自然协作接口：归属变更复用同一确定性服务，GUI 直调 Harness（ADR §3.7）；GUI-P0 最小闭环与 1 条真实可试用 DeliverySummary（ADR §6）；复杂背压留给 Phase 3，全量视图留给 Phase 7 | 待契约冻结 |
| Phase 3 | 在 router_inbox 基础上演进 Subscription、Pass-through 与背压，不建第二套消息系统，与 Phase 2 共用事件身份（ADR §2.4）；顺序与幂等机制、取消已受理/正在停止/执行已终止三态，及版本校验与 Lease/Fencing 阻断过期结果（ADR §2.7）；冲突事件先过滤越权再走确定性策略，任务取消优先于尚未生效的普通修订（ADR §2.6） | 待契约冻结 |
| Phase 4 | Router Session 同步约束记忆召回权限、Reference Graph 引用访问与 Inline & Spill 内容读取权限，同域召回与引用不越作用域（ADR §2.3） | 待契约冻结 |
| Phase 5 | 无主自治兜底：项目级自主策略封顶、阻塞路由团队群聊/待认领队列、超时挂起与资源结算（ADR §3.6 硬约束） | 待契约冻结 |
| Phase 6 | 门禁：归属变化不得扩大 Mandate 与 M3/R3 审批（ADR-08 §3.8）；Lease/Fencing、Merge Gate 与账本事务为强制边界，适配器替换不得绕过、禁用或拆散核心原子事务（ADR-08 §5.3）；真实外部分支保护 + Merge Gate 验收为 Phase 6 退出前置，未通过不得进入 Phase 7（ADR-09 §1.2/§1.4，自 Phase 0 后移承接） | 待契约冻结 |
| Phase 7 | 真实 DOM 全量验收：GUI-001–018 全部必交能力、E2E-GUI-A/B/C 与 E2E-H 工程级真实 DOM（ADR §4.6） | 待契约冻结 |
| Phase 8 | 五人集中试用体验验收；Phase 7 不以前置试用反馈为条件，也不因此降低工程验收要求（ADR §4.6；V3.1 §19） | 待契约冻结 |

### DeliverySummary 契约要点（Phase 2 起生效）

- 结构化投影视图，不建第二套事实源；候选字段 delivery_id、artifact_ref/build_ref、source_revision、plain_summary、try_entry、unavailable_reason、risk_plain_warning、evidence_refs（ADR §4.4）。
- plain_summary 生成必须绑定真实 diff_stat 与 evidence_refs；默认成果卡片旁始终并排展示 1 行客观机器状态角标（如变更文件数、自动检查/门禁通过状态），防止文字摘要报喜不报忧。
- 风险状态、交付可用性、权限及门禁状态强制取自 Harness 权威数据，禁止模型自称可用或生成虚假预览链接。
- 风险提示、操作确认与硬阻断三分离：风险提示展示当前风险、审批状态与限制，不要求查看时重复确认，且不得仅隐藏在高级详情；操作确认仅限有权用户实际发起高风险或不可逆审批时明确展示影响范围；硬阻断在无权、门禁未通过或安全条件不满足时确定性拒绝，不可通过普通确认绕过（ADR §4.5）。

## 正式技术任务修订 TR-P1-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-11-30 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（第 29/31 行内部技术决策权）签发，登记于本既有准备计划，不新增治理文件；核证通过前不生效，不得据此修改任何测试文件。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（第 748 行"旧回归零修改"）给予唯一有界例外——既有 11 个 Stage 2–7 回归测试文件中的迁移总数期望与最新迁移版本期望，允许随后续纯追加迁移（首个为 `016` 预算迁移）机械同步更新。
- **理由**：`014+` 纯追加迁移每新增一份，`health["migrations"]`、`schema_version` 及迁移清单枚举必然推进；无此例外则每次纯追加都与 §5.1(5) 字面冲突，`016` 预算切片将无合法可审查范围。例外仅覆盖计数/版本字面量推进，不授权任何业务断言修改。
- **精确白名单（11 路径，相对仓库根，自当前工作树 `git diff` 实测核实，非简称拼凑）**：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 15` 类计数断言推进到新总数；`schema_version == "015_phase1_rbac_mandates"` 类最新版本断言替换为新版本串；迁移清单枚举与反向源码扫描断言追加新版本行（含既有 `stems[-1]` 最新文件期望更新）。当前工作树中 `014`/`015` 合入对白名单 11 文件的既有改动（`== 13` → `== 15`、`"013_knowledge_skill_ledger"` → `"015_phase1_rbac_mandates"`）即属此形态；后续切片按同形态推进（如 `== 15` → `== 16`），禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言（表结构、触发器、状态机、原因码、鉴权与 403/404/409/422 语义等）；历史 `migrations/001`–`013` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；两份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件，禁止不核实路径直接批量 `15` 改 `16`。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B -m unittest discover -s tests -v`、`git diff --check`；临时隔离库应用全部迁移并核对 `schema_migrations` 版本集合与 SHA-256 一致；除该切片自身新增文件外，白名单外 `git diff` 必须为空。
- **回滚边界**：例外仅对单个纯追加迁移切片的断言同步有效，该切片验收后自动失效，下一次纯追加迁移须按本形态重新登记执行、不得援引扩张；验收发现白名单外漂移时整笔回滚该切片测试改动，本修订不提供追溯豁免。

## 正式技术任务修订 TR-P1-MIGRATION-ASSERTIONS-002（待 Grok 核证后生效）

2026-12-03 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（第 29/31 行内部技术决策权）签发，登记于本既有准备计划，不新增治理文件；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落库 `017`。前任 `TR-P1-MIGRATION-ASSERTIONS-001` 已随 `016_phase1_budget_engine.sql` 验收通过自动失效，本修订是其单一后继，不改变其历史记录。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（第 748 行"旧回归零修改"）给予唯一有界例外——为单份纯追加迁移 `017_phase1_lifecycle_and_adr08.sql`（一次性统一收口核心契约第 4 节任务/Agent 生命周期增量列与索引、第 5.2 节 `P1-MIG-NEG-03` 相关表/列支持，以及 ADR-08 增量契约第 ①–⑤ 节全部 schema 变更，使 Phase 1 后续所有功能切片均无需再新增 `.sql` 迁移）同步更新白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`16` → `17`、`"016_phase1_budget_engine"` → `"017_phase1_lifecycle_and_adr08"`。
- **理由**：`014+` 纯追加迁移每新增一份，`health["migrations"]`、`schema_version` 及迁移清单枚举必然推进；无此例外则每次纯追加都与 §5.1(5) 字面冲突。本次以单一 `017` 切片统一收口剩余 Phase 1 schema，此后 Phase 1 功能切片不再新增迁移。例外仅覆盖计数/版本字面量推进，不授权任何业务断言修改。两份冻结契约原字节不改，实际迁移编号顺延为 `014`–`017` 纯追加演进。
- **精确白名单（11 路径，相对仓库根）**：2026-12-03 只读检索实测 `016_phase1_budget_engine` / `migrations` 计数 `16` 断言精确落在下列 11 文件；`tests/stage2_*`–`tests/stage7_*` 中无第 12 个同类硬编码迁移数回归文件（`tests/stage2_admission`、`tests/stage1_worker`、`tests/stage1` 使用 `len(migration_files)` 动态口径，不在例外范围；`tests/test_phase1_budget.py`、`tests/test_phase1_migration_recovery.py` 属 Phase 1 自身套件，随切片按既有形态同步，不属本例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 16` 类计数断言推进到 `17`；`schema_version == "016_phase1_budget_engine"` 类最新版本断言替换为 `"017_phase1_lifecycle_and_adr08"`；迁移清单枚举与反向源码扫描断言追加新版本行（含既有 `stems[-1]` 最新文件期望更新）。当前工作树中 `016` 合入对白名单 11 文件的既有改动（`== 15` → `== 16`、`"015_phase1_rbac_mandates"` → `"016_phase1_budget_engine"`）即属此形态；本切片按同形态推进（`== 16` → `== 17`、`"016_phase1_budget_engine"` → `"017_phase1_lifecycle_and_adr08"`），禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言（表结构、触发器、状态机、原因码、鉴权与 403/404/409/422 语义等）；历史 `migrations/001`–`016` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；两份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件，禁止不核实路径直接批量 `16` 改 `17`。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B -m unittest discover -s tests -v`、`git diff --check`；临时隔离库应用全部迁移并核对 `schema_migrations` 版本集合与 SHA-256 一致；除该切片自身新增文件外，白名单外 `git diff` 必须为空。
- **回滚边界**：例外仅对单个纯追加迁移切片的断言同步有效，该切片验收后自动失效，下一次纯追加迁移须按本形态重新登记执行、不得援引扩张；验收发现白名单外漂移时整笔回滚该切片测试改动，本修订不提供追溯豁免。本修订仅对 `017` 单一切片有效，不得用于任何其他迁移。

## 正式技术任务修订 TR-P2-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-07 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 2 最小契约](../contracts/phase2-runtime-gui-p0-contracts.md) §0.2/§5.1/§6 签发，纯追加登记于本既有准备计划（不改原第 1–101 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `018`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）与 `TR-P1-MIGRATION-ASSERTIONS-002`（`017`）均已随对应切片验收自动失效，本修订为 Phase 2 单份纯追加迁移 `018` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 2 单份纯追加迁移 `migrations/018_phase2_runtime_router_gui.sql`（承载 `router_scope_sessions`、`router_inbox` 表、索引与身份列不可变 `BEFORE UPDATE` 触发器，一次性满足 Phase 2 全部 schema 增量，此后 Phase 2 后续切片 `P2-S2..S5` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`17` → `18`、`"017_phase1_lifecycle_and_adr08"` → `"018_phase2_runtime_router_gui"`。
- **迁移断言规格（`018` 必测验收）**：
  1. 迁移文件总数 `17` → `18`，`migrations/001`–`017` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；
  2. 新表 `router_scope_sessions`（`router_session_id` 主键、`scope_key` UNIQUE、`project_id` 外键、`visibility_scope` 4 枚举 CHECK）与 `router_inbox`（`event_id` 主键、`event_type`、`seq_id` UNIQUE、`sender_actor_id` 外键、`permission_source`、`project_id` 外键、`task_id` 可空外键、`reference_refs_json`、`scope_key`、`visibility_scope` 4 枚举 CHECK、`conversation_ref`、`UNIQUE(scope_key, idempotency_key)`、`payload_ref`、`payload_sha256`、`status` 5 枚举 CHECK、`claim_owner`/`claim_at`/`lease_expires_at`/`fencing_token`/`batch_id`/`attempt_count`/`last_error_code`/`created_at`/`updated_at`/`version`）及索引 `idx_router_inbox_claim`、`idx_router_inbox_lease`、`idx_router_inbox_batch` 存在；
  3. 身份列不可变 `BEFORE UPDATE` 触发器生效：尝试改写 `router_inbox` 的 `event_id` / `scope_key` / `idempotency_key` / `created_at` 或 `router_scope_sessions` 的 `router_session_id` / `scope_key` 时，SQLite 确定性 `ABORT` 拒绝；
  4. 临时隔离库升级（全量全新迁移及从 `017` 升级至 `018`）及幂等重跑后，`PRAGMA foreign_keys = 1` 且 `PRAGMA integrity_check` 返回 `ok`，`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 路径，相对仓库根）**：2026-12-07 只读扫描实测 `017_phase1_lifecycle_and_adr08` / 硬编码 `== 17` 迁移计数断言精确落在下列 11 份 Stage 2–7 文件（另有 3 份 Phase 1 自身测试 `tests/test_phase1_budget.py`、`tests/test_phase1_migration_017.py`、`tests/test_phase1_migration_recovery.py` 随切片按既有形态同步，不属旧 Stage 例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 17` 类计数断言推进到 `18`；`schema_version == "017_phase1_lifecycle_and_adr08"` 类最新版本断言替换为 `"018_phase2_runtime_router_gui"`；迁移清单枚举与反向源码扫描断言追加 `"018_phase2_runtime_router_gui"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`017` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；三份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`integrity_check` 与 `foreign_key_check`；除 `P2-S1` 自身新增/改动文件与 3 份 Phase 1 迁移字面量同步外，白名单外旧 Stage 测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `018_phase2_runtime_router_gui.sql` 单一切片有效，验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。

## 正式技术任务修订 TR-P3-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-08 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 3 最小契约](../contracts/phase3-event-communication-contracts.md) §0.2/§1.2/§1.3/§1.5/§5.5/§6 签发，纯追加登记于本既有准备计划（不改原第 1–130 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `019`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）、`TR-P1-MIGRATION-ASSERTIONS-002`（`017`）与 `TR-P2-MIGRATION-ASSERTIONS-001`（`018`）均已随对应切片验收自动失效，本修订为 Phase 3 单份纯追加迁移 `019` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 3 单份纯追加迁移 `migrations/019_phase3_event_communication.sql`（承载 `event_threads`、`event_thread_events`、`event_subscriptions`、`event_deliveries`、`event_references`、`async_tool_calls` 6 张纯追加旁表、索引与不可变/append-only 触发器，复用 `018` `router_inbox.event_id` 主键且不建第二套消息系统，一次性满足 Phase 3 全部 schema 增量，此后 `P3-S2..S4` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`18` → `19`、`"018_phase2_runtime_router_gui"` → `"019_phase3_event_communication"`。
- **迁移断言规格（`019` 必测验收）**：
  1. 迁移文件总数 `18` → `19`，`migrations/001`–`018` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；
  2. 6 张纯追加新表全部列、外键（`ON DELETE RESTRICT`）与 CHECK 约束存在：
     - `event_threads`（`thread_id` 主键、`project_id`、`visibility_scope` 4 枚举 `'project_internal','channel_public','personal_private','restricted_test'`、`thread_kind` 3 枚举、`thread_key`、`created_at`、`version`）；
     - `event_thread_events`（`PRIMARY KEY(event_id, thread_id)`、`project_id`、`visibility_scope` 同 4 枚举、`linked_at`）；
     - `event_subscriptions`（`subscription_id` 主键、`thread_id`、`subscriber_actor_id` 引用 `agent_identities(id)`、`project_id`、`visibility_scope` 同 4 枚举、`mandate_id`、`status` 3 枚举、`created_by`、`created_at`/`updated_at`/`version`）；
     - `event_deliveries`（`delivery_id` 主键、`event_id`、`subscription_id`、`project_id`、`status` 8 态 `'pending','waiting','delivered','acked','declined','failed','blocked','dead_letter'`、`attempt_count`、`idempotency_key`、`claim_owner` 引用 `agent_identities(id)`、`claim_at`/`lease_expires_at`/`next_retry_at`/`fencing_token`/`last_error_code`/`created_at`/`updated_at`/`version`）；
     - `event_references`（`ref_id` 主键、`project_id`、`source_event_id` 可空外键、`source_object_type`/`target_object_type` 11 枚举、`source_object_id`/`target_object_id`、`relation` 7 枚举、`created_at`）；
     - `async_tool_calls`（`call_id` 主键、`project_id`、`event_id`、`task_id`/`agent_instance_id`/`session_id` 可空外键、`tool_name`、`status` 5 枚举、`request_ref`/`request_sha256` 64 位小写 hex CHECK、`result_ref`/`result_sha256` 非空时 64 位小写 hex CHECK、`cancel_requested_at`、`fencing_token >= 1` 默认 1、`idempotency_key`/`created_at`/`updated_at`/`version`）；
  3. 5 个具名唯一索引（`uq_event_threads_project_key`、`uq_event_subscriptions_thread_actor`、`uq_event_deliveries_subscription_event`、`uq_event_references_edge`、`uq_async_tool_calls_project_idem`）与 6 个查询索引（`idx_event_deliveries_claim`、`idx_event_deliveries_event`、`idx_event_references_source`、`idx_event_references_target`、`idx_async_tool_calls_event`、`idx_async_tool_calls_status`）均存在；
  4. 不可变与 append-only 触发器生效：`BEFORE UPDATE` 拒绝改写 `event_threads`（`thread_id`/`project_id`/`thread_key`/`created_at`）、`event_thread_events`（全列含 `visibility_scope`）、`event_subscriptions`（`subscription_id`/`thread_id`/`subscriber_actor_id`/`project_id`/`visibility_scope`/`created_by`/`created_at`）、`event_deliveries`（`delivery_id`/`event_id`/`subscription_id`/`project_id`/`created_at`）、`async_tool_calls`（`call_id`/`event_id`/`project_id`/`created_at`）；`event_references` 的 `BEFORE UPDATE`（全列含 `source_event_id`）与 `BEFORE DELETE` 一律 `ABORT` 拒绝；
  5. 临时隔离库升级（全量全新迁移及从 `018` 升级至 `019`）及幂等重跑后，`PRAGMA foreign_keys = 1` 且 `PRAGMA integrity_check` 返回 `ok`，`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 路径，相对仓库根）**：2026-12-08 只读扫描实测 `018_phase2_runtime_router_gui` / 硬编码 `== 18` 迁移计数断言精确落在下列 11 份 Stage 2–7 文件（另有 4 份既有 Phase 1/2 自身迁移测试 `tests/test_phase1_budget.py`、`tests/test_phase1_migration_017.py`、`tests/test_phase1_migration_recovery.py`、`tests/test_phase2_migration_018.py` 随切片按既有形态同步，不属旧 Stage 例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 18` 类计数断言推进到 `19`；`schema_version == "018_phase2_runtime_router_gui"` 类最新版本断言替换为 `"019_phase3_event_communication"`；迁移清单枚举与反向源码扫描断言追加 `"019_phase3_event_communication"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`018` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；四份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`integrity_check` 与 `foreign_key_check`；除 `P3-S1` 自身新增/改动文件与 4 份 Phase 1/2 迁移字面量同步外，白名单外旧 Stage 测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `019_phase3_event_communication.sql` 单一切片有效，P3-S1 验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。

## 正式技术任务修订 TR-P4-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-09 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 4 最小契约](../contracts/phase4-memory-context-contracts.md) §0.3/§1.2/§1.3/§1.4/§6.1/§7 签发，纯追加登记于本既有准备计划（不改原第 1–166 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `020`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）、`TR-P1-MIGRATION-ASSERTIONS-002`（`017`）、`TR-P2-MIGRATION-ASSERTIONS-001`（`018`）与 `TR-P3-MIGRATION-ASSERTIONS-001`（`019`）均已随对应切片验收自动失效，本修订为 Phase 4 单份纯追加迁移 `020` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 4 单份纯追加迁移 `migrations/020_phase4_memory_context.sql`（承载 `memory_artifacts`、`memory_references`、`context_assessments`、`session_budget_configs`、`session_context_states`、`session_checkpoints`、`session_handoff_packets` 7 张纯追加旁表、8 个具名唯一索引、5 个查询索引与不可变/单向/append-only 触发器，复用 `013` 礼部、`014` `agent_profiles`/`agent_sessions`、`016` 预算与 `019` `router_inbox.event_id` 且零 `ALTER`/`DROP` 既有对象，一次性满足 Phase 4 全部 schema 增量，此后 `P4-S2..S4` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`19` → `20`、`"019_phase3_event_communication"` → `"020_phase4_memory_context"`。
- **迁移断言规格（`020` 必测验收）**：
  1. 迁移文件总数 `19` → `20`，`migrations/001`–`019` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；`020` 为纯追加且零 `ALTER`/`DROP` 既有表、列、索引或触发器；
  2. 7 张纯追加新表全部列、外键（`ON DELETE RESTRICT`）与 CHECK 约束存在：
     - `memory_artifacts`（`artifact_id` 主键、`project_id`、`task_id`/`session_id`/`event_id` 可空外键、`artifact_kind` 6 枚举、`storage_mode` 2 枚举 `'inline','spill'`、`storage_ref`、`storage_sha256` 64 位小写 hex CHECK、`raw_preserved = 1`、`byte_size >= 0`、`token_estimate` 可空非负、`measurement_kind` 3 枚举、`visibility_scope` 4 枚举、`retention_class` 5 枚举、`ttl_at`、`credential_scan = 'clean'`、`idempotency_key`、`created_by`、`created_at`、`version >= 1`）；
     - `memory_references`（`mem_ref_id` 主键、`project_id`、`source_artifact_id`、`target_object_type` 14 枚举、`target_object_id`、禁自引用 CHECK、`relation` 7 枚举、`created_at`）；
     - `context_assessments`（`assessment_id` 主键、`project_id`、`task_id`、`revision_id` 可空外键、`scope_score`/`dependency_score`/`clarity_score`/`verification_score` 各 0..3、`difficulty` D1–D4、`evidence_complete` 0/1、`policy_version`、`superseded_by` 自引用可空外键、`idempotency_key`、`created_by`、`created_at`、`version >= 1`）；
     - `session_budget_configs`（`config_id` 主键、`project_id`、`profile_id`、`difficulty` D1–D4、`context_capacity_tokens` 1024..2097152、`output_reserve_tokens >= 0` 且 `< context_capacity_tokens`、`soft_compress_ratio` 1..99、`hard_rotate_ratio` 1..100 且 `soft_compress_ratio < hard_rotate_ratio`、`floor(context_capacity_tokens * hard_rotate_ratio / 100) <= context_capacity_tokens - output_reserve_tokens`、`policy_version`、`created_by`、`created_at`/`updated_at`、`version >= 1`）；
     - `session_context_states`（`session_id` 主键引用 `agent_sessions(id)`、`project_id`、`profile_id`、`difficulty` D1–D4、`config_id` 可空外键、`context_capacity_tokens >= 1024`、`output_reserve_tokens >= 0`、`soft_compress_tokens >= 0`、`hard_rotate_tokens >= 1`、`soft_compress_tokens < hard_rotate_tokens`、`hard_rotate_tokens <= context_capacity_tokens - output_reserve_tokens`、`used_tokens >= 0` 且 `<= context_capacity_tokens`、`conservative_upper_bound_tokens IS NULL OR conservative_upper_bound_tokens >= used_tokens`、`measurement_kind` 3 枚举、`state` 5 枚举、`last_checkpoint_id` 引用 `session_checkpoints(checkpoint_id)`、`updated_at`、`version >= 1`）；
     - `session_checkpoints`（`checkpoint_id` 主键、`project_id`、`session_id`、`artifact_id`、`checkpoint_seq >= 1`、`idempotency_key`、`created_by`、`created_at`、`version >= 1`）；
     - `session_handoff_packets`（`handoff_id` 主键、`project_id`、`task_id`/`revision_id`/`mandate_id` 可空外键、`previous_session_id`、`new_session_id NOT NULL`、`old_lease_end_proof`、`goal_acceptance_ref`、`git_sha`、7 个必含 JSON 列、`credential_scan = 'clean'`、`recovery_status` 3 枚举、`(recovery_status != 'blocked' OR blocked_reason IS NOT NULL)`、`idempotency_key`、`created_by`、`created_at`/`updated_at`、`version >= 1`）；
  3. 8 个具名唯一索引（`uq_memory_artifacts_project_idem`、`uq_memory_references_edge`、`uq_context_assessments_project_idem`、`uq_active_assessment_per_task_rev`、`uq_session_budget_configs_profile_difficulty_policy`、`uq_session_checkpoints_session_seq`、`uq_session_checkpoints_project_idem`、`uq_session_handoff_packets_project_idem`）与 5 个查询索引（`idx_memory_artifacts_scope`、`idx_memory_artifacts_task`、`idx_memory_artifacts_session`、`idx_memory_references_source`、`idx_memory_references_target`）均存在；
  4. 不可变、单向迁移与 append-only 触发器生效：`memory_artifacts`（核心列不可变、`storage_mode` 仅 `'inline'->'spill'` 单向、`BEFORE DELETE` 仅放行 `artifact_kind='recall_view' AND retention_class='ephemeral'`）、`memory_references`（全列 `BEFORE UPDATE`/`BEFORE DELETE` `ABORT`）、`context_assessments`（核心列不可变、`superseded_by` 仅 `NULL->非 NULL` 单向）、`session_budget_configs`（`config_id`/`project_id`/`profile_id`/`difficulty`/`policy_version`/`created_at` 不可变）、`session_context_states`（`session_id`/`project_id`/`profile_id`/`difficulty`/`config_id`/`context_capacity_tokens`/`output_reserve_tokens`/`soft_compress_tokens`/`hard_rotate_tokens` 不可变）、`session_checkpoints`（全列不可变且 `BEFORE DELETE` `ABORT`）、`session_handoff_packets`（`handoff_id`/`project_id`/`task_id`/`revision_id`/`mandate_id`/`previous_session_id`/`new_session_id`/`created_at` 与全部必含字段列不可变、`recovery_status` 仅 `pending->recovered|blocked` 单向、`BEFORE DELETE` `ABORT`）；
  5. 临时隔离库升级（全量全新迁移及从 `019` 既有数据升级至 `020`）及幂等重跑后，`PRAGMA foreign_keys = 1`、`PRAGMA journal_mode` 为 `wal`、`PRAGMA integrity_check` 返回 `ok`、`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 路径，相对仓库根）**：2026-12-09 只读扫描实测 `019_phase3_event_communication` / 硬编码 `== 19` 迁移计数断言精确落在下列 11 份 Stage 2–7 文件（另有 5 份既有 Phase 1/2/3 自身迁移测试 `tests/test_phase1_budget.py`、`tests/test_phase1_migration_017.py`、`tests/test_phase1_migration_recovery.py`、`tests/test_phase2_migration_018.py`、`tests/test_phase3_migration_019.py` 随切片按既有形态同步，不属旧 Stage 例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 19` 类计数断言推进到 `20`；`schema_version == "019_phase3_event_communication"` 类最新版本断言替换为 `"020_phase4_memory_context"`；迁移清单枚举与反向源码扫描断言追加 `"020_phase4_memory_context"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`019` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；五份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`journal_mode=wal`、`integrity_check` 与 `foreign_key_check`；除 `P4-S1` 自身新增/改动文件与 5 份 Phase 1/2/3 迁移字面量同步外，白名单外旧 Stage 测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `020_phase4_memory_context.sql` 单一切片有效，P4-S1 验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。

## 正式技术任务修订 TR-P5-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-10 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 5 最小契约](../contracts/phase5-autonomy-selfhealing-contracts.md) §0.3/§1.2/§1.3/§1.4/§6.1/§7 签发，纯追加登记于本既有准备计划（不改原第 1–203 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `021`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）、`TR-P1-MIGRATION-ASSERTIONS-002`（`017`）、`TR-P2-MIGRATION-ASSERTIONS-001`（`018`）、`TR-P3-MIGRATION-ASSERTIONS-001`（`019`）与 `TR-P4-MIGRATION-ASSERTIONS-001`（`020`）均已随对应切片验收自动失效，本修订为 Phase 5 单份纯追加迁移 `021` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 5 单份纯追加迁移 `migrations/021_phase5_autonomy_selfhealing.sql`（承载 `node_lifecycle_states`、`delegation_records`、`watchdog_findings`、`side_effect_checks` 4 张纯追加旁表、16 个具名唯一/部分唯一/查询索引与不可变/单向/append-only 触发器，复用 `001`/`003` `workers`、`007` `lease_handoffs`、`014` `agent_instances`/`agent_sessions`/`task_mandates`、`016` 预算、`017` 无主策略、`018` `router_inbox`、`019` `async_tool_calls`、`020` 检查点/交接包且零 `ALTER`/`DROP` 既有对象，一次性满足 Phase 5 全部 schema 增量，此后 `P5-S2..S4` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`20` → `21`、`"020_phase4_memory_context"` → `"021_phase5_autonomy_selfhealing"`。
- **迁移断言规格（`021` 必测验收）**：
  1. 迁移文件总数 `20` → `21`，`migrations/001`–`020` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；`021` 为纯追加且零 `ALTER`/`DROP` 既有表、列、索引或触发器；
  2. 4 张纯追加新表全部列、外键（全部 `ON DELETE RESTRICT`）与 CHECK 约束存在：
     - `node_lifecycle_states`（`node_id` 主键引用 `workers(id)`、不复制 `project_id`/`owner_actor_id`、`lifecycle_state` 3 枚举 `'online','draining','offline'`、`share_paused` 0/1、`share_paused_by` 引用 `agent_identities(id)`、`share_paused_at`、`share_pause_reason`、`max_concurrent_slots_override` 可空 `>= 1`、`hard_slot_limit` 可空 `>= 1`、表级 `CHECK(max_concurrent_slots_override IS NULL OR hard_slot_limit IS NULL OR max_concurrent_slots_override <= hard_slot_limit)`、`last_state_reason`、`updated_at`、`version >= 1`）；
     - `delegation_records`（`delegation_id` 主键、`project_id`、`task_id`、`revision_id`、`parent_instance_id`、`child_instance_id NOT NULL UNIQUE`、`parent_mandate_id`、`child_mandate_id NOT NULL UNIQUE`、`depth BETWEEN 1 AND 8`、`status` 2 枚举 `'granted','closed'`（无 `'rejected'`）、`decision_code`、`decision_sha256` 64 位小写 hex CHECK、`requested_budget_json`、`granted_budget_json`、`idempotency_key`、`created_by`、`created_at`、`closed_at`、`version >= 1`）；
     - `watchdog_findings`（`finding_id` 主键、`project_id`、`task_id`/`agent_instance_id`/`session_id`/`async_tool_call_id` 可空外键且表级 `CHECK` 至少一个非空、`target_key NOT NULL` 且 `length(trim(target_key)) >= 1`、`finding_kind` 7 枚举、`status` 4 枚举 `'open','recovering','recovered','blocked'`、`attempt_count >= 0`、`max_retries BETWEEN 1 AND 10`、`last_error_code`、`blocked_reason`、`evidence_ref`、`evidence_sha256` 可空 64 位小写 hex CHECK、`semantic_diagnosis_ref`、`idempotency_key`、`detected_at`、`updated_at`、`version >= 1`）；
     - `side_effect_checks`（`check_id` 主键、`project_id`、`task_id`、`async_tool_call_id`/`agent_instance_id` 可空外键、`check_kind` 3 枚举 `'process_terminated','remote_state','ledger_consistency'`、`expected_state`、`observed_state`、`verdict` 4 枚举 `'safe_to_retry','already_applied','unsafe','unknown'`、`evidence_ref`、`evidence_sha256` 64 位小写 hex CHECK、`idempotency_key`、`checked_by`、`checked_at`）；
  3. 全部 16 个具名唯一、部分唯一与查询索引均存在：`idx_node_lifecycle_state`、`uq_delegation_project_idem`、`uq_delegation_child_instance`、`uq_delegation_child_mandate`、`idx_delegation_parent`、`idx_delegation_task`、`idx_delegation_status`、`uq_watchdog_project_idem`、`uq_active_watchdog_finding`（`(project_id, target_key, finding_kind) WHERE status IN ('open','recovering')`）、`idx_watchdog_findings_status`、`idx_watchdog_findings_task`、`idx_watchdog_findings_async`、`uq_side_effect_project_idem`、`idx_side_effect_call`、`idx_side_effect_task`、`idx_side_effect_verdict`；
  4. 不可变、单向迁移与 append-only 触发器生效：`node_lifecycle_states`（`node_id` 不可变、`lifecycle_state` 仅 `online→draining|offline` / `draining→online|offline` / `offline→online` 且 `offline→online` 须 `NEW.last_state_reason='new_boot'`、`share_paused=1` 时 `share_paused_by` 与 `share_paused_at` 非空）、`delegation_records`（核心身份/预算/哈希/创建时间列不可变、`status` 仅 `granted→closed` 单向且 `closed` 时 `decision_code` 与 `closed_at` 非空、`BEFORE DELETE` `ABORT`）、`watchdog_findings`（核心身份/`target_key`/`finding_kind`/`detected_at`/`idempotency_key` 不可变、`status` 仅 `open→recovering|blocked` / `recovering→recovered|blocked` 单向终态不可回退、`BEFORE DELETE` `ABORT`）、`side_effect_checks`（全列 `BEFORE UPDATE` 与 `BEFORE DELETE` 一律 `ABORT`）；
  5. 临时隔离库升级（全量全新迁移及从 `020` 既有数据升级至 `021`）及幂等重跑后，`PRAGMA foreign_keys = 1`、`PRAGMA journal_mode` 为 `wal`、`PRAGMA integrity_check` 返回 `ok`、`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 路径，相对仓库根）**：2026-12-10 只读扫描实测 `020_phase4_memory_context` / 硬编码 `== 20` 迁移计数断言精确落在下列 11 份 Stage 2–7 文件（另有 6 份既有 Phase 1/2/3/4 自身迁移测试 `tests/test_phase1_budget.py`、`tests/test_phase1_migration_017.py`、`tests/test_phase1_migration_recovery.py`、`tests/test_phase2_migration_018.py`、`tests/test_phase3_migration_019.py`、`tests/test_phase4_migration_020.py` 随切片按既有形态同步，不属旧 Stage 例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 20` 类计数断言推进到 `21`；`schema_version == "020_phase4_memory_context"` 类最新版本断言替换为 `"021_phase5_autonomy_selfhealing"`；迁移清单枚举与反向源码扫描断言在保留 `"020_phase4_memory_context"` 行基础上追加 `"021_phase5_autonomy_selfhealing"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`020` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；六份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`journal_mode=wal`、`integrity_check` 与 `foreign_key_check`；除 `P5-S1` 自身新增/改动文件与 6 份 Phase 1/2/3/4 迁移字面量同步外，白名单外旧 Stage 测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `021_phase5_autonomy_selfhealing.sql` 单一切片有效，P5-S1 验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。

## 正式技术任务修订 TR-P6-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-11 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 6 最小契约](../contracts/phase6-governance-delivery-contracts.md) §0.3/§3.1–§3.4/§6.1/§7 签发，纯追加登记于本既有准备计划（不改原第 1–237 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `022`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）、`TR-P1-MIGRATION-ASSERTIONS-002`（`017`）、`TR-P2-MIGRATION-ASSERTIONS-001`（`018`）、`TR-P3-MIGRATION-ASSERTIONS-001`（`019`）、`TR-P4-MIGRATION-ASSERTIONS-001`（`020`）与 `TR-P5-MIGRATION-ASSERTIONS-001`（`021`）均已随对应切片验收自动失效，本修订为 Phase 6 单份纯追加迁移 `022` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 6 单份纯追加迁移 `migrations/022_phase6_governance_delivery.sql`（承载 `remote_ci_evidence`、`branch_protection_evidence`、`skill_security_reviews`、`tool_registry_entries`、`tool_authorization_grants`、`bug_target_releases` 6 张纯追加旁表、10 个具名索引与 12 个 append-only/不可变状态机触发器，复用 `004`/`006`/`009`/`010`/`011`/`012`/`013`/`014`/`016` 既有主表与主键且零 `ALTER`/`DROP` 既有对象，一次性满足 Phase 6 全部 schema 增量，此后 `P6-S2..S5` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件的迁移计数与最新版本字面量：`21` → `22`、`"021_phase5_autonomy_selfhealing"` → `"022_phase6_governance_delivery"`。
- **迁移断言规格（`022` 必测验收）**：
  1. 迁移文件总数 `21` → `22`，`migrations/001`–`021` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；`022` 为纯追加且零 `ALTER`/`DROP` 既有表、列、索引或触发器；
  2. 6 张纯追加新表全部列、外键（全部 `ON DELETE RESTRICT`，含 `skill_security_reviews(skill_id, skill_version_no)` 组合外键引用 `skill_versions(skill_id, version_no)`）与 CHECK 约束存在且闭合：
     - `remote_ci_evidence`（`head_sha` 40 位小写 hex `NOT GLOB '*[^0-9a-f]*'`、`provider` 4 枚举、`conclusion` 5 枚举、`evidence_sha256` 64 位小写 hex `NOT GLOB '*[^0-9a-f]*'`、`conclusion != 'success' OR (exit_code IS NOT NULL AND exit_code = 0)`、`conclusion NOT IN ('failure','cancelled') OR (exit_code IS NOT NULL AND exit_code != 0)`、`UNIQUE (project_id, delivery_id, check_name, head_sha, run_id)`）；
     - `branch_protection_evidence`（`provider` 3 枚举、`protected` 0/1、`http_status` 可空 `100..599`、`verdict` 4 枚举、`protected=1` 仅限 `verdict='protected' AND http_status IS NOT NULL AND http_status = 200`、`unprotected` 要求 `protected=0 AND http_status = 200`、`unverifiable` 要求 `protected=0 AND http_status IN (401,403,404)`、`blocked` 要求 `protected=0 AND (http_status IS NULL OR http_status=429 OR http_status BETWEEN 500 AND 599)`、`evidence_sha256` 64 位小写 hex）；
     - `skill_security_reviews`（`skill_version_no >= 1`、`review_level` 3 枚举 `'S1','S2','S3'`、`verdict` 2 枚举 `'passed','failed'`、`failed` 时 `length(trim(findings_json)) > 2`、`evidence_sha256` 64 位小写 hex、组合外键 `(skill_id, skill_version_no) REFERENCES skill_versions(skill_id, version_no) ON DELETE RESTRICT`、`UNIQUE (project_id, skill_id, skill_version_no, review_level)`）；
     - `tool_registry_entries`（`tool_kind` `'tool','mcp'`、`risk_level` `'low','medium','high'`、`status` `'pending','approved','disabled','revoked'`、`status_reason TEXT` 且 `revoked` 必填去空白 `>= 8` 字符、`pending` 时 `decided_by`/`decided_at` 为 NULL、`approved` 时 `decided_by`/`decided_at` 非空、`version >= 1`、`UNIQUE (project_id, tool_key)`）；
     - `tool_authorization_grants`（`status` `'active','revoked','expired'`、`revoked` 时 `revoked_by`/`revoked_at` 非空且 `length(trim(revoke_reason)) >= 8`、非 `revoked` 时三列全 NULL、`version >= 1`）；
     - `bug_target_releases`（`fix_round >= 1`、`release_build_id` 可空外键引用 `release_builds(id)`、`verified_head_sha` 40 位小写 hex `NOT GLOB '*[^0-9a-f]*'`、`UNIQUE (project_id, bug_case_id, fix_round, target_env)`）；
  3. 全部 10 个具名索引均存在：`idx_remote_ci_evidence_delivery`、`idx_remote_ci_evidence_task`、`idx_branch_protection_evidence_project`、`idx_skill_security_reviews_skill`、`idx_tool_registry_entries_project`、`uq_active_tool_grant`（部分唯一 `WHERE status = 'active'`）、`idx_tool_authorization_grants_task`、`idx_tool_authorization_grants_mandate`、`idx_bug_target_releases_case`、`idx_bug_target_releases_delivery`；
  4. 全部 12 个不可变/append-only/状态转移触发器生效：`remote_ci_evidence`、`branch_protection_evidence`、`skill_security_reviews`、`bug_target_releases` 四表各具 `BEFORE UPDATE` 与 `BEFORE DELETE` `RAISE(ABORT)`（8 个）；`tool_registry_entries` 具备 `trg_tool_registry_entries_immutable`（锁定 `id`/`project_id`/`tool_key`/`tool_kind`/`provider`/`risk_level`/`credential_ref`/`scopes_json`/`created_by`/`created_at` 不可变、状态转移白名单及已有 `decided_by` 不得清空 `decided_by`/`decided_at`）与 `trg_tool_registry_entries_no_delete`；`tool_authorization_grants` 具备 `trg_tool_authorization_grants_immutable`（锁定核心列不可变与单向 `active→revoked|expired`）与 `trg_tool_authorization_grants_no_delete`；
  5. 临时隔离库升级（全量全新迁移及从 `021` 既有数据升级至 `022`）及幂等重跑后，`PRAGMA foreign_keys = 1`、`PRAGMA journal_mode` 为 `wal`、`PRAGMA integrity_check` 返回 `ok`、`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 路径，相对仓库根）**：2026-12-11 只读扫描实测 `021_phase5_autonomy_selfhealing` / 硬编码 `== 21` 迁移计数断言精确落在下列 11 份 Stage 2–7 文件（另有 7 份既有 Phase 1/2/3/4/5 自身迁移与预算测试 `tests/test_phase1_budget.py`、`tests/test_phase1_migration_017.py`、`tests/test_phase1_migration_recovery.py`、`tests/test_phase2_migration_018.py`、`tests/test_phase3_migration_019.py`、`tests/test_phase4_migration_020.py`、`tests/test_phase5_migration_021.py` 随切片按既有形态同步，不属旧 Stage 例外白名单）：

  1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
  2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
  3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
  4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
  5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
  6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
  7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
  8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
  9. `tests/stage5_release_rollback/test_migrations.py`
  10. `tests/stage6_org_governance/test_migrations.py`
  11. `tests/stage7_knowledge_skill/test_migrations.py`

- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 21` 类计数断言推进到 `22`；`schema_version == "021_phase5_autonomy_selfhealing"` 类最新版本断言替换为 `"022_phase6_governance_delivery"`；迁移清单枚举与反向源码扫描断言在保留 `"021_phase5_autonomy_selfhealing"` 行基础上追加 `"022_phase6_governance_delivery"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`021` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；七份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`journal_mode=wal`、`integrity_check` 与 `foreign_key_check`；除 `P6-S1` 自身新增/改动文件与 7 份 Phase 1/2/3/4/5 迁移字面量同步外，白名单外旧 Stage 测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `022_phase6_governance_delivery.sql` 单一切片有效，P6-S1 验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。

## 正式技术任务修订 TR-P7-MIGRATION-ASSERTIONS-001（待 Grok 核证后生效）

2026-12-13 由总管依 [V3.1](../governance/V3.1_AUTONOMY_MANDATE.md) §1.2（内部技术决策权）与已冻结 [Phase 7 最小契约](../contracts/phase7-gui-system-acceptance-contracts.md) §0.3/§2.1–§2.6/§5.1/§5.2 签发，纯追加登记于本既有准备计划（不改原第 1–273 行、不新增治理文件）；本修订在 Grok 核证通过前不生效，不得据此修改任何测试文件或落盘 `023`。前任 `TR-P1-MIGRATION-ASSERTIONS-001`（`016`）、`TR-P1-MIGRATION-ASSERTIONS-002`（`017`）、`TR-P2-MIGRATION-ASSERTIONS-001`（`018`）、`TR-P3-MIGRATION-ASSERTIONS-001`（`019`）、`TR-P4-MIGRATION-ASSERTIONS-001`（`020`）、`TR-P5-MIGRATION-ASSERTIONS-001`（`021`）与 `TR-P6-MIGRATION-ASSERTIONS-001`（`022`）均已随对应切片验收自动失效，本修订为 Phase 7 单份纯追加迁移 `023` 的唯一有效授权。

- **目标**：对 [phase1-core-d3d4-contracts](../contracts/phase1-core-d3d4-contracts.md) §5.1(5)（"旧回归零修改"）给予唯一有界例外——为 Phase 7 单份纯追加迁移 `migrations/023_phase7_gui_observability.sql`（承载 `workbench_conversations`、`team_channels`、`team_notifications`、`notification_read_cursors`、`task_links` 5 张纯追加旁表、7 个具名索引与 22 个完整性/单调性/不可变/禁删触发器，复用 `001`–`022` 既有主表与主键且零 `ALTER`/`DROP` 既有对象，一次性满足 Phase 7 全部 schema 增量，此后 `P7-S2..S8` 不再新增 `.sql` 迁移）同步更新精确白名单 11 份 Stage 2–7 测试文件（及 8 份既有 Phase 1–6 自身迁移与预算测试，合计精确 19 份）的迁移计数与最新版本字面量：`22` → `23`、`"022_phase6_governance_delivery"` → `"023_phase7_gui_observability"`。
- **迁移断言规格（`023` 必测验收）**：
  1. 迁移文件总数 `22` → `23`，`migrations/001`–`022` 原始字节 SHA-256 零变化，`db.py` 已登记校验和验证通过；`023` 为纯追加且零 `ALTER`/`DROP` 既有表、列、索引或触发器；三套表计数口径精确吻合（纯业务表 `89→94`、纯 SQL `sqlite_master` 含 `sqlite_sequence` 不含 `schema_migrations` `90→95`、正式迁移器 `db.py` 全量未过滤 `91→96`）；全库触发器 `96→118`（+22）、具名索引 `151→158`（+7）；
  2. 5 张纯追加新表全部列、外键（全部 `ON DELETE RESTRICT`，含 `team_notifications` 与 `notification_read_cursors` 对 `team_channels(project_id, channel_id)` 的复合外键）与 CHECK 约束存在且闭合：
     - `workbench_conversations`（`visibility_scope IN ('project_internal','personal_private')`、`pinned`/`archived` 0/1、`last_message_seq >= 0`、`version >= 1`、`length(trim(title)) BETWEEN 1 AND 200`、`(last_message_seq = 0 AND last_message_at IS NULL) OR (last_message_seq > 0 AND last_message_at IS NOT NULL)`、`thread_id UNIQUE`）；
     - `team_channels`（`visibility_scope = 'channel_public'`、`status IN ('active','archived')`、`version >= 1`、`length(channel_key) BETWEEN 2 AND 64`、`channel_key = lower(channel_key)`、`channel_key GLOB '[a-z0-9]*'`、`channel_key NOT GLOB '*[^a-z0-9._-]*'`、`length(trim(display_name)) BETWEEN 1 AND 100`、`UNIQUE (project_id, channel_key)`、`UNIQUE (project_id, channel_id)`、`thread_id UNIQUE`）；
     - `team_notifications`（`notification_kind` 10 枚举、`seq_id >= 1`、`status IN ('pending','delivered','read','dismissed')`、`version >= 1`、`length(trim(dedupe_key)) BETWEEN 8 AND 200`、状态与 `delivered_at`/`read_at` 四态闭合 CHECK、`UNIQUE (project_id, recipient_actor_id, dedupe_key)`、`UNIQUE (project_id, recipient_actor_id, seq_id)`、`FOREIGN KEY (project_id, channel_id) REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT`）；
     - `notification_read_cursors`（`last_read_seq >= 0`、`version >= 1`、`PRIMARY KEY (project_id, recipient_actor_id, channel_id)`、`FOREIGN KEY (project_id, channel_id) REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT`）；
     - `task_links`（`link_kind IN ('subtask','dependency','follow_up','rework')`、`parent_task_id != child_task_id`、`UNIQUE (project_id, parent_task_id, child_task_id, link_kind)`）；
  3. 全部 7 个具名索引均存在：`idx_workbench_conversations_sidebar`、`idx_team_channels_project`、`idx_team_notifications_inbox`、`idx_team_notifications_event`、`idx_notification_read_cursors_channel`、`idx_task_links_parent`、`idx_task_links_child`；
  4. 全部 22 个触发器生效：`workbench_conversations` 5 个（`immutable`、`version_monotonic`、`last_msg_monotonic`、`no_delete`、`thread_integrity`）、`team_channels` 4 个（`immutable`、`version_monotonic`、`thread_integrity`、`no_delete`）、`team_notifications` 6 个（`immutable`、`insert_guard`、`status_forward`、`version_monotonic`、`no_delete`、`timestamps_immutable`）、`notification_read_cursors` 4 个（`immutable`、`monotonic`、`version_monotonic`、`no_delete`）、`task_links` 3 个（`no_update`、`no_delete`、`project_integrity`）；
  5. 临时隔离库升级（全量全新迁移及从 `022` 既有数据升级至 `023`）及幂等重跑后，`PRAGMA foreign_keys = 1`、`PRAGMA journal_mode` 为 `wal`、`PRAGMA integrity_check` 返回 `ok`、`PRAGMA foreign_key_check` 为空。
- **精确白名单（11 份 Stage 2–7 路径 + 8 份 Phase 1–6 自身迁移测试 = 精确 19 路径，相对仓库根）**：2026-12-13 只读扫描并经 `grok` 独立复审实测，全库硬编码 `022_phase6_governance_delivery` 或迁移计数 `== 22` 的测试文件精确命中以下 19 份（无第 20 份漏网）：
  - 11 份旧 Stage 2–7 例外白名单：
    1. `tests/stage2_cabinet/test_git_merge_cabinet.py`
    2. `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py`
    3. `tests/stage2_xingbu/test_xingbu_acceptance.py`
    4. `tests/stage3_worker_daemon/test_daemon_fencing.py`
    5. `tests/stage3_worker_fencing/test_fencing_concurrency.py`
    6. `tests/stage3_worker_pool_queue/test_worker_pool_queue.py`
    7. `tests/stage4_multimodule_ci/test_multimodule_ci.py`
    8. `tests/stage5_bug_lifecycle/test_bug_migrations.py`
    9. `tests/stage5_release_rollback/test_migrations.py`
    10. `tests/stage6_org_governance/test_migrations.py`
    11. `tests/stage7_knowledge_skill/test_migrations.py`
  - 8 份既有 Phase 1–6 自身迁移与预算测试（随切片按既有形态同步，合计精确 19 份）：
    12. `tests/test_phase1_budget.py`
    13. `tests/test_phase1_migration_017.py`
    14. `tests/test_phase1_migration_recovery.py`
    15. `tests/test_phase2_migration_018.py`
    16. `tests/test_phase3_migration_019.py`
    17. `tests/test_phase4_migration_020.py`
    18. `tests/test_phase5_migration_021.py`
    19. `tests/test_phase6_migration_022.py`
- **允许的改动形态（仅限下列三种字面量推进）**：`health["migrations"] == 22` 类计数断言推进到 `23`；`schema_version == "022_phase6_governance_delivery"` 类最新版本断言替换为 `"023_phase7_gui_observability"`；迁移清单枚举与反向源码扫描断言在保留 `"022_phase6_governance_delivery"` 行基础上追加 `"023_phase7_gui_observability"` 行（含 `stems[-1]` 最新文件期望更新）。禁止任何超出此形态的 diff。
- **禁止改动**：白名单文件中的全部旧业务断言；历史 `migrations/001`–`022` 的原字节及 `db.py` checksum 校验值；旧 ID、外键与既有触发器；全部 8 份冻结契约原字节（SHA-256 已登记 [BASELINE_MANIFEST](../governance/BASELINE_MANIFEST.json) `frozen_phase_contracts`）；不得援引本修订批量修改白名单之外的任何文件。
- **验证方式**：同树实际执行 `python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B scripts/verify_baseline_manifest.py`、`python -B -m unittest discover -s tests -v`、CI 完整 Ruff 与 `git diff --check`；临时隔离库核对迁移版本集合、SHA-256、`PRAGMA foreign_keys=1`、`journal_mode=wal`、`integrity_check` 与 `foreign_key_check`；除 `P7-S1` 自身新增/改动文件与上述精确 19 份白名单文件的字面量推进外，其余既有测试 `git diff` 必须为空。
- **回滚边界**：本修订仅对 `023_phase7_gui_observability.sql` 单一切片有效，P7-S1 验收通过后自动失效，不得用于任何其他迁移；验收发现白名单外漂移时整笔回滚测试改动，不提供追溯豁免。
