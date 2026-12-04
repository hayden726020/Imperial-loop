# Phase 1 增量契约冻结规范（ADR-08 七项架构收敛与协作补丁切片）

## 0. 文档控制、权威依据与冻结总表

| 属性 | 内容 |
| --- | --- |
| 文档路径 | `docs/contracts/phase1-adr08-increments-contracts.md` |
| 所属阶段与切片 | Phase 1 第二批契约冻结（ADR-08 七项增量核心切片，D3/D4 核心研发） |
| 编制负责人 | 大白龙不是大肥龙（疑难工程师，D3/D4 核心研发） |
| 独立复核角色 | Grok（独立工程与安全审查） |
| 适用基线与迁移锚点 | 分支 `v2.2-migration`，基线 Commit `c121297d654e46410a8cf1edc229e01101989414` |
| 前置首批契约依赖 | [Phase 1 首批 D3/D4 五项核心契约](phase1-core-d3d4-contracts.md)（对象身份、RBAC 与 `Task Mandate`、多维原子预算、任务与 Agent 生命周期、兼容迁移；保持字节级只读不改动） |
| 上位权威依据 | [BASELINE_MANIFEST.json](../governance/BASELINE_MANIFEST.json)、[ADR-08_FINAL](../adr/ADR-08_FINAL.md)（§0 / §1 / §3 / §5 / §6）、[ADR-09_FINAL](../adr/ADR-09_FINAL.md)、[V3.1 自主研发总授权](../governance/V3.1_AUTONOMY_MANDATE.md)（§2 / §6 / §8 / §9）、[Phase 1 契约冻结准备](../plans/phase0-phase1-contract-prep.md)（第 22–30 行）、[Phase 0 执行器能力矩阵](../../evidence/phase0/capability-matrix.md)、[V2.2 需求覆盖矩阵](../standards/v2.2-coverage-matrix.md)（§8） |
| 关联 CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-006、CORE-007、CORE-008、CORE-010、CORE-011、CORE-013、CORE-014、CORE-015、CORE-016、CORE-019、CORE-020 |
| 当前实现状态声明 | 本文档为 Phase 1 编码前第二批契约冻结交付物。凡标记 `[需开发]` 的对象、增量表/列、协议接口、服务层方法、状态机与确定性错误码均**尚未编码实现**，严禁表述为已实现；既有控制面源码、SQLite 迁移 `001`–`013` 与 Phase 0 探针按真实证据分别标记 `[实测]` 或 `[文档依据·未实测]` |

### 0.1 分项依赖顺序与首批契约衔接纪律

本批严格承接 [首批契约](phase1-core-d3d4-contracts.md) 第 0.2 节预留的「ADR-08 七项增量」槽位，在不改动首批契约任何字节、不修改 `migrations/001`–`013` 的前提下，由纯追加迁移 `migrations/015_phase1_adr08_increments.sql`（紧随首批 `014_phase1_d3d4_core_contracts.sql` 之后）落库 `[需开发]`。七项按数据与门禁依赖自底向上排列如下：

1. **第 1 节（① T 停止准入与能力证据契约，对应 ADR-08 §1.1 / §1.2 / §1.5）**：解除旧 `T1–T4` 综合能力等级对运行时准入与 GUI 标签的绑定，定义基于 `Agent Profile`、当前模型能力、可用工具、执行环境、已验证能力证据、当前 `Task Mandate` 六因子的确定性准入契约，为第 2 节调度选槽提供合规候选集判定基础。
2. **第 2 节（② P 三档与公平性契约，对应 ADR-08 §1.3 / §1.5）**：基于第 1 节合规准入与首批 RBAC/原子预算/物理槽边界，将 `P0–P3` 收敛为 `Urgent / Normal / Background` 三档，冻结加急选下一可用合规槽、非抢占不中断运行中任务、`Background` 防永久饥饿及禁止借提权突破权限/预算/资源上限规则。
3. **第 3 节（③ D/M/R 正交治理契约，对应 ADR-08 §1.4 / §1.5）**：与第 1、2 节共同收口 `ADR-08 §1` 分级体系收敛，冻结 `D1–D4`、`M1–M3`、`R0–R3` 三维独立存储与基于真实变更路径/部署环境的确定性门禁计算，防止低难度吞并高合并/高发布风险。
4. **第 4 节（④ 人类归属与授权分离契约，对应 ADR-08 §3.1–§3.5 / §3.7–§3.9）**：建立 `initiator_id`（永久不可变）与 `current_owner_id`（默认发起人）最小人类协作模型，冻结统一确定性接手/转接服务、乐观锁防覆盖、正式目标修订与主责归属解耦，以及任何归属变化绝不自动扩大 `Task Mandate` 与 `M3/R3` 权限的安全边界。
5. **第 5 节（⑤ 无主任务策略与资源结算契约，对应 ADR-08 §3.6 / §3.9）**：在第 4 节归属模型基础上，专门冻结 `current_owner_id IS NULL` 系统主动任务的 `ProjectAutonomousPolicy` 硬封顶、阻塞升级推送团队群聊/待认领队列、超时自动挂起安全停止，以及衔接首批 `Budget Engine` 的三分类资源结算（可回收释放 / 已消耗结算 / 未知保守占用）。
6. **第 6 节（⑥ 5 类外部边界可替换接口契约，对应 ADR-08 §5.1 / §5.2 / §5.4 / §5.5）**：收窄架构可扩展面，仅对 `Executor Adapters`、`Tools / MCP`、`Skills`、`Git / CI Adapter`、`LLM / Model Client` 五类外部边界定义静态可替换 `Protocol / ABC`，明确禁止动态插件微内核与内部模块冗余转发层。
7. **第 7 节（⑦ 核心共享事务与失效阻断契约，对应 ADR-08 §5.2 / §5.3 / §5.5）**：收口内部 9 大核心模块共享同一数据库事务上下文（`Session`）的原子协作规则、外部 I/O 两阶段围栏，以及核心强制服务缺失或初始化失败立即硬阻断运行（Fail-Closed）的全局防线。

### 0.2 本轮「冻结」与「非冻结（跨阶段后移 / 待验证 / 暂不可行）」边界总表

| 类别 | 具体事项 | 本轮处置状态 | 证据等级与边界说明 |
| --- | --- | --- | --- |
| 本批增量契约 ① | 取消固定 `T1–T4` 运行时准入与 GUI 强制标签；六因子确定性能力准入；能力证据校验；旧 `T` 字段兼容隔离 | **本轮冻结** | 既有 `org_agent_rosters.capability_tier` 与 `org_certification_events` 历史表结构为 `[实测]`；六因子准入引擎与 `capability_evidence_records` 为 `[需开发]` |
| 本批增量契约 ② | `P0–P3` 收敛为 `Urgent / Normal / Background`；加急获下一可用合规槽且不抢占运行中任务；`Background` 防永久饥饿；禁借提权突破边界 | **本轮冻结** | 既有 `tasks.priority` 与 `worker_pool_queue`（含 `008` `P0–P3` 约束）为 `[实测]`；`priority_band` 双轨兼容与防饥饿公平调度器为 `[需开发]` |
| 本批增量契约 ③ | `D1–D4`、`M1–M3`、`R0–R3` 三维独立保留不合并；基于真实 `git diff` 与目标环境的确定性风险门禁重算 | **本轮冻结** | 既有 `difficulty`、`min_merge_tier` / `merge_level`、`release_level` 表结构为 `[实测]`；正交重算服务与防混同校验为 `[需开发]` |
| 本批增量契约 ④ | `initiator_id / current_owner_id` 模型；统一原子接手/转接 + 乐观锁；目标修订与主责归属解耦；归属变化不扩大 Mandate/M3-R3 | **本轮冻结** | 既有 `tasks.created_by / owner_actor_id`、`TaskRevision` 与 `ProjectMembership` 为 `[实测]`；`initiator_id` 不可变触发器、归属服务与解耦门禁为 `[需开发]` |
| 本批增量契约 ⑤ | 无主任务 `current_owner_id IS NULL`；`ProjectAutonomousPolicy` 硬封顶；阻塞路由团队群聊/待认领队列；超时挂起与三分类资源结算 | **本轮冻结** | 既有 `cabinet_reports` 群聊通知账本为 `[实测]`；`project_autonomous_policies`、`unowned_claim_queue` 与超时挂起三分类结算编排为 `[需开发]` |
| 本批增量契约 ⑥ | 仅 `Executor Adapters`、`Tools/MCP`、`Skills`、`Git/CI Adapter`、`LLM/Model Client` 五类 `Protocol/ABC` 可替换；禁动态插件微内核与冗余抽象层 | **本轮冻结** | 既有 [adapters/base.py](../../control_plane/adapters/base.py)、[git_adapter.py](../../control_plane/git_adapter.py)、[knowledge.py](../../control_plane/knowledge.py) 为 `[实测]`；五类标准协议、静态 `AdapterRegistry` 与 AST 架构守护测试为 `[需开发]` |
| 本批增量契约 ⑦ | 9 大核心模块共享同一 DB 事务上下文；强制安全不变量不可绕过；核心强制服务缺失/初始化失败立即阻断运行 | **本轮冻结** | 既有 [db.py](../../control_plane/db.py) `Database.session()` 与 [api.py](../../control_plane/api.py) `create_app()` 为 `[实测]`；跨模块共享 `Session` 编排器与 `MandatoryKernelGuard` 失效硬阻断为 `[需开发]` |
| ADR-08 §2（Phase 2/3 入口） | Router 自适应批处理、`scope_key -> Router Session ID`、`router_inbox` 持久队列、控制快路径及订阅/背压演进 | **非冻结（留 Phase 2 / 3）** | 已由 [ADR-08_FINAL](../adr/ADR-08_FINAL.md) §2 批准 `[文档依据·未实测]`，按 [准备表](../plans/phase0-phase1-contract-prep.md) 第 38–39 行归属 Phase 2 / Phase 3 契约入口；本批仅确保控制面确定性接口可被快路径直调 |
| ADR-08 §4（Phase 2/7/8 入口） | 默认 5 入口主导航、渐进式 GUI、`DeliverySummary` 视图契约、GUI-001–018 真实 DOM 与五人集中试用 | **非冻结（留 Phase 2 / 7 / 8）** | 已由 [ADR-08_FINAL](../adr/ADR-08_FINAL.md) §4 批准 `[文档依据·未实测]`，按 [准备表](../plans/phase0-phase1-contract-prep.md) 第 38 / 43–51 行分阶段承接；本批仅冻结后端响应不强制返回 `T1–T4` 展示门禁及提供直白三档优先级字段 |
| Phase 3/4/5 模块内部细节 | `Event Engine`、`Memory Engine`（四层记忆/Inline & Spill/Reference Graph）、`Watchdog` 各自内部业务表与状态机细节 | **非冻结（留 Phase 3 / 4 / 5）** | 本批第 7 节仅冻结上述核心模块接入控制面时的共享事务上下文与失效阻断边界 `[需开发]`；其专项内部表结构与上下文水位参数留对应 Phase 实测收敛 `[待验证]` |
| 外部分支保护正式验收 | GitHub 远端分支保护正式配置及真实正负向验收 | **非冻结（后移 Phase 6）** | 按 [ADR-09_FINAL](../adr/ADR-09_FINAL.md) 登记为 `DEFERRED_TO_PHASE_6` `[文档依据·未实测]`；本批仅在 `GitCiAdapterProtocol` 预留分支保护状态核验方法契约 `[需开发]` |
| 执行器硬上界与真实计费金额 | Codex CLI 配置面输出 Token 硬上界、OpenCode / Claude Code 预算硬限制实测生效、全通道在线计费金额回传 | **非冻结（通道限制/待验证）** | 与 [首批契约](phase1-core-d3d4-contracts.md) 口径完全一致：Codex CLI 配置面硬上界 `[暂不可行]`，OpenCode / Claude Code 限制生效与真实金额回传 `[待验证]`（见 [capability-matrix.md](../../evidence/phase0/capability-matrix.md)） |

---

## 1. ① T 停止准入与能力证据契约（取消固定 `T1–T4`，六因子确定性匹配）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §1.1、§1.2、§1.5；[准备表](../plans/phase0-phase1-contract-prep.md) 第 24 行。
- **关联 CORE**：CORE-004、CORE-006、CORE-015、CORE-020。
- **核心目标**：取消固定 `T1–T4` 综合能力等级作为 Agent 运行时准入依据及 GUI 强制标签；保留能力认证、安全测试与能力证据机制，将新任务运行时准入收敛为六因子确定性匹配，并确保历史数据库 `T` 字段零迁移破坏且彻底退出新任务准入决策 `[需开发]`。

### 1.1 六因子准入公式、数据结构与历史兼容不变量

#### 1.1.1 六因子确定性能力准入公式（`[需开发]`）

对于目标任务修订 $(t, rev)$ 声明的必需能力键集合 $K_{\text{req}}$（如 `["code_edit", "unit_test_exec"]`），候选执行主体能否获准进入执行槽由 Harness 按以下六因子确定性布尔合取判定，**严禁读取任何 `T1–T4` 字段参与判定，亦严禁交由 LLM 自评放行**：

$$\text{AdmitCap} = F_{\text{profile}} \land F_{\text{model}} \land F_{\text{tools}} \land F_{\text{env}} \land F_{\text{evidence}} \land F_{\text{mandate}}$$

1. **`Agent Profile` 因子（$F_{\text{profile}}$）**：`agent_profiles.id == profile_id`、`project_id == t.project_id`、`status == 'active'`，且目标动作与执行器类型落在 `allowed_actions_json` 与 `allowed_executors_json` 内。
2. **当前模型能力因子（$F_{\text{model}}$）**：本次绑定调用的 `(executor_kind, model_id)` 当前声明并经配置注册的 `model_capabilities`（如结构化输出、代码补丁生成、工具调用支持及满足任务 `difficulty` `D1–D4` 所需的渠道等级 `model_tier`）完整覆盖任务要求。
3. **可用工具因子（$F_{\text{tools}}$）**：当前运行实例在受控宿主/MCP 下实际可调用且健康的工具集合 `available_tools` 覆盖任务必需工具集 $T_{\text{req}}$，且 $T_{\text{req}} \subseteq \text{profile.allowed\_tools}$。
4. **执行环境因子（$F_{\text{env}}$）**：目标 `(node_id, daemon_instance_id)` 在线未换代，其环境指纹与沙箱/隔离属性 `execution_env`（操作系统、隔离级别、工作树可写性、网络策略、资源余量）满足任务运行约束。
5. **已验证能力证据因子（$F_{\text{evidence}}$）**：对每一 $k \in K_{\text{req}}$，数据库 `capability_evidence_records` 中必须存在匹配 `(project_id, profile_id, capability_key=k, executor_kind, model_id, env_fingerprint)` 且满足 `status = 'verified'`、`safety_test_passed = 1`、未过期（`expires_at IS NULL OR now < expires_at`）的真实能力证据记录。**同一 `Agent Profile` 一旦切换 `model_id`、增删关键工具或更换执行环境 `env_fingerprint`，原组合的能力证据不自动跨组合冒充，准入结果随之确定性变化；无对应已验证证据时一律拒绝放行**。
6. **当前任务授权因子（$F_{\text{mandate}}$）**：关联 `Task Mandate` 处于 `active`、绑定当前 `(t.id, rev.id)`，且上述动作、工具、执行器与目标路径全部落在首批契约第 2 节定义的四层权限交集 `EffectivePerm` 内。

#### 1.1.2 新增表字段与外键不变量（`015` 纯追加迁移，`[需开发]`）

1. **`capability_evidence_records` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `CEV-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT`
   - `capability_key TEXT NOT NULL`（`CHECK (length(trim(capability_key)) BETWEEN 2 AND 64)`）
   - `executor_kind TEXT NOT NULL`
   - `model_id TEXT NOT NULL`（`CHECK (length(trim(model_id)) BETWEEN 1 AND 128)`）
   - `env_fingerprint TEXT NOT NULL`（`CHECK (length(trim(env_fingerprint)) BETWEEN 2 AND 128)`）
   - `verified_tools_json TEXT NOT NULL DEFAULT '[]'`
   - `safety_test_passed INTEGER NOT NULL CHECK (safety_test_passed IN (0, 1))`
   - `certification_event_id TEXT REFERENCES org_certification_events(id) ON DELETE RESTRICT`（可选桥接既有组织能力认证台账）
   - `evidence_ref TEXT NOT NULL`（`CHECK (length(trim(evidence_ref)) > 0)`）
   - `evidence_sha256 TEXT NOT NULL`（`CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256))`）
   - `status TEXT NOT NULL DEFAULT 'verified' CHECK (status IN ('verified', 'expired', 'revoked'))`
   - `verified_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `verified_at TEXT NOT NULL`、`expires_at TEXT`、`revoked_at TEXT`、`revoke_reason TEXT`
   - `version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`
   - 索引：`idx_cap_evidence_match(project_id, profile_id, capability_key, executor_kind, model_id, env_fingerprint, status)`。

2. **`runtime_capability_admissions` 表（追加只读准入审计表）`[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `RCA-<hex>`）、`project_id`、`task_id`、`revision_id`、`profile_id`、`agent_instance_id`、`mandate_id`、`executor_kind`、`model_id`、`env_fingerprint`、`required_capabilities_json`、`matched_evidence_ids_json`、`verdict TEXT NOT NULL CHECK (verdict IN ('admitted', 'denied'))`、`denial_code TEXT`、`decision_sha256 TEXT NOT NULL`、`created_by`、`created_at`；
   - 配套 `BEFORE UPDATE` 与 `BEFORE DELETE` 触发器 `RAISE(ABORT, 'runtime_capability_admissions is append-only')`。

#### 1.1.3 历史 `T` 字段隔离与 GUI 去标签不变量

- **历史迁移零改动 `[实测]` 基线保护**：[012_org_governance_ledger.sql](../../migrations/012_org_governance_ledger.sql) 第 34 / 43 行 `org_agent_rosters.capability_tier TEXT NOT NULL DEFAULT 'T1' CHECK (capability_tier IN ('T1', 'T2', 'T3', 'T4'))` 保留在库内不动，确保历史花名册数据、校验和与 Stage 6 旧测试 100% 兼容。
- **新链路硬隔离 `[需开发]`**：`agent_profiles`、`agent_instances`、`tasks`、`task_mandates` 及 V2.2 运行时准入/GUI 投影响应**均不设 `capability_tier`（`T1–T4`）必填字段或强制徽标**；即使某 `AgentProfile` 经 `roster_id` 关联了历史 `org_agent_rosters` 行，新准入引擎亦完全忽略 `roster.capability_tier`，仅采信六因子真实证据。

### 1.2 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def record_capability_evidence(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    profile_id: str,
    capability_key: str,
    executor_kind: str,
    model_id: str,
    env_fingerprint: str,
    verified_tools: list[str],
    safety_test_passed: bool,
    evidence_ref: str,
    evidence_sha256: str,
    certification_event_id: str | None = None,
    expires_at: str | None = None,
    idempotency_key: str | None,
) -> dict: ...

def revoke_capability_evidence(
    self,
    actor: ActorContext,
    evidence_id: str,
    *,
    expected_version: int,
    reason: str,
    idempotency_key: str | None,
) -> dict: ...

def evaluate_capability_admission(
    self,
    actor: ActorContext,
    *,
    task_id: str,
    revision_id: str,
    profile_id: str,
    mandate_id: str,
    node_id: str,
    daemon_instance_id: str,
    executor_kind: str,
    model_id: str,
    model_capabilities: list[str],
    available_tools: list[str],
    env_fingerprint: str,
    required_capabilities: list[str],
    required_tools: list[str] | None = None,
    agent_instance_id: str | None = None,
    legacy_tier_override: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """执行六因子确定性能力准入判定并持久化追加只读记录；传入非空 legacy_tier_override 立即拒绝；不满足任一因子写 denied 审计并抛 DomainError。"""
```

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `capability_evidence_missing` | 409 | `[需开发]` | 任一必需 `capability_key` 在当前 `(profile_id, executor_kind, model_id, env_fingerprint)` 下无已验证且 `safety_test_passed == 1` 的能力证据 |
| `capability_evidence_revoked_or_expired` | 409 | `[需开发]` | 对应能力证据已处于 `revoked`、`expired` 或 `now >= expires_at` |
| `capability_factor_mismatch` | 409 | `[需开发]` | 模型能力不满足任务要求、`available_tools` 缺失必需工具、执行环境指纹不匹配或节点不健康 |
| `legacy_t_tier_admission_forbidden` | 422 | `[需开发]` | 调用方在新任务准入或派单接口传入 `T1–T4` 企图作为准入条件或覆盖能力证据校验 |

### 1.3 既有资产复用与不触碰边界

- **直接复用**：[org_governance.py](../../control_plane/org_governance.py) 中 `org_certification_events` 追加只读认证事件表、[admission.py](../../control_plane/admission.py) 中 `execution_channels` 模型层级配置与 SHA-256 证据校验规则 `[实测]`。
- **严禁触碰**：不修改 [012_org_governance_ledger.sql](../../migrations/012_org_governance_ledger.sql)；不删除或破坏既有 `register_org_roster` / `certify_org_roster` 端点，保证历史组织治理单测原样全绿。

### 1.4 正负向验收矩阵（第 ① 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-T-POS-01 | 正向 | 为 `PRF-coder`（可选关联旧花名册 `capability_tier='T1'`）登记 `(codex_cli, model-A, env-win-sbx, safety_test_passed=True)` 的 `"code_edit"` 有效证据，配合有效 `MND-1` 调用 `evaluate_capability_admission`；随后补充 `(codex_cli, model-B, env-win-sbx)` 证据并切换 `model-B` 重新评估 | 两次评估均返回 `verdict == 'admitted'`，旧 `T1` 标签未阻断高复杂度能力准入；切换至 `model-B` 时匹配的 `matched_evidence_ids` 精确切换为 `model-B` 证据 ID，`runtime_capability_admissions` 落盘 2 条只读审计记录 | `[需开发]` |
| P1-ADR08-T-POS-02 | 正向 | 在应用 `014` + `015` 迁移后的数据库上重跑既有 `org_agent_rosters`（含 `capability_tier='T1'..'T4'`）创建、认证流转与查询回归 | 既有历史接口与回归断言 100% 通过，`012` 迁移校验和零变化，历史工程数据完好可读 | `[需开发]` |
| P1-ADR08-T-NEG-01 | 负向 | **切换模型/工具/环境后缺已验证证据拒绝放行**：在仅登记 `(codex_cli, model-A, env-win-sbx)` 证据的前提下，同一 `PRF-coder` ① 切换为未验证的 `model-unverified`、② 或 `available_tools` 缺失任务必需工具、③ 或切换为 `env-other` 调用 `evaluate_capability_admission` | ① 与 ③ 确定性抛 `DomainError(code="capability_evidence_missing", status_code=409)`；② 确定性抛 `DomainError(code="capability_factor_mismatch", status_code=409)`；`runtime_capability_admissions` 记录 `verdict == 'denied'`，禁止获租执行 | `[需开发]` |
| P1-ADR08-T-NEG-02 | 负向 | **旧 `T` 等级冒充准入与失效证据拒绝**：① 关联旧花名册 `capability_tier='T4'` 且 `certified`，但无对应 `capability_evidence_records`（或 `safety_test_passed=False` / 已 `revoked`）时请求准入；② 请求显式传入 `legacy_tier_override="T3"` | ① 确定性抛 `capability_evidence_missing` 或 `capability_evidence_revoked_or_expired`（409），证明 `T4` 无法绕过真实能力证据；② 确定性抛 `DomainError(code="legacy_t_tier_admission_forbidden", status_code=422)` | `[需开发]` |

---

## 2. ② P 三档与公平性契约（`Urgent / Normal / Background`、非抢占与防永久饥饿）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §1.3、§1.5；[准备表](../plans/phase0-phase1-contract-prep.md) 第 25 行。
- **关联 CORE**：CORE-001、CORE-005、CORE-006、CORE-014、CORE-020。
- **核心目标**：将原 `P0–P3` 优先级收敛为 `urgent / normal / background` 三档；冻结 `Urgent` 优先获取**下一可用且符合全部准入要求的执行槽**、普通优先级调整不中断运行中任务、`Background` 持续负载下防永久饥饿，以及严禁借优先级提升突破权限、预算与资源硬上限 `[需开发]`。

### 2.1 双轨兼容模型、调度选槽算法与非抢占不变量

#### 2.1.1 针对 `008` 历史 `CHECK` 约束的无损双轨存储（`[需开发]`）

- **既有约束事实 `[实测]`**：[001_initial.sql](../../migrations/001_initial.sql) 中 `tasks.priority` 无枚举 `CHECK`，但 [008_worker_pool_queue.sql](../../migrations/008_worker_pool_queue.sql) 第 21 行 `worker_pool_queue` 含有不可改历史约束 `CHECK (priority IN ('P0', 'P1', 'P2', 'P3'))`，且 [service.py](../../control_plane/service.py) 第 371 行定义了 `QUEUE_PRIORITIES = frozenset({"P0", "P1", "P2", "P3"})`。
- **`015` 纯追加兼容方案 `[需开发]`**：
  1. 为 `tasks` 新增列：`priority_band TEXT NOT NULL DEFAULT 'normal' CHECK (priority_band IN ('urgent', 'normal', 'background'))`；迁移脚本对存量行按确定性映射回填：`P0 -> 'urgent'`，`P1 / P2 -> 'normal'`，`P3 -> 'background'`（其余非常规历史文本回填 `'normal'`）。
  2. 为 `worker_pool_queue` 新增列：`priority_band TEXT NOT NULL DEFAULT 'normal' CHECK (priority_band IN ('urgent', 'normal', 'background'))`、`starvation_promoted INTEGER NOT NULL DEFAULT 0 CHECK (starvation_promoted IN (0, 1))`；新建索引 `idx_pool_queue_v2_band(project_id, status, priority_band, enqueued_at, id)`。写入队列时自动同步兼容列 `priority`（`urgent -> 'P0'`、`normal -> 'P2'`、`background -> 'P3'`）以 100% 满足 `008` 表级 `CHECK`，而 V2.2 调度器唯一以 `priority_band` 作为优先级事实源。
  3. 新增项目级公平调度状态表 `scheduler_fairness_states`（主键 `project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE RESTRICT`）：
     - `consecutive_non_background_dispatches INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_non_background_dispatches >= 0)`
     - `max_non_background_streak INTEGER NOT NULL DEFAULT 4 CHECK (max_non_background_streak >= 1)`
     - `background_max_wait_seconds INTEGER NOT NULL DEFAULT 300 CHECK (background_max_wait_seconds >= 1)`
     - `last_background_dispatched_at TEXT`、`updated_at TEXT NOT NULL`、`version INTEGER NOT NULL DEFAULT 1`。

#### 2.1.2 调度顺序、防永久饥饿与非抢占铁律（`[需开发]`）

1. **三档默认语义与确定性防饥饿选槽规则**：
   - 当节点出现可用执行槽并调用 `claim_next_v2` 时，调度器在同一写事务内锁定项目 `scheduler_fairness_states` 行并筛选当前 `status = 'queued'` 且**完全满足四项合规前置条件**（有效 Mandate + 六因子能力证据通过 + 预算池/任务信封余量足够 + 节点资源匹配）的候选队列项集合 $Q_{\text{eligible}}$：
     - **防饥饿保底分支**：若 $Q_{\text{eligible}}$ 中存在 `priority_band == 'background'` 的候选任务，且满足 `consecutive_non_background_dispatches >= max_non_background_streak` **或** 最老合规 `background` 任务已等待 `now - enqueued_at >= background_max_wait_seconds`，则本槽位**确定性优先分配给最早入队的合规 `background` 任务**，置 `starvation_promoted = 1` 并将 `consecutive_non_background_dispatches` 归零；
     - **常规优先分支**：否则按 `urgent` → `normal` → `background` 档位顺序，同档内按 `(enqueued_at ASC, id ASC)` FIFO 选中队首合规任务；若选中任务为 `urgent` 或 `normal`，将 `consecutive_non_background_dispatches + 1`；若选中任务本身即为 `background`，将其归零。
2. **非抢占铁律（`Urgent` 不中断运行中任务）**：
   - 新建 `urgent` 任务或通过 `set_task_priority_band`（GUI“加急”入口）将已有任务提升为 `urgent` 时，**严禁撤销、暂停、抢占任何正在持有 `status='active'` 租约运行中的任务**，亦严禁建设检查点热迁移机制；`urgent` 任务仅在当前运行任务自然完成、释放槽位或因自身显式取消/故障回收腾出槽位后，优先获得下一可用合规槽（仅当未达 `background` 防饥饿强制保底水位时排在队首）。
3. **禁止借优先级提权或超额铁律**：
   - `priority_band == 'urgent'` 仅改变合规候选队列内的相对出队次序，**绝不豁免或放宽** RBAC/`Task Mandate`、第 ① 节能力证据、`Budget Engine` 原子预留上限或 `Compute Node` 物理 `slots` / CPU / 内存硬限制。

### 2.2 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def set_task_priority_band(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    priority_band: str,  # "urgent" | "normal" | "background"
    expected_version: int,
    preempt_running: bool = False,
    idempotency_key: str | None,
) -> dict:
    """更新任务三档优先级并同步更新处于 queued 状态的队列项 priority_band；若 preempt_running=True 确定性抛 priority_preemption_not_supported；绝不中断活跃租约。"""

def configure_scheduler_fairness(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    max_non_background_streak: int,
    background_max_wait_seconds: int,
    expected_version: int,
    idempotency_key: str | None,
) -> dict: ...

def claim_next_v2(
    self,
    actor: ActorContext,
    *,
    project_id: str,
    node_id: str,
    daemon_instance_id: str,
    agent_instance_id: str,
    profile_id: str,
    executor_kind: str,
    model_id: str,
    model_capabilities: list[str],
    available_tools: list[str],
    env_fingerprint: str,
    ttl_seconds: int | None = None,
    idempotency_key: str | None,
) -> dict:
    """单事务完成三档+防饥饿选槽、Mandate 重验、六因子能力准入、原子预算预留与 ExecutionLease 签发。"""
```

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `invalid_priority_band` | 422 | `[需开发]` | V2.2 接口传入非 `{'urgent', 'normal', 'background'}` 的非法优先级值 |
| `priority_preemption_not_supported` | 409 | `[需开发]` | 请求借 `urgent` 优先级调整强制抢占、暂停或中断正在运行的任务租约 |
| `no_eligible_queued_task` | 409 | `[需开发]` | 队列为空，或虽有排队项（含 `urgent`）但均因权限/能力证据/预算不满足而无一可合规派发 |
| `mandate_required` / `budget_exceeded` / `resource_slot_exceeded` / `capability_evidence_missing` | 403 / 409 | `[需开发]` / `[实测]`（联动） | 直接指定 `urgent` 任务强制派发/获租时触碰权限、预算、节点槽位或能力证据硬边界 |

### 2.3 既有资产复用与不触碰边界

- **直接复用**：[008_worker_pool_queue.sql](../../migrations/008_worker_pool_queue.sql) `worker_pool_queue` 表与 `uq_pool_queue_queued_task` 唯一排队约束、[service.py](../../control_plane/service.py) 节点资源检查 `_effective_limits` / `_limit_violations` `[实测]`。
- **严禁触碰**：保留旧 `enqueue_worker_queue(priority='P0'..'P3')` 与 `claim_next` 旧兼容入口，旧入口写入时自动映射填充 `priority_band`，确保 Stage 3 既有队列测试零回归破坏。

### 2.4 正负向验收矩阵（第 ② 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-P-POS-01 | 正向 | 在 `slots=1` 的节点上先让 `TASK-bg`（`background`）持租 `LSE-1` 进入 `running`；随后依次将 `TASK-norm`（`normal`）与 `TASK-later`（`normal`）入队，并调用 `set_task_priority_band(TASK-later, priority_band="urgent")`；待 `TASK-bg` 正常完成释放 `LSE-1` 后调用 `claim_next_v2` | 提级期间 `LSE-1.status == 'active'` 且 `TASK-bg` 未被中断；`LSE-1` 释放后，`claim_next_v2` 确定性先选中 `TASK-later`（`urgent`）而非更早入队的 `TASK-norm`；历史 `P0/P1/P2/P3` 映射为 `urgent/normal/normal/background` 准确无误 | `[需开发]` |
| P1-ADR08-P-POS-02 | 正向 | **持续负载下 `Background` 防永久饥饿**：配置 `max_non_background_streak=2`；先入队合规 `TASK-bg-1`（`background`），再连续入队 4 个合规 `urgent` 任务 `TASK-urg-1..4`，依次释放槽位并调用 3 次 `claim_next_v2` | 第 1、2 次认领依次选中 `TASK-urg-1`、`TASK-urg-2`（`consecutive_non_background_dispatches` 增至 `2`）；第 3 次认领即使队列仍有 `TASK-urg-3/4`，防饥饿机制确定性选中 `TASK-bg-1`（`starvation_promoted == 1`）并将连续计数归零为 `0` | `[需开发]` |
| P1-ADR08-P-NEG-01 | 负向 | **禁止借 `Urgent` 突破权限/预算/槽位/能力证据**：分别构造 `priority_band='urgent'` 但 ① 无有效 `Task Mandate`、② 请求预留超出预算池剩余 Token、③ 缺第 ① 节已验证能力证据、④ 节点 `slots=1` 已占满的任务请求派发或认领 | 绝不因 `urgent` 放行：直接派发分别确定性抛 `mandate_required`（403）、`budget_exceeded`（409）、`capability_evidence_missing`（409）、`resource_slot_exceeded`（409）；队列认领跳过不合规 `urgent` 项或抛 `no_eligible_queued_task`（409） | `[需开发]` |
| P1-ADR08-P-NEG-02 | 负向 | **非法优先级与强制抢占请求拒绝**：调用 `set_task_priority_band` 传入 `priority_band="P0"` / `"super_urgent"`，或传入 `preempt_running=True` 企图抢占当前运行任务 | 前者确定性抛 `DomainError(code="invalid_priority_band", status_code=422)`；后者确定性抛 `DomainError(code="priority_preemption_not_supported", status_code=409)`，运行中租约毫发无损 | `[需开发]` |

---

## 3. ③ D/M/R 正交治理契约（难度、合并风险、构建发布风险三维独立不合并）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §1.4、§1.5；[准备表](../plans/phase0-phase1-contract-prep.md) 第 26 行。
- **关联 CORE**：CORE-006、CORE-007、CORE-008、CORE-010、CORE-020。
- **核心目标**：继续独立保留 `D1–D4`（任务难度与模型/上下文预算策略）、`M1–M3`（代码合并风险，Mandate 无合并权时以 `M0` 表示零合并上限）、`R0–R3`（构建与发布风险）三个正交治理维度，严禁合并为单一等级或互相推导降级；最终准入、安全门禁及预算约束全部由 Harness 依据确定性规则与真实证据判定 `[需开发]`。

### 3.1 三维正交存储与真实证据门禁重算不变量

#### 3.1.1 三维职责与正交独立表结构（`[需开发]`）

| 治理维度 | 合法枚举域 | 控制职责 | 权威事实源与增量列（`015` 迁移） |
| --- | --- | --- | --- |
| **难度维度 `D`** | `D1`、`D2`、`D3`、`D4` | 决定候选模型层级（`execution_channels.model_tier`）、Sub-PRD 治理深度与上下文预算策略档位（具体水位数值留 Phase 4 实测冻结 `[待验证]`） | 复用 `tasks.difficulty`（`CHECK` 校验归入服务层与新增触发校验，`D1–D4`）`[实测]` |
| **合并风险维度 `M`** | 任务/交付：`M1`、`M2`、`M3`（Mandate 封顶含 `M0` 禁合） | 决定代码合入所需的 CI 检查集、独立审查层（`functional / security / architecture / regression`）及是否强制要求 `M3` 审批 | 复用 `project_module_rules.min_merge_tier`、`delivery_module_snapshots.min_merge_tier`、`merge_records.merge_level` `[实测]`；`015` 为 `tasks` 新增 `target_merge_risk TEXT NOT NULL DEFAULT 'M1' CHECK (target_merge_risk IN ('M1', 'M2', 'M3'))` `[需开发]` |
| **构建发布风险维度 `R`** | `R0`、`R1`、`R2`、`R3` | 决定是否生成构建产物、目标部署环境门禁及是否强制要求所有者 `R3` 正式生产发布审批（`R0` 为无需构建发布） | 复用 `release_deployments.release_level`（`R0–R3`）与 `release_approvals`（`R3` 生产审批）`[实测]`；`015` 为 `tasks` 新增 `target_release_risk TEXT NOT NULL DEFAULT 'R0' CHECK (target_release_risk IN ('R0', 'R1', 'R2', 'R3'))` `[需开发]` |

#### 3.1.2 基于真实证据的确定性门禁判定公式（`[需开发]`）

1. **`D` 不得降级 `M`（低难度允许触发高合并风险）**：
   - 当交付物提交真实 `changed_files`（由 `GitCiAdapter.inspect_delivery_diff` 从真实 Git 仓库提取，禁止采信模型自报文件列表 `[实测]`）时，有效合并风险由确定性上确界计算：
     $$\text{effective\_merge\_risk} = \max_{\text{order } M1 < M2 < M3}\Big(\text{task.target\_merge\_risk},\ \max_{p \in \text{changed\_files}} \text{matched\_module\_min\_tier}(p)\Big)$$
   - 若 `task.difficulty == 'D1'` 的一字常量修改命中了 `min_merge_tier == 'M3'` 的核心安全模块或迁移路径，则 `effective_merge_risk` 确定性升为 `'M3'`：不仅必须满足 `M3` 独立审查与审批门禁，且若当前执行者所持 `Task Mandate.max_merge_risk < 'M3'`，合并申请立即被 Mandate 风险天花板硬阻断。
2. **`D / M` 不得吞并或豁免 `R`**：
   - 目标环境为 `production` 时，Harness 确定性强制 `effective_release_risk = 'R3'` 并校验 `release_approvals` 中绑定相同 `(project_id, build_id, artifact_sha256, target_env='production', release_level='R3')` 的所有者审批记录 `[实测]`，同时校验关联授权 `max_release_risk == 'R3'` `[需开发]`；绝不因 `difficulty == 'D1'` 或 `merge_level == 'M1'` 降低发布风险等级。
   - 反之，`target_release_risk == 'R0'`（仅合入代码不触发发布）绝不降低 `effective_merge_risk == 'M3'` 的代码合并门禁。

### 3.2 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def evaluate_orthogonal_dmr(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    delivery_id: str | None = None,
    target_env: str | None = None,
    mandate_id: str | None = None,
) -> dict:
    """基于任务元数据、真实 GitDelivery 模块快照与目标部署环境独立计算并返回三维正交判定结果 {"difficulty": str, "effective_merge_risk": str, "effective_release_risk": str, "m3_approval_required": bool, "r3_approval_required": bool, "mandate_allowed": bool}。"""
```

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `dmr_dimension_conflation_rejected` | 422 | `[需开发]` | 任何字段企图混填跨维度枚举（如在 `difficulty` 传 `'M3'`、在 `merge_level` 传 `'D1'`）或传入单一合并风险字段企图同时覆盖 `D/M/R` |
| `mandate_risk_ceiling_exceeded` | 403 | `[需开发]` | 真实证据算出的 `effective_merge_risk > mandate.max_merge_risk` 或 `effective_release_risk > mandate.max_release_risk` |
| `m3_approval_required` | 403 / 409 | `[实测]`（复用扩展） | `effective_merge_risk == 'M3'` 但缺失绑定当前 `(task_id, delivery_id, head_sha, revision_no)` 的有效 `M3` 审批证据 |
| `r3_approval_required` | 403 / 409 | `[实测]`（复用扩展） | `effective_release_risk == 'R3'`（或 `target_env == 'production'`）但缺失绑定当前 `artifact_sha256` 的所有者 `R3` 发布审批 |

### 3.3 既有资产复用与不触碰边界

- **直接复用**：[xingbu.py](../../control_plane/xingbu.py) 中 `project_module_rules` 路径前缀匹配与 `check_merge_gate`、[release.py](../../control_plane/release.py) 中 `release_approvals` / `release_deployments` 校验、[git_adapter.py](../../control_plane/git_adapter.py) 中 `inspect_delivery_diff` `[实测]`。
- **严禁触碰**：不修改 [005_admission_dispatch.sql](../../migrations/005_admission_dispatch.sql)、[006_git_merge_cabinet.sql](../../migrations/006_git_merge_cabinet.sql)、[009_multimodule_ci_merge_tier.sql](../../migrations/009_multimodule_ci_merge_tier.sql)、[011_release_rollback_ledger.sql](../../migrations/011_release_rollback_ledger.sql) 原表约束与只读触发器。

### 3.4 正负向验收矩阵（第 ③ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-DMR-POS-01 | 正向 | 配置模块规则 `control_plane/security -> min_merge_tier='M3'`；创建 `difficulty='D1'`、`target_merge_risk='M1'`、`target_release_risk='R0'` 的单行改动任务 `TASK-1`，提交触及 `control_plane/security/policy.py` 的真实交付 `DLV-1` 并调用 `evaluate_orthogonal_dmr` 与补齐 `M3` 审批后的 `check_merge_gate` | `evaluate_orthogonal_dmr` 返回 `difficulty == 'D1'`、`effective_merge_risk == 'M3'`、`effective_release_risk == 'R0'`、`m3_approval_required == True`、`r3_approval_required == False`；补齐独立审查与 `M3` 审批后合并门禁通过，库内 `tasks.difficulty` 仍为 `'D1'`、`target_release_risk` 仍为 `'R0'`，三维正交保留 | `[需开发]` |
| P1-ADR08-DMR-NEG-01 | 负向 | **低难度 `D1` 触碰高合并风险 `M3` 禁止免批通过**：沿上例 `difficulty='D1'` 且触碰 `M3` 模块的 `DLV-1`，① 在缺失 `merge_approvals` 时调用 `check_merge_gate` / `create_merge_record`；② 或持 `max_merge_risk='M1'` 的 `Task Mandate` 请求发起合并 | ① 确定性阻断并返回/抛 `m3_approval_required`（403/409）；② 确定性抛 `DomainError(code="mandate_risk_ceiling_exceeded", status_code=403)`；`merge_records` 零写入 | `[需开发]` |
| P1-ADR08-DMR-NEG-02 | 负向 | **低 `D / M` 禁止豁免 `R3` 发布审批及跨维混填拒绝**：① 对 `difficulty='D1'`、`merge_level='M1'` 产出的构建包，在无 `release_approvals` 时请求部署至 `target_env='production'`；② 创建/更新任务时将 `difficulty` 填为 `'M2'` 或将 `target_merge_risk` 填为 `'R3'` | ① 确定性抛 `r3_approval_required`（403/409），`release_deployments` 零写入；② 确定性抛 `DomainError(code="dmr_dimension_conflation_rejected", status_code=422)` | `[需开发]` |

---

## 4. ④ 人类归属与授权分离契约（`initiator_id / current_owner_id`、原子接手转接与目标解耦）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §3.1–§3.5、§3.7–§3.9；[准备表](../plans/phase0-phase1-contract-prep.md) 第 27 行。
- **关联 CORE**：CORE-001、CORE-003、CORE-015、CORE-020。
- **核心目标**：落实人类项目内自然平权与最小协作治理——保留原始发起人 `initiator_id` 永久可追溯，当前主责人 `current_owner_id` 默认等于人类发起人；项目内有权研发成员随时原子接手或转接（乐观锁防静默覆盖、无需原主责在线、不中断 Worker）；正式目标修订与主责变更严格解耦；**任何人类归属变化均不得自动扩大 `Task Mandate`、工具权限、数据访问范围、预算上限、项目权限或 `M3/R3` 审批权限** `[需开发]`。

### 4.1 归属数据模型、统一变更服务与安全隔离不变量

#### 4.1.1 `tasks` 增量字段与不可变触发器（`015` 迁移，`[需开发]`）

在保留 [002_ledger_v01.sql](../../migrations/002_ledger_v01.sql) 既有 `created_by` 与 `owner_actor_id` 列的基础上，为 `tasks` 追加以下列与触发器：

1. **`initiator_id TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT`**：
   - 人类直接发起任务（`origin_type = 'human'`）时，创建即绑定 `actor.actor_id`（必须对应 `agent_identities.kind = 'human'`），存量历史人类任务由 `015` 迁移从合规人类 `created_by` 回填；
   - 系统主动立案任务（`origin_type = 'agent_event'`）时**强制为 `NULL`**，严禁伪造填入人类外键；
   - **数据库级永久不可变触发器 `trg_tasks_initiator_immutable`**：`BEFORE UPDATE ON tasks WHEN OLD.initiator_id IS NOT NEW.initiator_id BEGIN SELECT RAISE(ABORT, 'initiator_id is immutable'); END;`。
2. **`current_owner_id TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT`**：
   - 人类直接发起时默认 `current_owner_id = initiator_id`；关联子任务（`origin_type = 'subtask'`）或关联缺陷修复任务（`origin_type = 'bug_case'`）允许显式继承父任务或已有主责；Agent 独立发现任务允许为 `NULL`（见第 5 节）；
   - 当 `current_owner_id IS NOT NULL` 时，目标主体必须是项目内具研发主责资格的人类成员（全局 `supreme_governor` 或在 `project_memberships` 中具 `project_lead / developer` 角色且 `kind = 'human'`；受限 `tester`、`agent_service`、`worker_service` 严禁担任人类任务主责人）；
   - 更新 `current_owner_id` 时同步镜像写入兼容列 `tasks.owner_actor_id = current_owner_id`，保持旧查询兼容；**不额外创建贡献者、关注者、任务级验收者等冗余人类角色表**。
3. **`origin_type TEXT NOT NULL DEFAULT 'human' CHECK (origin_type IN ('human', 'agent_event', 'subtask', 'bug_case'))`** 与 **`origin_ref TEXT`**（记录来源事件 ID、父 `task_id` 或 `bug_case_id`）。
4. **`owner_version INTEGER NOT NULL DEFAULT 1 CHECK (owner_version >= 1)`**：归属乐观锁版本号，每次归属变更原子递增 `owner_version + 1` 与 `tasks.version + 1`。

#### 4.1.2 自然接手、自然转接与目标修订解耦规则（`[需开发]`）

1. **统一确定性归属变更服务（`change_task_ownership`）**：
   - 同时承载**自然接手**（`mode = 'takeover'`，`new_owner_id = actor.actor_id`）与**自然转接**（`mode = 'transfer'`，`new_owner_id = target_owner_id`），不建立转接审批链或 `pending_acceptance` 状态机，无需原 `current_owner_id` 在线、无需额外授权单、无需 Router 协商。
   - **Worker 零中断保证**：单纯执行 `change_task_ownership` 时，严禁调用 `_reclaim_lease`、严禁改变 `lifecycle_status / execution_status / current_revision_id`、严禁终止活跃 `Agent Instance / Session`。
2. **正式目标修订与主责归属解耦**：
   - 否决“谁修订目标谁强制成为主责人”：调用 `create_revision` 或 `patch_task` 时新增可选布尔参数 `claim_ownership: bool = False`（默认 `False`）。
   - 当 `claim_ownership == False` 时，正式目标/验收标准修订仅由项目有权成员生成新 `TaskRevision`（记录修订人 `TaskRevision.created_by = actor.actor_id` 与 `revision_no + 1`）并按首批契约失效旧版租约与旧版 Mandate，**`tasks.current_owner_id` 与 `owner_version` 保持原值不变**；
   - 仅当调用方显式指定 `claim_ownership == True`（如 GUI“修订并接手”组合操作）并传入匹配的 `expected_owner_version` 时，才在同一数据库事务内原子完成新修订创建与 `current_owner_id = actor.actor_id` 更新。
3. **归属与执行授权绝对隔离铁律（ADR-08 §3.8）**：
   - `tasks.current_owner_id` 仅代表人类协作责任与通知/决策联系归属，**绝不参与首批契约第 2.1.1 节 `EffectivePerm` 四层权限交集的自动放大**；
   - 即使任务从普通 `developer` 转接给 `supreme_governor`（或由 `supreme_governor` 接手），已签发 `task_mandates` 的 `human_grantor_id`、`allowed_actions_json`、`allowed_tools_json`、`allowed_path_prefixes_json`、`budget_envelope_json`、`max_merge_risk`、`max_release_risk` 均保持原样不动，且**绝不视为已授予 `M3` 合并审批、`R3` 发布审批或绕过独立刑部验收**；若需调整 Agent 执行权限，必须由有权人类显式调用 `issue_task_mandate` 签发新 Mandate。

### 4.2 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def change_task_ownership(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    mode: str,  # "takeover" | "transfer"
    expected_owner_version: int,
    target_owner_id: str | None = None,
    reason: str = "",
    idempotency_key: str | None,
) -> dict:
    """项目内有权人类成员执行自然接手或转接；单事务完成乐观锁校验、current_owner_id 更新、task_events/audit_events 记录与成员通知事件入队；返回 {"task": dict, "previous_owner_id": str | None, "current_owner_id": str}。"""
```

（注：`create_revision` 与 `patch_task` 在保持既有参数向后兼容的基础上，追加关键字默认参数 `claim_ownership: bool = False`、`expected_owner_version: int | None = None` `[需开发]`。）

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `ownership_version_conflict` | 409 | `[需开发]` | `expected_owner_version != task.owner_version`（如两人同时并发接手同一任务，后提交者确定性冲突失败） |
| `invalid_task_owner_role` | 403 | `[需开发]` | 调用者或 `target_owner_id` 为受限 `tester`、非项目成员、已禁用账号或非人类主体（`agent_service / worker_service`） |
| `initiator_immutable` | 409 | `[需开发]` | 任何接口或数据库写入企图变更已落盘的 `tasks.initiator_id` |
| `mandate_scope_exceeded` / `m3_approval_required` / `r3_approval_required` | 403 | `[需开发]` / `[实测]` | 归属变更为更高权限人类后，Agent 企图在未重签 Mandate 或无显式审批单时越原授权执行或过门禁 |

### 4.3 既有资产复用与不触碰边界

- **直接复用**：[service.py](../../control_plane/service.py) 中 `create_task`、`create_revision`、`patch_task`、`_authorize`、`ProjectMembership`、`task_events`、`audit_events` `[实测]`。
- **严禁触碰**：保留既有 `create_task / create_revision / patch_task` 在不传新可选参数时的完全一致签名与返回字段（含 `owner_actor_id`），不破坏 Stage 1–7 任何存量测试。

### 4.4 正负向验收矩阵（第 ④ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-OWN-POS-01 | 正向 | 成员 `dev_a` 创建任务 `TASK-1`（`AIN-1` 持 `LSE-1` 进入 `running`）；原主责 `dev_a` 全程离线不操作，同项目成员 `dev_b` 调用 `change_task_ownership(mode="takeover", expected_owner_version=1)`，随后 `dev_b` 再调用 `change_task_ownership(mode="transfer", target_owner_id=dev_c, expected_owner_version=2)` | 初始 `initiator_id == current_owner_id == dev_a`；接手与转接均即时成功，`current_owner_id == dev_c`、`initiator_id == dev_a`、`owner_version == 3`；全过程 `LSE-1.status == 'active'` 且 `TASK-1.current_revision_no == 1` 未中断 Worker；`task_events` 完整记录两次归属变更与通知事件 | `[需开发]` |
| P1-ADR08-OWN-POS-02 | 正向 | **目标修订与主责解耦**：在 `TASK-1.current_owner_id == dev_c` 时，另一项目成员 `dev_a` 调用 `create_revision(..., claim_ownership=False)` 推进至 `REV-2`；随后 `dev_b` 调用 `patch_task(..., claim_ownership=True, expected_owner_version=3)` 推进至 `REV-3` | 第一次纯目标修订后 `current_revision_no == 2`（`REV-2.created_by == dev_a`），但 `current_owner_id` 严格保持 `dev_c` 未被强制改写；第二次显式组合操作后同事务更新 `current_revision_no == 3` 且 `current_owner_id == dev_b`（`owner_version == 4`） | `[需开发]` |
| P1-ADR08-OWN-NEG-01 | 负向 | **并发接手防覆盖、越权接手与篡改发起人拒绝**：① `dev_b` 与 `dev_c` 同时持 `expected_owner_version=1` 并发调用 `change_task_ownership`；② 跨项目用户 `dev_outsider`、项目内受限 `tester` 或 `agent_service` 尝试接手或被设为 `target_owner_id`；③ 尝试更新 `initiator_id` | ① 恰好 1 人成功，另 1 人确定性抛 `DomainError(code="ownership_version_conflict", status_code=409)`，零静默覆盖；② 确定性抛 `forbidden` 或 `invalid_task_owner_role`（403）；③ 确定性抛 `initiator_immutable`（409 / 触发器中止） | `[需开发]` |
| P1-ADR08-OWN-NEG-02 | 负向 | **归属变更绝不扩大 Mandate 与 M3/R3 权限**：`dev_a` 签发仅允许 `["read_file"]`、预算 `tokens=1000`、`max_merge_risk="M1"` 的 `MND-1`；最高管理员 `supreme_governor` 接手成为 `current_owner_id` 后，`AIN-1` 尝试 ① 调未授权工具 `"edit_file"`、② 预留 `1500` Token、③ 免审批通过 `M3` 合并门禁 | `MND-1` 全部字段与版本保持未变；动作 ① 抛 `mandate_scope_exceeded`（403），动作 ② 抛 `parent_budget_exceeded` / `budget_exceeded`（409），动作 ③ 抛 `m3_approval_required`（403/409），证明人类归属变化与 Agent 授权彻底分离 | `[需开发]` |

---

## 5. ⑤ 无主任务策略与资源结算契约（自主策略封顶、阻塞路由、超时挂起与三分类结算）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §3.6、§3.9；[准备表](../plans/phase0-phase1-contract-prep.md) 第 28 行。
- **关联 CORE**：CORE-003、CORE-004、CORE-013、CORE-014、CORE-015、CORE-019、CORE-020。
- **核心目标**：允许 Agent 基于已授权环境事件主动立案且 `current_owner_id` 暂时为空（不伪造人类外键、不强制绑 Project Sponsor）；冻结无主任务 **项目级预授权自主策略（`ProjectAutonomousPolicy`）硬天花板**、**阻塞推送团队群聊/待认领队列**、**超时自动挂起安全停止**，以及**可回收资源释放 / 已消耗正常结算 / 未知消耗持续保守占用至可靠对账**的完整确定性闭环 `[需开发]`。

### 5.1 数据表结构、权限天花板与三分类结算不变量

#### 5.1.1 新增表字段与硬性上限约束（`015` 迁移，`[需开发]`）

1. **`project_autonomous_policies` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `PAP-<hex>`）
   - `project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE RESTRICT`
   - `status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled'))`
   - `allowed_event_sources_json TEXT NOT NULL DEFAULT '[]'`（已授权系统事件类型白名单，如 `["ci_check_failed", "patrol_drift", "bug_auto_triage"]`）
   - `allowed_actions_json TEXT NOT NULL DEFAULT '["task.read", "revision.read", "ci.check.read"]'`
   - `allowed_tools_json TEXT NOT NULL DEFAULT '["read_file"]'`
   - `allowed_executors_json TEXT NOT NULL DEFAULT '["local_deterministic"]'`
   - `allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]'`
   - `max_difficulty TEXT NOT NULL DEFAULT 'D2' CHECK (max_difficulty IN ('D1', 'D2'))`
   - `max_merge_risk TEXT NOT NULL DEFAULT 'M1' CHECK (max_merge_risk IN ('M0', 'M1'))`（**数据库级 `CHECK` 硬性锁死：无主自主策略默认仅限只读诊断、巡检与 `M0/M1` 低风险修复，严禁配置为 `M2` 或 `M3`**）
   - `max_release_risk TEXT NOT NULL DEFAULT 'R0' CHECK (max_release_risk IN ('R0', 'R1'))`（**数据库级 `CHECK` 硬性锁死：严禁配置为 `R2` 或 `R3`**）
   - `max_concurrent_slots INTEGER NOT NULL DEFAULT 1 CHECK (max_concurrent_slots >= 1)`
   - `max_calls INTEGER NOT NULL CHECK (max_calls >= 0)`
   - `max_total_tokens INTEGER NOT NULL CHECK (max_total_tokens >= 0)`
   - `max_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (max_cost_micros >= 0)`
   - `escalation_timeout_seconds INTEGER NOT NULL DEFAULT 900 CHECK (escalation_timeout_seconds >= 1)`
   - `approved_by_human_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`（须由项目有权人类预签批，供无主 Mandate 溯源 `human_grantor_id`）
   - `created_at TEXT NOT NULL`、`updated_at TEXT NOT NULL`、`version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`。

2. **`unowned_claim_queue` 表（无主任务阻塞升级与待认领队列）`[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `UCQ-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT`
   - `revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT`
   - `escalation_reason TEXT NOT NULL CHECK (escalation_reason IN ('task_blocked', 'budget_warning', 'human_decision_required', 'policy_ceiling_hit'))`
   - `cabinet_report_id TEXT NOT NULL REFERENCES cabinet_reports(id) ON DELETE RESTRICT`（强制绑定同事务生成的团队群聊通知记录）
   - `status TEXT NOT NULL DEFAULT 'awaiting_claim' CHECK (status IN ('awaiting_claim', 'timed_out_suspended', 'claimed', 'cancelled'))`
   - `escalated_at TEXT NOT NULL`、`timeout_at TEXT NOT NULL`、`suspended_at TEXT`
   - `claimed_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT`、`claimed_at TEXT`
   - `resource_settlement_json TEXT NOT NULL DEFAULT '{}'`（记录挂起时刻释放槽数、退还预留量、已结算量与保守占用量摘要）
   - `version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`
   - 部分唯一索引：`CREATE UNIQUE INDEX uq_active_unowned_claim_per_task ON unowned_claim_queue(task_id) WHERE status IN ('awaiting_claim', 'timed_out_suspended')`。

#### 5.1.2 阻塞升级路由、超时挂起与三分类资源结算状态机（`[需开发]`）

1. **封顶签发**：当 `tasks.current_owner_id IS NULL` 时，系统自动生成的无主 `Task Mandate` 与 `task_budget_envelopes` 在所有维度上必须满足 `MandateScope ⊆ ProjectAutonomousPolicy`；任何超出自主策略的请求在立案或派发点立即确定性拒绝（`autonomous_policy_ceiling_exceeded`，403）。
2. **阻塞升级双路由**：无主任务遇到执行受阻、触及预算告警阈值、触碰自主策略上限或需要人工目标裁决时，调用 `escalate_unowned_task` 在同一写事务内：
   - 向既有 `cabinet_reports` 表写入 `target_channel = 'group_chat'`、`report_type = 'blocked'` 的团队群聊告警记录；
   - 向 `unowned_claim_queue` 写入 `status = 'awaiting_claim'`、`timeout_at = escalated_at + escalation_timeout_seconds` 的待认领项。
3. **超时自动挂起、安全停止与三分类资源结算**：当 `now >= timeout_at` 且任务仍满足 `current_owner_id IS NULL` 时，`suspend_timed_out_unowned_task`（可由巡检/Watchdog 周期触发）执行确定性收口：
   - **安全停止与挂起**：将任务置 `lifecycle_status = 'paused'`（`pause_reason = 'unowned_escalation_timeout'`），撤销全部活跃 `execution_leases`（`reason = 'unowned_escalation_timeout'`），取消 `worker_pool_queue` 排队项，终止关联外部执行进程并核验停止回执，将 `Agent Instance` 置 `paused` 或 `stopped`；
   - **第 1 类（可回收资源释放）**：归还计算节点执行槽；对所有 `status = 'reserved'` 且 `dispatch_committed = 0`（确未发出外部调用）的预算预留调用首批契约 `release_budget_reservation`，全额释放 `active_slot_held = 0` 与未消耗预留额度回可用池；
   - **第 2 类（已消耗额度正常结算）**：对所有已取得可验证精确回执（`usage_kind = 'actual'`）的调用，按 `settle_budget_reservation` 正常扣减真实消耗并归还预留差额与执行槽；
   - **第 3 类（未知消耗持续保守占用）**：对所有 `dispatch_committed = 1` 但因中断/超时无精确回执（`usage_kind IN ('pending', 'unknown')`）的调用，在确认外部进程已终止（`process_terminated_verified = True`）后调用首批契约 `hold_unknown_usage`——**释放执行槽（`active_slot_held = 0`），但将预留的 `calls / tokens / cost_micros` 全额保留在 `conservative_held_*` 桶内**，严禁当成 0 释放，直至后续凭哈希证据完成 `reconcile_conservative_hold` 可靠对账；
   - 更新 `unowned_claim_queue.status = 'timed_out_suspended'`，静默等待任意项目内有权人类成员通过第 4 节 `change_task_ownership(mode='takeover')` 自然认领（认领时同事务将队列项更新为 `'claimed'`）。

### 5.2 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def upsert_project_autonomous_policy(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    allowed_event_sources: list[str],
    allowed_actions: list[str],
    allowed_tools: list[str],
    allowed_executors: list[str],
    allowed_path_prefixes: list[str],
    max_difficulty: str = "D2",
    max_merge_risk: str = "M1",
    max_release_risk: str = "R0",
    max_concurrent_slots: int = 1,
    max_calls: int,
    max_total_tokens: int,
    max_cost_micros: int = 0,
    escalation_timeout_seconds: int = 900,
    status: str = "active",
    idempotency_key: str | None,
) -> dict: ...

def create_autonomous_task(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    event_source: str,
    origin_ref: str,
    title: str,
    goal: str,
    priority_band: str = "background",
    difficulty: str = "D1",
    target_profile_id: str,
    requested_actions: list[str],
    requested_tools: list[str],
    requested_executors: list[str],
    requested_path_prefixes: list[str],
    requested_budget: dict,
    acceptance_criteria: list[str],
    constraints: list[str],
    initiator_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """基于已授权环境事件创建 initiator_id=None、current_owner_id=None 的无主任务及受 ProjectAutonomousPolicy 封顶的 Task Mandate。"""

def escalate_unowned_task(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    escalation_reason: str,
    summary: str,
    idempotency_key: str | None,
) -> dict: ...

def suspend_timed_out_unowned_task(
    self,
    actor: ActorContext,
    claim_entry_id: str,
    *,
    process_terminated_verified: bool,
    now_override: str | None = None,
    idempotency_key: str | None,
) -> dict: ...
```

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `autonomous_policy_missing_or_disabled` | 403 | `[需开发]` | 目标项目未配置 `project_autonomous_policies` 或 `status != 'active'` 时请求主动立无主任务 |
| `unauthorized_autonomous_event_source` | 403 | `[需开发]` | `event_source` 不在项目自主策略 `allowed_event_sources_json` 白名单内 |
| `autonomous_policy_ceiling_exceeded` | 403 | `[需开发]` | 无主任务请求或自主策略配置试图突破天花板（如请求未授权工具/路径、超预算上限、难度 `> max_difficulty`，或企图申请 `M2/M3` 合并、`R2/R3` 发布） |
| `forged_human_initiator_rejected` | 422 | `[需开发]` | `origin_type == 'agent_event'` 时传入非空 `initiator_id` 企图伪造人类外键 |

### 5.3 既有资产复用与不触碰边界

- **直接复用**：[006_git_merge_cabinet.sql](../../migrations/006_git_merge_cabinet.sql) 与 [cabinet.py](../../control_plane/cabinet.py) 中 `cabinet_reports`（`report_type='blocked'`、`target_channel='group_chat'` 追加只读群聊报告账本）`[实测]`；衔接首批契约第 3、4 节的预算预留状态机与 `pause_task` 机制 `[需开发]`。
- **严禁触碰**：不修改 [006_git_merge_cabinet.sql](../../migrations/006_git_merge_cabinet.sql) 原表与只读触发器；不强制给无主任务塞入虚拟人类账号或假 Sponsor。

### 5.4 正负向验收矩阵（第 ⑤ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-UNO-POS-01 | 正向 | 配置 `PAP-1`（允许事件 `["patrol_drift"]`、只读工具、`M1/R0`、`tokens=2000`、`escalation_timeout_seconds=60`）；Agent 主动创建无主任务 `TASK-uno`；运行中产生 3 笔预留：`BRV-1`（已发并按 `actual_tokens=300` 结算）、`BRV-2`（未发出 `dispatch_committed=0, reserved_tokens=500`）、`BRV-3`（已发出 `dispatch_committed=1, reserved_tokens=400`，因阻塞无回执）；调用 `escalate_unowned_task(escalation_reason="human_decision_required")`，时钟推进 `+61s` 后调用 `suspend_timed_out_unowned_task(process_terminated_verified=True)`，最后由 `dev_a` 调用 `change_task_ownership(mode="takeover")` | 立案时 `initiator_id is None` 且 `current_owner_id is None`；升级时同事务生成 `cabinet_reports(target_channel='group_chat', report_type='blocked')` 与 `unowned_claim_queue(status='awaiting_claim')`；超时挂起后：`TASK-uno.lifecycle_status == 'paused'`、活跃租约全部 `'revoked'`、池 `active_slots_held == 0`（执行槽释放）、`settled_tokens == 300`、`BRV-2` 置 `'released'`（500 返还可用池）、`BRV-3` 置 `'conservative_held'`（`conservative_held_tokens == 400` 持续冻结）；`dev_a` 接手后 `unowned_claim_queue.status == 'claimed'` 且 `current_owner_id == dev_a` | `[需开发]` |
| P1-ADR08-UNO-NEG-01 | 负向 | **无主任务突破自主策略封顶拒绝**：① 无主任务请求 `max_merge_risk="M3"`、`max_release_risk="R2"`、`difficulty="D3"`、未授权写工具或超 `PAP-1.max_total_tokens`；② 传入未授权事件源 `"random_chat"`；③ 在 `PAP-1` 禁用状态下调用 `create_autonomous_task` | ① 确定性抛 `DomainError(code="autonomous_policy_ceiling_exceeded", status_code=403)`；② 抛 `DomainError(code="unauthorized_autonomous_event_source", status_code=403)`；③ 抛 `DomainError(code="autonomous_policy_missing_or_disabled", status_code=403)`；库内零违规无主任务与 Mandate 落盘 | `[需开发]` |
| P1-ADR08-UNO-NEG-02 | 负向 | **伪造人类发起人与未知消耗违规清零拒绝**：① 调用 `create_autonomous_task` 时传入 `initiator_id=dev_a.id`；② 超时挂起后在无对账证据时企图将 `BRV-3`（`conservative_held`）调用 `release_budget_reservation` 或空证据 `reconcile_conservative_hold` 释放为可用额度 | ① 确定性抛 `DomainError(code="forged_human_initiator_rejected", status_code=422)`；② 分别确定性抛 `reservation_already_dispatched`（409）与 `reconciliation_evidence_required`（422），400 未知额度保持冻结 | `[需开发]` |

---

## 6. ⑥ 5 类外部边界可替换接口契约（静态 `Protocol / ABC` 与反过度抽象铁律）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §5.1、§5.2、§5.4、§5.5；[准备表](../plans/phase0-phase1-contract-prep.md) 第 29 行。
- **关联 CORE**：CORE-006、CORE-007、CORE-011、CORE-016、CORE-020。
- **核心目标**：采用轻量可组合架构（Composable Architecture），将可替换接口**严格收窄且仅限于 5 类外部适配边界**（支持启动时静态装配与单测独立替换）；内部 9 大核心模块保持标准 Python 包结构，严禁建设自研动态插件微内核、运行时热卸载、自动发现系统或无意义内部接口转发层 `[需开发]`。

### 6.1 五类显式可替换 `Protocol` 契约与静态装配表

#### 6.1.1 唯一合法的五类外部适配边界汇总（`[需开发]`）

| 序号 | 外部适配边界 | 标准接口名（`@runtime_checkable Protocol`） | 核心契约方法与不可绕过约束 | 既有可复用基础 |
| --- | --- | --- | --- | --- |
| 1 | `Executor Adapters` | `ExecutorAdapterProtocol` | `probe_capabilities() -> ExecutorCapabilityDescriptor`（声明 `bound_enforcement_mode`、计量能力与取消语义）、`start_turn(req: AuthorizedTurnRequest) -> TurnHandle`、`cancel_turn(handle: TurnHandle) -> CancelTerminationReceipt`（含终止 PID、残留 PID 核验与外部副作用列表）、`collect_usage(handle: TurnHandle) -> UsageReceipt`（严格区分 `actual / estimated / unknown`） | 扩展既有 [adapters/base.py](../../control_plane/adapters/base.py) 最小协议思想 `[实测]`；具体 CLI/API 实现为 `[需开发]` |
| 2 | `Tools / MCP` | `ToolMcpGatewayProtocol` | `list_tools(scope: str) -> list[ToolSpec]`、`invoke_tool(call: AuthorizedToolCall) -> ToolCallResult`；**`AuthorizedToolCall` 仅能由 Harness 核心 `authorize_execution_point` 校验通过后签发构造，受控凭据由宿主环境变量注入且输出强制脱敏，禁止暴露无鉴权直调方法** | 脱敏规则复用 [git_adapter.py](../../control_plane/git_adapter.py) `_SECRET_PATTERNS` `[实测]`；网关协议为 `[需开发]` |
| 3 | `Skills` | `SkillProviderProtocol` | `resolve_verified_skill(project_id: str, skill_key: str, version_no: int | None) -> VerifiedSkillBundle`、`validate_skill_safety(candidate: SkillCandidate) -> SkillSafetyReport`；强制沿用礼部 S1–S3 版本与安全验证治理，仅允许加载库内 `status == 'active'` 且 `content_sha256` 校验一致的 Skill | 复用 [013_knowledge_skill_ledger.sql](../../migrations/013_knowledge_skill_ledger.sql) 与 [knowledge.py](../../control_plane/knowledge.py) `skills / skill_versions` `[实测]` |
| 4 | `Git / CI Adapter` | `GitCiAdapterProtocol` | `inspect_delivery_diff(repo_path, base_ref, head_ref) -> dict`、`check_merge_clean(repo_path, target_branch, head_ref) -> dict`、`execute_controlled_merge(repo_path, target_branch, head_ref, *, expected_base_sha, message) -> dict`、`run_or_fetch_ci_checks(...) -> list[dict]`、`inspect_branch_protection(...) -> dict` | 直接封装既有 [git_adapter.py](../../control_plane/git_adapter.py) 本地确定性实现为默认 `LocalGitCiAdapter` `[实测]` |
| 5 | `LLM / Model Client` | `ModelClientProtocol` | `complete(req: AuthorizedModelRequest) -> ModelCompletionReceipt`（强制绑定已提交 `reservation_id` 与结构化用量回执）、`health_check() -> dict` | 接口与实现均为 `[需开发]` |

#### 6.1.2 启动时不可变静态装配与明确禁止的基础设施（`[需开发]`）

1. **静态只读装配容器 `AdapterRegistry`**：
   ```python
   @dataclass(frozen=True)
   class AdapterRegistry:
       executors: Mapping[str, ExecutorAdapterProtocol]
       tool_mcp: ToolMcpGatewayProtocol
       skills: SkillProviderProtocol
       git_ci: GitCiAdapterProtocol
       model_clients: Mapping[str, ModelClientProtocol]
   ```
   - 在 `create_app(..., adapters: AdapterRegistry | None = None)` 启动阶段一次性执行协议完备性校验并将映射包装为只读 `MappingProxyType`；运行期不存在任何动态注册、热替换、热卸载 API。
2. **内部 9 核心模块零冗余抽象纪律**：
   - `Ledger`、`RBAC / Mandate`、`Budget Engine`、`Lease / Fencing`、`Scheduler`、`Event Engine`、`Memory Engine`、`Watchdog`、`Merge Gate` 统一作为 `control_plane` 下的标准 Python 模块/子包直接导入协作。
   - **明确禁止建设（静态合规检查单测硬门禁）**：① 动态插件微内核或生命周期容器；② Cordis / TypeScript 迁移；③ 动态依赖图编排器；④ 运行时热卸载/热重载模块加载器；⑤ `importlib.metadata.entry_points` / 目录扫描式模块自动发现；⑥ 为上述 9 个内部单实现核心模块定义伪 `Protocol / ABC` 转发壳；⑦ 独立微服务拆分。

### 6.2 确定性拒绝错误码（`[需开发]`）

| 错误码 / 异常标识 | HTTP / 层级 | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `invalid_adapter_contract` | 启动阻断（`StartupIntegrityError`） | `[需开发]` | 装配进 5 类槽位的任一实例未满足对应 `@runtime_checkable Protocol` 签名或字典键为空 |
| `runtime_mutation_forbidden` | 409 / `TypeError` | `[需开发]` | 运行期尝试向冻结的 `AdapterRegistry` 增删、替换或卸载适配器 |
| `unauthenticated_tool_bypass_denied` | 403 | `[需开发]` | 未携带经 `authorize_execution_point` 签发的有效鉴权凭证直接调用 `ToolMcpGateway.invoke_tool` |
| `unverified_skill_rejected` | 403 | `[需开发]` | 请求加载状态非 `'active'`（如 `'draft' / 'pending' / 'revoked'`）、`content_sha256` 不匹配或违反 S1–S3 风险门槛的 Skill |

### 6.3 既有资产复用与不触碰边界

- **直接复用**：[git_adapter.py](../../control_plane/git_adapter.py) 全部既有函数与 `GitAdapterError` 错误码体系、[knowledge.py](../../control_plane/knowledge.py) Skill 审核台账、[adapters/base.py](../../control_plane/adapters/base.py)（保留既有 `HostAdapter` / `LocalOnlyAdapter` 符号以兼容已有导入）`[实测]`。
- **严禁触碰**：不重构搬迁 `control_plane/` 既有模块路径导致存量 `from control_plane...` 导入断裂（遵守 V3.1 §2.1 `Incremental Refactoring`）。

### 6.4 正负向验收矩阵（第 ⑥ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-BND-POS-01 | 正向 | 构造两组独立的 5 类外部边界合规实现（组 A：默认本地确定性实现；组 B：契约测试替身实现），分别传入 `build_adapter_registry` 与 `create_app` 运行契约套件，并执行仓库 AST 架构合规扫描 | 两组实现在不修改任何内部核心模块代码的前提下全部装配成功并通过契约测试；AST 扫描确认仅存在上述 5 类外部 `Protocol`，零 `entry_points` / 动态插件加载器，内部核心模块零伪抽象转发层 | `[需开发]` |
| P1-ADR08-BND-NEG-01 | 负向 | **不合规适配器阻断与运行期热改拒绝**：① 将缺失 `cancel_turn` 方法的对象传入 `executors` 装配；② 对已启动的 `app.state.adapters` 尝试赋值替换 `git_ci` 或往 `executors` 字典新增键 | ① 启动阶段立即确定性抛 `StartupIntegrityError(code="invalid_adapter_contract")`；② 运行期修改立即抛 `TypeError` / `DomainError(code="runtime_mutation_forbidden", status_code=409)` | `[需开发]` |
| P1-ADR08-BND-NEG-02 | 负向 | **外部工具绕过 Mandate 与未激活 Skill 拒绝**：① 伪造未由 `authorize_execution_point` 签发的调用对象直调 `tool_mcp.invoke_tool`；② 通过 `skills.resolve_verified_skill` 请求加载 `status='draft'` 或内容哈希被篡改的 Skill | ① 确定性抛 `DomainError(code="unauthenticated_tool_bypass_denied", status_code=403)`；② 确定性抛 `DomainError(code="unverified_skill_rejected", status_code=403)`，审计表完整记录拒绝事件 | `[需开发]` |

---

## 7. ⑦ 核心共享事务与失效阻断契约（单一 DB 事务上下文与强制边界 Fail-Closed）

- **依据条款**：[ADR-08_FINAL](../adr/ADR-08_FINAL.md) §5.2、§5.3、§5.5；[准备表](../plans/phase0-phase1-contract-prep.md) 第 30 行。
- **关联 CORE**：CORE-001、CORE-007、CORE-008、CORE-014、CORE-015、CORE-020。
- **核心目标**：确保内部 9 大核心模块（`Ledger`、`RBAC / Mandate`、`Budget Engine`、`Lease / Fencing`、`Scheduler`、`Event Engine`、`Memory Engine`、`Watchdog`、`Merge Gate`）共享同一中央数据库事务上下文，任何外部适配器替换均不得绕过、禁用或拆散核心原子事务；当任何核心强制服务初始化失败、缺失或完整性异常时，确定性硬阻断相关运行 `[需开发]`。

### 7.1 共享事务上下文协议与不可绕过强制边界

#### 7.1.1 单一 `Session` 传递与禁止分裂提交不变量（`[需开发]`）

1. **内部核心模块 `_in_tx` 协作契约**：
   - 9 大核心模块的所有状态变更原语均以显式传入的活跃 `session: sqlalchemy.orm.Session` 为唯一数据库事务载体（如 `rbac.verify_mandate_in_tx(session, ...)`、`budget.reserve_in_tx(session, ...)`、`scheduler.claim_entry_in_tx(session, ...)`、`lease.acquire_in_tx(session, ...)`、`ledger.append_event_in_tx(session, ...)`、`merge_gate.verify_and_record_in_tx(session, ...)`）。
   - 外层用例入口（`LedgerService` / `HarnessKernel`）统一以单一 `with self.database.session() as session, session.begin():` 开启原子工作单元（Unit of Work）；**严禁任何被调用的内部核心模块在同一业务链中途私自调用 `self.database.session()` 开启第二条独立连接提前提交局部状态**（唯一例外：业务写事务因鉴权或门禁拒绝而整笔回滚后，通过独立的 `_record_rejection` 短事务追加拒绝审计记录，确保零业务脏写且拒绝审计不丢失 `[实测]` 既有模式复用）。
2. **外部适配器 I/O 与核心数据库事务的严格两阶段围栏**：
   - 5 类外部适配器执行子进程或网络调用时**不得持有打开的 SQLite 写事务锁**，亦**不得直接读写数据库 Session**；
   - 所有涉及外部适配器的流程强制执行「事务 T1（鉴权 + 预算预留/状态锁定 + 递增版本/Fencing）→ 释放锁调用外部适配器 → 事务 T2（复核 `revision_id`、`lease_epoch`、`fencing_token`、`expected_base_sha` 与 Mandate 仍有效后原子结算并写账本/审计）」：若外部调用期间 Mandate 被撤销、任务被取消或修订已推进，T2 确定性拒绝写回并按第 1 批契约安全转入 `lease_revoked` / `conservative_held`，保证核心账本永不撕裂。

#### 7.1.2 核心强制边界清单与失效硬阻断（`MandatoryKernelGuard`，`[需开发]`）

1. **八项不可绕过安全不变量（Harness Mandatory Boundaries）**：
   - ① 身份认证（`Auth / Identity`）
   - ② 四层权限交集与任务授权（`RBAC / Task Mandate`）
   - ③ 多维原子预算（`Budget Engine`）
   - ④ 租约代次与写回围栏（`Lease / Fencing`）
   - ⑤ 中央账本事务与外键/迁移校验一致性（`Ledger & DB Integrity`，含 `PRAGMA foreign_keys == 1`）
   - ⑥ 工具与动作执行点鉴权（`Execution-Point Authorization`）
   - ⑦ 独立审查与受控合并门禁（`Merge Gate`）
   - ⑧ 追加只读安全审计（`Audit Logger`）
2. **启动与运行期失效即阻断（Fail-Closed）规则**：
   - `create_app()` 与后台守护/调度入口启动时必须运行 `MandatoryKernelGuard.verify_ready()`：逐一校验数据库 `schema_migrations` 校验和、`PRAGMA integrity_check == 'ok'`、`PRAGMA foreign_keys == 1`、上述八项强制核心服务实例非空且自检通过、5 类外部 `AdapterRegistry` 已合规冻结，且不存在任何企图关闭鉴权/预算/门禁的配置或环境变量（如检测到任何 bypass 标志立即拒绝启动）。
   - Phase 3 / Phase 4 / Phase 5 依次落地的 `Event Engine`、`Memory Engine`、`Watchdog` 在对应阶段挂载后纳入同一 `MandatoryKernelGuard`；在尚未挂载的早期阶段，若请求调用依赖未就绪引擎的高阶运行路径，确定性返回 `mandatory_service_unavailable`（HTTP 503），**严禁用静默吞掉事件的空壳 `NoOp` 假装功能已运行**。

### 7.2 服务层/内核层方法签名与确定性拒绝错误码（`[需开发]`）

```python
class KernelUnavailableError(RuntimeError):
    def __init__(self, code: str, component: str, message: str):
        super().__init__(message)
        self.code = code
        self.component = component
        self.message = message

def verify_mandatory_kernel(
    self,
    *,
    required_components: tuple[str, ...] = (
        "database_integrity",
        "auth_identity",
        "rbac_mandate",
        "budget_engine",
        "lease_fencing",
        "scheduler",
        "merge_gate",
        "audit_logger",
    ),
) -> dict:
    """启动期与关键门禁前核验全部强制核心组件与 SQLite 外键/迁移完整性；任一缺失、未就绪或异常立即抛 KernelUnavailableError 阻断运行。"""
```

| 错误码 / 异常标识 | HTTP / 层级 | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `mandatory_service_unavailable` | 启动阻断 / HTTP 503 | `[需开发]` | 任一核心强制服务缺失（`None`）、初始化抛错、自检失败、阶段组件未挂载或连接 `PRAGMA foreign_keys != 1` |
| `security_invariant_bypass_forbidden` | 启动阻断 / HTTP 403 | `[需开发]` | 配置、环境变量或自定义适配器企图禁用/跳过认证、Mandate、原子预算、Fencing、Merge Gate 或审计 |
| `nested_split_transaction_detected` | 500（回滚阻断） | `[需开发]` | 同一复合核心事务上下文中检测到违背单一 `Session` 纪律的分裂写会话企图 |

### 7.3 既有资产复用与不触碰边界

- **直接复用**：[db.py](../../control_plane/db.py) 中 SQLite 连接事件监听（`PRAGMA journal_mode=WAL`、`PRAGMA foreign_keys=ON`、`busy_timeout=5000`）与 `schema_migrations` 校验和机制、[api.py](../../control_plane/api.py) `create_app` 异常处理器、[service.py](../../control_plane/service.py) `_record_rejection` 拒绝审计独立落盘机制 `[实测]`。
- **严禁触碰**：保持 `/health` 与 Stage 1–7 既有 API 路由前缀 `/api/v1` 及错误响应包结构 `{"error": {"code": ..., "message": ...}}` 完全兼容。

### 7.4 正负向验收矩阵（第 ⑦ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ADR08-TX-POS-01 | 正向 | 静态切换不同合规 `ExecutorAdapter` 与 `GitCiAdapter` 实现，依次执行复合派发（`claim_next_v2`）与复合受控合并登记（`Merge Gate` 核验 + `merge_records` + `tasks` 状态跃迁 + `audit_events`） | 跨模块状态在单一 `Session` 事务内原子落盘一致；替换外部适配器后 RBAC/Mandate、预算扣占、`fencing_token` 单调性与 `Merge Gate` 全部保持强制生效 | `[需开发]` |
| P1-ADR08-TX-NEG-01 | 负向 | **共享事务中途异常整笔原子回滚**：在跨模块复合认领事务（已执行队列状态修改、预算预留扣减、租约插入）提交前的最后一步审计/账本写入注入确定性故障（或触发预算/Fencing 违例） | 整笔 SQLite 事务 100% 原子回滚：`worker_pool_queue.status` 仍为 `'queued'`、`budget_pools` 各项占用计数 `== 0`、`execution_leases` 零新增、`tasks.lifecycle_status` 仍为 `'ready'`，数据库零半提交脏残留 | `[需开发]` |
| P1-ADR08-TX-NEG-02 | 负向 | **核心强制服务缺失或关闭外键时启动与运行即阻断**：分别模拟 ① `budget_engine=None` 或 `rbac_mandate` 初始化异常、② `merge_gate` 组件缺失、③ 数据库连接 `PRAGMA foreign_keys=OFF`、④ 注入绕过 Mandate 检查标志后调用 `create_app()` / `verify_mandatory_kernel()` 或派发接口 | ①②③ 立即确定性抛 `KernelUnavailableError(code="mandatory_service_unavailable")`（HTTP 503 或应用启动直接失败退出）；④ 确定性抛 `security_invariant_bypass_forbidden`（403 / 启动阻断）；零请求被 Fail-Open 放行 | `[需开发]` |

---

## 8. 本批冻结结论、用例统计与后续门禁（供 Grok 独立复核）

1. **本轮完成落盘范围**：已在独立契约文件 `docs/contracts/phase1-adr08-increments-contracts.md` 内严格依据 [ADR-08_FINAL](../adr/ADR-08_FINAL.md) 原文与 [准备表](../plans/phase0-phase1-contract-prep.md) 第 22–30 行，按 `①→②→③→④→⑤→⑥→⑦` 依赖顺序完成 Phase 1 第二批七项增量契约（T 停止准入与能力证据、P 三档与公平性、D/M/R 正交、人类归属与授权分离、无主任务策略与资源结算、5 类外部边界可替换接口、核心共享事务与失效阻断）的对象/增量列不变量、协议与服务层签名、确定性拒绝错误码、同事务边界、既有资产保护边界及 **24 条可执行正负向验收用例（正向 10 条、确定性负向 14 条）** 定义：
   - 第 ① 节（T 停止准入与能力证据）：正向 `2` 条（`P1-ADR08-T-POS-01..02`）+ 负向 `2` 条（`P1-ADR08-T-NEG-01..02`）= `4` 条；
   - 第 ② 节（P 三档与公平性）：正向 `2` 条（`P1-ADR08-P-POS-01..02`）+ 负向 `2` 条（`P1-ADR08-P-NEG-01..02`）= `4` 条；
   - 第 ③ 节（D/M/R 正交）：正向 `1` 条（`P1-ADR08-DMR-POS-01`）+ 负向 `2` 条（`P1-ADR08-DMR-NEG-01..02`）= `3` 条；
   - 第 ④ 节（人类归属与授权分离）：正向 `2` 条（`P1-ADR08-OWN-POS-01..02`）+ 负向 `2` 条（`P1-ADR08-OWN-NEG-01..02`）= `4` 条；
   - 第 ⑤ 节（无主任务策略与资源结算）：正向 `1` 条（`P1-ADR08-UNO-POS-01`）+ 负向 `2` 条（`P1-ADR08-UNO-NEG-01..02`）= `3` 条；
   - 第 ⑥ 节（5 类外部边界可替换接口）：正向 `1` 条（`P1-ADR08-BND-POS-01`）+ 负向 `2` 条（`P1-ADR08-BND-NEG-01..02`）= `3` 条；
   - 第 ⑦ 节（核心共享事务与失效阻断）：正向 `1` 条（`P1-ADR08-TX-POS-01`）+ 负向 `2` 条（`P1-ADR08-TX-NEG-01..02`）= `3` 条。
2. **首批契约与基线零污染确认**：首批契约 [phase1-core-d3d4-contracts.md](phase1-core-d3d4-contracts.md) 原始字节零改动；`migrations/001`–`013`、`Plan/`、[V3.1_AUTONOMY_MANDATE.md](../governance/V3.1_AUTONOMY_MANDATE.md)、[BASELINE_MANIFEST.json](../governance/BASELINE_MANIFEST.json) 等已落盘基线文件零触碰。
3. **编码前门禁**：待 `Grok` 对本文档完成独立复核通过后，首批五项核心契约与本批 ADR-08 七项增量契约共同构成完整的 Phase 1 编码前置契约基线，方可按原子任务拆解进入 TDD 测试先行编码阶段（全部 `[需开发]` 条目在真实测试通过前维持未实现状态）。
