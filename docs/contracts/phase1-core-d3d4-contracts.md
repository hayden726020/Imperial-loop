# Phase 1 核心契约冻结规范（D3/D4 首批五项核心切片）

## 0. 文档控制、权威依据与冻结总表

| 属性 | 内容 |
| --- | --- |
| 文档路径 | `docs/contracts/phase1-core-d3d4-contracts.md` |
| 所属阶段与切片 | Phase 1 首批契约冻结（D3/D4 核心最小完整切片：五项基础契约） |
| 编制负责人 | 大白龙不是大肥龙（疑难工程师，D3/D4 核心研发） |
| 独立复核角色 | Grok（独立工程与安全审查） |
| 适用基线与迁移锚点 | 分支 `v2.2-migration`，基线 Commit `c121297d654e46410a8cf1edc229e01101989414` |
| 上位权威依据 | [BASELINE_MANIFEST.json](../governance/BASELINE_MANIFEST.json)、[V3.1 自主研发总授权](../governance/V3.1_AUTONOMY_MANDATE.md)（§2 / §8 / §9.1 / §9.3）、[Phase 1 契约准备表](../plans/phase0-phase1-contract-prep.md)、[ADR-08_FINAL](../adr/ADR-08_FINAL.md)、[ADR-09_FINAL](../adr/ADR-09_FINAL.md)、[Phase 0 执行器能力矩阵](../../evidence/phase0/capability-matrix.md)、[V2.2 需求覆盖矩阵](../standards/v2.2-coverage-matrix.md) |
| 关联 CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-006、CORE-014、CORE-015、CORE-016、CORE-020 |
| 当前实现状态声明 | 本文档为 Phase 1 编码前契约冻结交付物。凡标记 `[需开发]` 的对象、数据表、增量列、服务层方法、状态机与错误码均**尚未编码实现**，严禁表述为已实现；既有控制面代码与 Phase 0 探针按实际证据分别标记 `[实测]` 或 `[文档依据·未实测]` |

### 0.1 分项依赖顺序与治理纪律

本批严格遵循外键拓扑与状态机依赖自底向上冻结，不扩围、不调序：

1. **第 1 节（① 对象身份契约）**：定义 `Compute Node`、`Node Daemon`、`Agent Profile`、`Agent Instance`、`Session` 五类对象主键、外键关联、守护进程换代隔离、失联保护与重建规则，提供后续四节的主体身份根。
2. **第 2 节（② RBAC 与 `Task Mandate` 契约）**：基于第 1 节主体身份，冻结人类授权者权限、项目 RBAC、`Agent Profile` 允许集与 `Task Mandate` 四层确定性交集、父子单调收敛、撤销即时阻断与恢复重验规则。
3. **第 3 节（③ 多维原子预算契约）**：基于第 1 节节点/实例占槽与第 2 节 Mandate 预算封顶，冻结并发槽位、调用次数、可强制保守上界、精确 Token/金额、单事务多维原子预留、父子继承归集、幂等结算与释放、未知消耗保守占用及恢复对账九大机制。
4. **第 4 节（④ `Task` 生命周期 + `Agent` 生命周期契约）**：基于第 1–3 节的身份、Mandate 与预留状态机，联动冻结任务暂停/恢复、取消三态、修订失效写回围栏、异常退出接力，以及 `Agent Instance` 九态机与四层对象寿命解耦。
5. **第 5 节（⑤ 兼容迁移契约）**：收口第 1–4 节的数据落库演进，冻结 `001`–`013` 迁移零改动、`014+` 纯追加、旧 ID/FK 保留、运行中旧租约隔离、旧接口兼容与基于 `sqlite3.backup()` 的强制备份恢复校验。

### 0.2 本轮「冻结」与「非冻结（待验证 / 暂不可行 / 后续切片）」边界总表

| 类别 | 具体事项 | 本轮处置状态 | 证据等级与边界说明 |
| --- | --- | --- | --- |
| 本批核心契约 ① | `Node / Daemon / Profile / Instance / Session` 五层身份、关联、换代隔离、失联保护与重建 | **本轮冻结** | 既有 `Worker` / `WorkerInstance` 基础为 `[实测]`；新增 `AgentProfile` / `AgentInstance` / `Session` 表结构、接口与状态机为 `[需开发]` |
| 本批核心契约 ② | 四层交集鉴权、`Task Mandate` 生命周期、父子单调收敛、执行点鉴权、撤销即时阻断与恢复重验 | **本轮冻结** | 既有 `AgentIdentity` / `ProjectMembership` / 未注册动作默认拒绝为 `[实测]`；`TaskMandate` 模型、四层交集引擎与执行点鉴权为 `[需开发]` |
| 本批核心契约 ③ | `Budget Engine` 九项机制（槽位、次数、可强制上界准入、精确计量分级、多维原子预留、父子归集、幂等结算/释放、未知保守占用、恢复对账） | **本轮冻结** | 保留旧 `org_governance` 配额评估原语义 `[实测]`；独立 `Budget Engine` 表结构与事务方法为 `[需开发]` |
| 本批核心契约 ④ | `Task` 暂停/取消三态/修订失效/重启接力 + `Agent Instance` 九态生命周期与寿命解耦 | **本轮冻结** | 既有 `Task` / `TaskRevision` / `ExecutionLease` / `LeaseHandoff` 为 `[实测]`；暂停、取消三态与 `AgentInstance` 生命周期服务为 `[需开发]` |
| 本批核心契约 ⑤ | `001`–`013` 零改动、`014+` 追加顺序、旧 ID/FK 与客户端兼容、运行中旧租约门禁、`backup()` 升级恢复流程 | **本轮冻结** | Phase 0 临时库备份恢复与 `executescript()` 失败残留行为为 `[实测]`；`014+` 迁移脚本与带备份迁移器为 `[需开发]` |
| 执行器通道能力边界 A | Codex CLI `0.171.0-alpha.13.2` 配置面显式输出 Token 硬上界 | **非冻结（通道限制）** | 该版本 CLI 配置面不存在显式输出 Token 硬上界 `[暂不可行]`（三次 `--strict-config` 探针拒绝 EXIT=1 `[实测]`；官方 `config-reference` 全键表无此键且 `config-schema.json` 未完成二次核对 `[文档依据·未实测]`；外层超时/进程级终止或网关控制属另法 `[需开发]`）。本轮仅冻结 Harness 侧在缺少可强制上界时的确定性拒派规则 `[需开发]` |
| 执行器通道能力边界 B | Codex CLI 持续多调用稳定性、单机完整轮转、上下文内容保留、`fork`、Codex 侧取消与进程树终止 | **非冻结（待实测收敛）** | 单次真实调用与 `resume --last` 精确用量为 `[实测]`；其余各项保持 `[待验证]`，见 [capability-matrix.md](../../evidence/phase0/capability-matrix.md) |
| 执行器通道能力边界 C | OpenCode `2.4.1` 预算真实强制生效、成功模型调用原生 Token 用量、含内容 ACP 会话轮转 | **非冻结（待实测收敛）** | 容器内配置解析与原生 `session/cancel` 返回 `-32601`、`taskkill /T /F` 杀净 5 PID 为 `[实测]`；`agent.steps` / `options.maxTokens` 透传口径为 `[文档依据·未实测]`；真实强制生效与成功调用用量保持 `[待验证]` |
| 执行器通道能力边界 D | Claude Code `2.1.332` 实际调用、账号/费用授权、实际用量与停止行为 | **非冻结（待实测收敛）** | 版本与帮助入口退出 0 为 `[实测]`；预算旗标（`--max-budget-usd`、`--max-turns`、`--task-budget`）审查口径为 `[文档依据·未实测]`；实际调用与限制生效保持 `[待验证]` |
| 执行器通道能力边界 E | 全通道真实计费金额在线回传 | **非冻结（待实测收敛）** | 当前无任一通道取得真实计费金额记录 `[实测]`；在线金额回传与对账保持 `[待验证]`。本轮仅冻结金额微单位字段契约与无回执时禁止记零冒充实测的规则 `[需开发]` |
| 上下文数值参数 | 各难度档位上下文窗口容量及自动轮转水位具体数值参数 | **非冻结（留 Phase 4）** | 本轮严禁拍板预设具体上下文容量或百分比阈值，统一留待 Phase 4 结合 Memory Engine 与真实执行器实测收敛后冻结 `[待验证]` |
| 环境与跨机边界 | 运行态 SQLite 并发热备、跨机多设备会话连通、`TD-P0-GIT-001` 机理层与容器内干净 `git init` / `worktree add` 根治、外部分支保护正式验收 | **非冻结（受阻/后移）** | 运行态并发热备 `[待验证]`；多设备会话因缺第二台授权设备 `[暂不可行]`；宿主预写 `.git\HEAD` 权宜提交链 `[实测]` 而干净 `git init` 根治与 `refs` 层机理 `[待验证]`；外部分支保护正式配置与正负向验收按 [ADR-09_FINAL](../adr/ADR-09_FINAL.md) 后移至 Phase 6（`DEFERRED_TO_PHASE_6`）`[文档依据·未实测]` |
| ADR-08 七项增量 | T 停止准入、P 三档与公平性、D/M/R 正交、人类归属分离、无主任务策略、5 类外部可替换边界、核心共享事务与失效阻断 | **非冻结（留下一批切片）** | 已由 [ADR-08_FINAL](../adr/ADR-08_FINAL.md) 签发批准 `[文档依据·未实测]`，按总管派单留待 Phase 1 下一批契约切片专门落盘冻结；本批五项设计不引入与之冲突的反向锁死 |

---

## 1. ① 对象身份契约（`Compute Node` / `Node Daemon` / `Agent Profile` / `Agent Instance` / `Session`）

- **关联 CORE**：CORE-004、CORE-005、CORE-001（支撑 CORE-015、CORE-016）。
- **核心目标**：消除旧控制面将“节点守护进程”与“Agent 运行实例”混同的结构耦合，严格区分物理/逻辑设备、守护进程启动代际、职责能力模板、动态运行实例与可轮转上下文会话五类对象身份、外键关系、失联保护与受控重建语义 `[需开发]`。

### 1.1 对象主键、核心字段与外键不变量

#### 1.1.1 五层对象模型汇总

| 对象层级 | 物理表名 | 主键与前缀 | 状态标签 | 核心职责与唯一性/外键不变量 |
| --- | --- | --- | --- | --- |
| `Compute Node` | `workers` | `id`（`WRK-*`） | `[实测]`（复用） | 代表单台计算设备身份；`UNIQUE(name)`；`owner_actor_id -> agent_identities.id`；`resource_limits_json` 强制包含 `cpu_percent`、`memory_mb`、`disk_mb`、`slots`（整数物理槽上限） |
| `Node Daemon` | `worker_instances` | `instance_id`（`INS-*`） | `[实测]`（复用） | 代表 `Compute Node` 上单次启动的守护进程代际；`worker_id -> workers.id ON DELETE CASCADE`；`UNIQUE(worker_id, boot_id)`；同一 `worker_id` 任一时刻至多 1 个活跃守护进程代际，新 `boot_id` 注册自动将旧代际置 `offline` |
| `Agent Profile` | `agent_profiles` | `id`（`PRF-*`） | `[需开发]` | 代表项目内可复用的逻辑职责与能力上界模板，**不等于常驻运行实例**；`project_id -> projects.id ON DELETE RESTRICT`；`UNIQUE(project_id, profile_key)`；可选绑定 `agent_identity_id` 与 `roster_id` |
| `Agent Instance` | `agent_instances` | `id`（`AIN-*`） | `[需开发]` | 代表绑定在具体 `(node_id, daemon_instance_id)` 上的动态 Agent 运行实例；支持同节点同守护进程下多实例并发共存；**严禁用 `boot_id` 或 `worker_instances.instance_id` 充当 `Agent Instance` ID** |
| `Session` | `agent_sessions` | `id`（`SES-*`） | `[需开发]` | 代表从属于单个 `Agent Instance` 的单段执行上下文会话；`agent_instance_id -> agent_instances.id ON DELETE RESTRICT`；`UNIQUE(agent_instance_id, seq_no)`；同一 `Agent Instance` 至多 1 个 `status = 'active'` 会话 |

#### 1.1.2 新增表字段与约束定义（`[需开发]`）

1. **`agent_profiles` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `PRF-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `profile_key TEXT NOT NULL`（`CHECK (length(trim(profile_key)) BETWEEN 2 AND 64)`，`UNIQUE(project_id, profile_key)`）
   - `display_name TEXT NOT NULL`（`CHECK (length(trim(display_name)) BETWEEN 1 AND 100)`）
   - `role_kind TEXT NOT NULL`（允许集合：`planner`、`coder`、`reviewer`、`tester`、`patrol`、`router`、`custom`；不绑定固定 T1–T4 准入列，避免与 ADR-08 冲突）
   - `agent_identity_id TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT`（可选关联服务认证主体）
   - `roster_id TEXT REFERENCES org_agent_rosters(id) ON DELETE RESTRICT`（可选只读关联既有组织花名册）
   - `allowed_actions_json TEXT NOT NULL DEFAULT '[]'`（合法动作键集合）
   - `allowed_tools_json TEXT NOT NULL DEFAULT '[]'`（合法工具标识集合）
   - `allowed_executors_json TEXT NOT NULL DEFAULT '[]'`（合法执行器类型集合，如 `codex_cli`、`opencode_acp`、`claude_code`、`local_deterministic`）
   - `allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]'`（合法仓库相对路径前缀集合）
   - `max_concurrent_instances INTEGER NOT NULL DEFAULT 1 CHECK (max_concurrent_instances >= 1)`
   - `status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled', 'archived'))`
   - `created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `created_at TEXT NOT NULL`、`updated_at TEXT NOT NULL`
   - `version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`

2. **`agent_instances` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `AIN-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT`
   - `node_id TEXT NOT NULL REFERENCES workers(id) ON DELETE RESTRICT`
   - `daemon_instance_id TEXT NOT NULL REFERENCES worker_instances(instance_id) ON DELETE RESTRICT`
   - `parent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT`（根实例为 `NULL`，`CHECK (parent_instance_id IS NULL OR parent_instance_id != id)`）
   - `bound_task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT`
   - `bound_mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT`
   - `current_session_id TEXT`（指向当前活跃 `agent_sessions.id`，由服务层同事务维护）
   - `lifecycle_status TEXT NOT NULL DEFAULT 'created' CHECK (lifecycle_status IN ('created', 'starting', 'running', 'idle', 'paused', 'resuming', 'stopped', 'failed', 'recycled'))`
   - `stop_reason TEXT`
   - `started_at TEXT`、`last_active_at TEXT`、`ended_at TEXT`
   - `created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `created_at TEXT NOT NULL`、`updated_at TEXT NOT NULL`
   - `version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`
   - 索引：`idx_agent_instances_daemon(daemon_instance_id, lifecycle_status)`、`idx_agent_instances_profile(profile_id, lifecycle_status)`、`idx_agent_instances_task(bound_task_id, lifecycle_status)`。

3. **`agent_sessions` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `SES-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `agent_instance_id TEXT NOT NULL REFERENCES agent_instances(id) ON DELETE RESTRICT`
   - `profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT`
   - `task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT`
   - `mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT`
   - `seq_no INTEGER NOT NULL CHECK (seq_no >= 1)`（`UNIQUE(agent_instance_id, seq_no)`）
   - `previous_session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT`（`CHECK (previous_session_id IS NULL OR previous_session_id != id)`）
   - `executor_kind TEXT NOT NULL`
   - `external_thread_ref TEXT`（记录外部 CLI 线程/会话标识，如 Codex `thread_id` 或 OpenCode `sessionId`，仅作外部映射，不替代 `SES-*` 主键）
   - `status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'rotated', 'closed', 'failed', 'aborted'))`
   - `handoff_ref TEXT`
   - `evidence_summary_json TEXT NOT NULL DEFAULT '{}'`
   - `opened_at TEXT NOT NULL`、`closed_at TEXT`、`close_reason TEXT`
   - `version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)`
   - 部分唯一索引：`CREATE UNIQUE INDEX uq_active_session_per_agent_instance ON agent_sessions(agent_instance_id) WHERE status = 'active'`。

4. **既有 `execution_leases` 同节点多实例索引演进不变量 `[需开发]`**：
   - 既有 [003_worker_leases_v02.sql](../../migrations/003_worker_leases_v02.sql) 中 `uq_active_lease_per_instance` 建立在 `execution_leases(worker_instance_id) WHERE status = 'active'` 上 `[实测]`。由于 `worker_instance_id` 为 `Node Daemon`（每节点单活跃代际），若保持原索引将阻断同节点多 `Agent Instance` 并发持租。
   - 在不修改 `003` 原文件的前提下，`014+` 追加迁移为 `execution_leases` 与 `execution_attempts` 新增可空列 `agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT` 与 `session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT`，执行 `DROP INDEX IF EXISTS uq_active_lease_per_instance`，并新建两条正交部分唯一索引 `[需开发]`：
     - `uq_active_lease_per_legacy_daemon ON execution_leases(worker_instance_id) WHERE status = 'active' AND agent_instance_id IS NULL`（100% 保持旧接口单守护进程租约互斥语义）；
     - `uq_active_lease_per_agent_instance ON execution_leases(agent_instance_id) WHERE status = 'active' AND agent_instance_id IS NOT NULL`（保证单个 `Agent Instance` 同时至多持 1 条活跃租约，同时允许同一 `Node Daemon` 下多个 `Agent Instance` 按 `slots` 上限并发持租）。

### 1.2 服务层方法签名与输入输出语义（`[需开发]`）

```python
def create_agent_profile(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    profile_key: str,
    display_name: str,
    role_kind: str,
    allowed_actions: list[str],
    allowed_tools: list[str],
    allowed_executors: list[str],
    allowed_path_prefixes: list[str],
    max_concurrent_instances: int = 1,
    agent_identity_id: str | None = None,
    roster_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """创建项目级 Agent Profile；返回 {"profile": dict}。幂等作用域: f"agent.profile.create:{project_id}"。"""

def spawn_agent_instance(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    profile_id: str,
    node_id: str,
    daemon_instance_id: str,
    parent_instance_id: str | None = None,
    bound_task_id: str | None = None,
    bound_mandate_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """在指定在线 (node_id, daemon_instance_id) 上创建动态 Agent Instance；校验守护进程未换代、物理槽余量及 Profile 并发上限；返回 {"agent_instance": dict}。"""

def open_agent_session(
    self,
    actor: ActorContext,
    agent_instance_id: str,
    *,
    executor_kind: str,
    task_id: str | None = None,
    mandate_id: str | None = None,
    external_thread_ref: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """为活跃 Agent Instance 开启首个 Session (seq_no=1)；若存在关联任务则强制校验有效 Task Mandate；返回 {"session": dict, "agent_instance": dict}。"""

def rotate_agent_session(
    self,
    actor: ActorContext,
    agent_instance_id: str,
    *,
    expected_session_id: str,
    close_reason: str,
    handoff_ref: str | None = None,
    evidence_summary: dict | None = None,
    executor_kind: str | None = None,
    external_thread_ref: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """同事务将 expected_session_id 置为 rotated，创建 seq_no+1 且 previous_session_id=expected_session_id 的新 active Session；保持 Agent Instance ID、bound_task_id 与 bound_mandate_id 不断链并重验 Mandate；返回 {"previous_session": dict, "new_session": dict, "agent_instance": dict}。"""

def rebuild_agent_instance_on_daemon(
    self,
    actor: ActorContext,
    old_agent_instance_id: str,
    *,
    target_node_id: str,
    target_daemon_instance_id: str,
    executor_kind: str,
    handoff_ref: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """在旧 Daemon 失联或换代后，将旧 Agent Instance 收口为 failed/recycled 并在新在线 Daemon 上创建新 Agent Instance 与首条继承证据引用的新 Session，强制重验 Mandate 与预算余量；返回 {"old_instance": dict, "new_instance": dict, "session": dict}。"""
```

### 1.3 确定性拒绝错误码

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `instance_superseded` | 409 | `[实测]`（扩展覆盖） | 被新 `boot_id` 取代的旧 `Node Daemon` 尝试发起心跳、派生 `Agent Instance`、开启/轮转 `Session`、续租或结果写回 |
| `worker_offline` | 409 | `[实测]`（复用） | 目标 `Compute Node` 或 `Node Daemon` 处于 `offline` / `revoked` 或心跳超时失联 |
| `resource_slot_exceeded` | 409 | `[实测]`（扩展覆盖） | 同节点活跃租约或运行态 `Agent Instance` 已达 `min(workers.slots, worker_instances.slots)` 物理槽硬上限 |
| `profile_disabled` | 409 | `[需开发]` | 目标 `Agent Profile` 状态为 `disabled` 或 `archived` 时请求派生实例或开启新会话 |
| `profile_concurrency_exceeded` | 409 | `[需开发]` | 同一 `profile_id` 处于非终态（`starting / running / idle / paused / resuming`）的活跃 `Agent Instance` 数已达 `max_concurrent_instances` |
| `invalid_daemon_binding` | 422 | `[需开发]` | `daemon_instance_id` 不属于 `node_id`，或调用方将 `boot_id` / `worker_instances.instance_id` 伪造填入 `agent_instance_id` |
| `active_session_conflict` | 409 | `[需开发]` | 目标 `Agent Instance` 已有 `status = 'active'` 的会话时重复调用 `open_agent_session`（非幂等重放） |
| `stale_session` | 409 | `[需开发]` | `rotate_agent_session` 传入的 `expected_session_id` 非当前活跃会话，或旧已轮转会话尝试继续写回执行事实 |
| `agent_instance_not_active` | 409 | `[需开发]` | 对已处于 `stopped` / `failed` / `recycled` 的 `Agent Instance` 请求开启或轮转会话 |

### 1.4 同事务边界

1. **`Node Daemon` 换代事务（扩展 [service.py](../../control_plane/service.py) `register_worker_instance` `[需开发]`）**：在同一 `session.begin()` 内锁定 `workers` 行 → 将该 `worker_id` 下全部旧活跃 `worker_instances` 置 `offline` → 撤销其名下全部活跃 `execution_leases`（`reason="new_boot"`）→ 将绑定旧 `daemon_instance_id` 的全部活跃 `agent_instances` 置 `failed`（`stop_reason="daemon_new_boot"`）并将其活跃 `agent_sessions` 置 `aborted`（`close_reason="daemon_new_boot"`）→ 插入新 `worker_instances` 行 → 写入 `audit_events`。
2. **`Session` 轮转事务 `[需开发]`**：在同一 `session.begin()` 内锁定 `agent_instances` 行（校验 `version` 与活跃态）→ 重验关联 `Task Mandate` 仍为 `active` 且未过期 → 将原 `agent_sessions` 行更新为 `status='rotated'` → 插入 `seq_no = old.seq_no + 1`、`previous_session_id = old.id` 的新 `active` 行 → 更新 `agent_instances.current_session_id` 与 `version + 1` → 同步更新关联活跃 `execution_leases.session_id`（若存在）→ 写入 `task_events` 与 `audit_events`。任一步失败整笔回滚，绝不出现“零活跃会话”或“双活跃会话”中间态。

### 1.5 既有资产复用与不触碰边界

- **直接复用**：[models.py](../../control_plane/models.py) 中 `Worker`、`WorkerInstance`、`WorkerHeartbeat`、`AgentIdentity`、`OrgAgentRoster`；[service.py](../../control_plane/service.py) 中 `create_worker`、`register_worker_instance`、`heartbeat_instance`、`_assert_not_superseded`、`_effective_limits` `[实测]`。
- **严禁触碰**：不重命名 `workers` 或 `worker_instances` 表及既有列名；不删除 `worker_instances` 的 `UNIQUE(worker_id, boot_id)`；不要求旧 Stage 1–7 测试在调用 `acquire_lease` 时必传 `agent_instance_id`（旧路径 `agent_instance_id=None` 完整保留）。

### 1.6 正负向验收矩阵（第 ① 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-ID-POS-01 | 正向 | 在 `slots=2` 的同一 `WRK-1` + 在线 `INS-1`（`boot-1`）上，从 `max_concurrent_instances=2` 的 `PRF-1` 连续 `spawn_agent_instance` 派生 `AIN-1`、`AIN-2`，分别开启 `SES-1`、`SES-2` 并为 `TASK-1`、`TASK-2` 并发 `acquire_lease` | 两次派生与持租均返回成功；`AIN-1.id != AIN-2.id != INS-1.instance_id`；`execution_leases` 中同一 `worker_instance_id=INS-1` 下并存 2 条 `status='active'` 记录（分别绑定 `AIN-1` 与 `AIN-2`） | `[需开发]` |
| P1-ID-POS-02 | 正向 | 对运行中 `AIN-1`（绑定 `TASK-1`、`MND-1`，当前 `SES-1` `seq_no=1`）调用 `rotate_agent_session` | 返回 `previous_session.status == 'rotated'`、`new_session.seq_no == 2`、`new_session.previous_session_id == SES-1.id`；`AIN-1.id`、`bound_task_id`、`bound_mandate_id` 保持不变，`AIN-1.current_session_id == new_session.id` | `[需开发]` |
| P1-ID-NEG-01 | 负向 | 同一 `WRK-1` 注册新守护进程代际 `INS-2`（`boot-2`）后，持旧 `INS-1`（`boot-1`）或挂靠在 `INS-1` 下的 `AIN-1` 尝试发起 `heartbeat_instance`、`rotate_agent_session`、`renew_lease` 或 `transition_attempt` | 全部确定性抛 `DomainError(code="instance_superseded", status_code=409)`（或对已撤租约抛 `lease_revoked` 409）；`INS-1.status == 'offline'`，`AIN-1.lifecycle_status == 'failed'`，`TASK-1` 无旧代际脏写入，`audit_events` 记录拒绝事件 | `[需开发]` |
| P1-ID-NEG-02 | 负向 | 在 `slots=2` 的 `WRK-1` 已占满 2 个活跃实例槽时，第 3 个实例 `AIN-3` 请求占槽持租；或在 `max_concurrent_instances=1` 的 `PRF-single` 下并发派生第 2 个活跃 `Agent Instance` | 前者确定性抛 `DomainError(code="resource_slot_exceeded", status_code=409)`；后者确定性抛 `DomainError(code="profile_concurrency_exceeded", status_code=409)`；数据库中活跃租约数严格 `<= 2`、该 Profile 活跃实例数严格 `<= 1` | `[需开发]` |
| P1-ID-NEG-03 | 负向 | 调用方将 `boot_id` 或 `INS-1` 直接传入 `agent_instance_id` 字段，或使用已置为 `rotated` 的旧 `SES-1` 再次调用 `rotate_agent_session` / 提交执行结果 | 非法身份绑定抛 `DomainError(code="invalid_daemon_binding", status_code=422)`（或 `not_found` 404）；旧会话操作抛 `DomainError(code="stale_session", status_code=409)`；`uq_active_session_per_agent_instance` 保证单实例活跃会话数恒 `<= 1` | `[需开发]` |

---

## 2. ② RBAC 与 `Task Mandate` 契约

- **关联 CORE**：CORE-003、CORE-015、CORE-020（支撑 CORE-004、CORE-016）。
- **核心目标**：冻结人类授权、项目成员角色、`Agent Profile` 与任务级 `Task Mandate` 的四层确定性权限交集模型，落实工具/动作执行点默认拒绝、子任务权限单调收敛、授权撤销即时阻断与恢复重验 `[需开发]`。

### 2.1 四层交集公式、对象主键与外键不变量

#### 2.1.1 确定性四层交集与无摄政规则（`[需开发]`）

对于目标项目 $p$、根人类授权人 $u$、绑定模板 $prf$ 与任务授权单 $m$，Harness 在派单准入、租约获取、Session 轮转、恢复续跑及**每一次受控动作/工具执行点**按以下确定性公式求交集：

$$\text{EffectivePerm}(u, p, prf, m) = \text{HumanActorCap}(u) \cap \text{ProjectMemberCap}(u, p) \cap \text{ProfileAllow}(prf, p) \cap \text{MandateScope}(m, p)$$

1. **第一层 `HumanActorCap(u)`**：根授权人 `human_grantor_id` 必须对应 `agent_identities.kind = 'human'` 且 `status = 'active'`；其全局 `actor_type` 决定可授予动作天花板（如 `tester` 仅具测试与验收提交权限，永不可签发代码修改、任务创建或合并授权）。
2. **第二层 `ProjectMemberCap(u, p)`**：基于 `project_memberships(project_id=p, actor_id=u)` 的 `PROJECT_ROLE_CAP` 映射（如全局 `developer` 在项目 $B$ 中被授予 `tester` 角色时，其在项目 $B$ 的有效上限收敛为 `tester` `[实测]`）。**跨项目与 `SUPREME` 收敛铁律**：保留旧人类 `SUPREME` 在项目治理/成员管理端点上的既有管理行为以兼容历史测试 `[实测]`；但在 **Agent Runtime 执行链路**中，任何 `Agent Instance` / `Worker` 均不得借 `SUPREME` 身份跨项目免 Mandate 运行，必须持有与目标 `project_id` 完全一致的有效 `Task Mandate`；任何普通成员或替补总管调度权均不构成摄政、不继承 `SUPREME` 专属审批权（M3 正式入 `main`、R3 正式发布、全局账号池与配额审批）。
3. **第三层 `ProfileAllow(prf, p)`**：`prf.project_id == p` 且 `prf.status == 'active'`，请求动作、工具、执行器与目标路径前缀必须分别命中 `agent_profiles` 的四项白名单。
4. **第四层 `MandateScope(m, p)`**：`m.project_id == p`、`m.task_id == task.id`、`m.revision_id == task.current_revision_id`、`m.status == 'active'` 且当前时间 `< m.expires_at`（若非空）；请求动作、工具、执行器、仓库内规范化相对路径前缀及风险等级必须全部落在 `m` 的允许集合内。
5. **父子派生单调收敛不变量（`Child Mandate ⊆ Parent Mandate`）**：
   - `child.project_id == parent.project_id` 且 `child.human_grantor_id == parent.human_grantor_id`；
   - `set(child.allowed_actions) <= set(parent.allowed_actions)`；
   - `set(child.allowed_tools) <= set(parent.allowed_tools)`；
   - `set(child.allowed_executors) <= set(parent.allowed_executors)`；
   - `child.allowed_path_prefixes` 中每一前缀必须是 `parent.allowed_path_prefixes` 中某合法前缀的同路径或子目录前缀（经 POSIX 规范化、剥离冗余斜杠并拒绝任何含 `..`、符号链接逃逸或盘符绝对路径的输入）；
   - `child.max_merge_risk <= parent.max_merge_risk`、`child.max_release_risk <= parent.max_release_risk`；
   - 若 `parent.expires_at` 非空，则 `child.expires_at` 必须非空且 `<= parent.expires_at`；
   - `child.budget_envelope` 各维度上限必须 `<=` 父任务预算信封当前可分配余量。

#### 2.1.2 新增表字段与外键定义（`[需开发]`）

1. **`task_mandates` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `MND-<hex>`）
   - `project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`
   - `task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT`
   - `revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT`
   - `parent_mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT`（`CHECK (parent_mandate_id IS NULL OR parent_mandate_id != id)`）
   - `root_mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT`
   - `granted_by_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `human_grantor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `target_profile_id TEXT REFERENCES agent_profiles(id) ON DELETE RESTRICT`
   - `allowed_actions_json TEXT NOT NULL`（非空 JSON 数组）
   - `allowed_tools_json TEXT NOT NULL DEFAULT '[]'`
   - `allowed_executors_json TEXT NOT NULL DEFAULT '[]'`
   - `allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]'`
   - `max_merge_risk TEXT NOT NULL DEFAULT 'M1' CHECK (max_merge_risk IN ('M0', 'M1', 'M2', 'M3'))`
   - `max_release_risk TEXT NOT NULL DEFAULT 'R0' CHECK (max_release_risk IN ('R0', 'R1', 'R2', 'R3'))`
   - `budget_envelope_json TEXT NOT NULL`（包含 `max_concurrent_slots`、`max_calls`、`max_total_tokens`、`max_cost_micros`）
   - `status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'expired', 'superseded', 'revoked'))`
   - `mandate_version INTEGER NOT NULL DEFAULT 1 CHECK (mandate_version >= 1)`
   - `expires_at TEXT`
   - `revoked_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT`
   - `revoked_at TEXT`、`revoke_reason TEXT`
   - `created_at TEXT NOT NULL`、`updated_at TEXT NOT NULL`
   - 部分唯一索引：`CREATE UNIQUE INDEX uq_active_root_mandate_per_task_rev ON task_mandates(task_id, revision_id) WHERE parent_mandate_id IS NULL AND status = 'active'`。

2. **`mandate_events` 表（追加只读审计账本）`[需开发]`**：
   - `id TEXT PRIMARY KEY`（格式 `MNE-<hex>`）、`project_id`、`mandate_id`、`task_id`、`event_type`（`issued | derived | revoked | superseded | expired | auth_denied`）、`mandate_version`、`actor_id`、`payload_json`、`created_at`；
   - 配套 `BEFORE UPDATE` 与 `BEFORE DELETE` 触发器 `RAISE(ABORT, 'mandate_events is append-only')`。

### 2.2 服务层方法签名与输入输出语义（`[需开发]`）

```python
def issue_task_mandate(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    revision_id: str,
    target_profile_id: str | None = None,
    allowed_actions: list[str],
    allowed_tools: list[str],
    allowed_executors: list[str],
    allowed_path_prefixes: list[str],
    budget_envelope: dict,
    max_merge_risk: str = "M1",
    max_release_risk: str = "R0",
    expires_at: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """由项目内有权人类成员签发根 Task Mandate；校验签署人自身在 project_id 的有效权限包含全部 allowed_actions 及对应风险上限；返回 {"mandate": dict}。"""

def derive_child_mandate(
    self,
    actor: ActorContext,
    parent_mandate_id: str,
    *,
    child_task_id: str,
    child_revision_id: str,
    target_profile_id: str,
    allowed_actions: list[str],
    allowed_tools: list[str],
    allowed_executors: list[str],
    allowed_path_prefixes: list[str],
    budget_envelope: dict,
    max_merge_risk: str | None = None,
    max_release_risk: str | None = None,
    expires_at: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """从 active 父 Mandate 派生子 Mandate；强制执行同项目与全维度单调收敛校验 (Child <= Parent)；返回 {"mandate": dict}。"""

def revoke_task_mandate(
    self,
    actor: ActorContext,
    mandate_id: str,
    *,
    expected_mandate_version: int,
    reason: str,
    idempotency_key: str | None,
) -> dict:
    """原子撤销指定 Mandate 及其全部下属活跃子孙 Mandate，递增 mandate_version，并同事务回收关联活跃 ExecutionLease；返回 {"mandate": dict, "cascaded_mandate_ids": list[str], "revoked_lease_ids": list[str]}。"""

def authorize_execution_point(
    self,
    actor: ActorContext,
    *,
    mandate_id: str | None,
    expected_mandate_version: int | None,
    agent_instance_id: str,
    session_id: str,
    project_id: str,
    action: str,
    tool_name: str | None = None,
    target_path: str | None = None,
    executor_kind: str | None = None,
) -> dict:
    """每次工具/命令/执行器调用前的强制执行点鉴权入口；实时重算四层交集并重验根人类成员资格与 Mandate 状态；成功返回 {"authorized": True, "mandate_version": int, "effective_scope": dict}，失败写拒绝审计并抛确定性 DomainError。"""
```

### 2.3 确定性拒绝错误码

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `unauthorized` | 401 | `[实测]`（复用） | 缺失或无效认证 Token |
| `forbidden` | 403 | `[实测]`（复用） | 未注册动作键、人类全局角色不匹配或非项目成员访问控制面端点 |
| `mandate_required` | 403 | `[需开发]` | Runtime 执行、工具调用、开启任务会话或故障恢复续跑未携带 `mandate_id` |
| `cross_project_mandate_denied` | 403 | `[需开发]` | `project_id` 在 Actor 项目成员关系、`AgentProfile`、`Task`、`TaskMandate` 间任一不一致，或企图跨项目复用 Mandate |
| `mandate_escalation_denied` | 403 | `[需开发]` | 人类签署人试图授予超出其自身 `HumanActorCap ∩ ProjectMemberCap` 的动作/风险权限，或子 Mandate 任一维度超出父 Mandate（含 `..` 路径逃逸） |
| `mandate_revoked` | 403 | `[需开发]` | 目标 Mandate（或其祖先链任一 Mandate，或根人类成员资格被移除）已处于 `revoked` 状态 |
| `mandate_expired` | 403 | `[需开发]` | 当前 UTC 时间 `>= mandate.expires_at` 或状态为 `expired` |
| `mandate_superseded` | 409 | `[需开发]` | `mandate.revision_id != task.current_revision_id`、状态为 `superseded`，或 `expected_mandate_version != mandate.mandate_version` |
| `mandate_scope_exceeded` | 403 | `[需开发]` | 请求的 `action`、`tool_name`、`executor_kind` 或规范化后的 `target_path` 不在四层交集有效集合内 |

### 2.4 同事务边界

1. **撤销级联阻断事务 `[需开发]`**：`revoke_task_mandate` 在单个 `session.begin()` 事务中：按主键锁序锁定目标 `task_mandates` 及其全部活跃子孙行 → 校验乐观锁 `expected_mandate_version` → 将目标及子孙全部置 `status = 'revoked'`、`mandate_version + 1` → 调用 `_reclaim_lease` 撤销所有绑定上述 `mandate_id` 的活跃 `execution_leases`（`reason="mandate_revoked"`）→ 将关联已预留未发出的预算释放、已发出的预算转收尾待核 → 写入 `mandate_events`、`task_events` 与 `audit_events`。
2. **拒绝审计独立持久化边界（沿用 [service.py](../../control_plane/service.py) `_deny` / `_record_rejection` `[实测]`，扩展 `mandate_events` `[需开发]`）**：当 `authorize_execution_point`、`issue_task_mandate` 或 `derive_child_mandate` 鉴权拒绝时，业务写事务回滚零副作用，同时通过独立短事务确保 `audit_events`（`action="auth.forbidden"` 或 `"mandate.auth.denied"`）与 `mandate_events` 100% 落盘不丢失。

### 2.5 既有资产复用与不触碰边界

- **直接复用**：`AgentIdentity`、`ProjectMembership`、`ACTION_ROLES`（含未注册动作键默认拒绝）、`PROJECT_ROLE_CAP`、`_authorize`、`_authorize_transition`、`audit_events` `[实测]`。
- **严禁触碰**：不改动既有 Stage 1–7 控制面测试中人类 `developer` / `tester` / `supreme_governor` 的既有端点返回码（如 `test_stage1_checks` 中 `tester` 创建任务返回 `forbidden` 403、越项目读取返回 `forbidden` 403）。

### 2.6 正负向验收矩阵（第 ② 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-RBAC-POS-01 | 正向 | 项目 `PRJ-A` 的 `developer` 为 `TASK-1`（`REV-1`）签发根 `MND-1`（允许工具 `["read_file", "edit_file"]`、路径前缀 `["control_plane/"]`），派生收敛子 `MND-child`（仅允许 `["read_file"]`、路径前缀 `["control_plane/adapters/"]`），由匹配 `PRF-1` 的 `AIN-1` 调用 `authorize_execution_point(target_path="control_plane/adapters/base.py", tool_name="read_file")` | 签发、派生与执行点鉴权均成功；返回 `authorized == True`，`effective_scope.tools == ["read_file"]` | `[需开发]` |
| P1-RBAC-NEG-01 | 负向 | **越项目访问拒绝**：持项目 `PRJ-A` 有效 `MND-1` 的 `AIN-1` 请求对项目 `PRJ-B` 的任务或资源执行 `authorize_execution_point` / `acquire_lease`，或仅具 `PRJ-A` 成员资格的 `developer` 为 `PRJ-B` 任务签发 Mandate | 分别确定性抛 `DomainError(code="cross_project_mandate_denied", status_code=403)` 与 `DomainError(code="forbidden", status_code=403)`；`PRJ-B` 零业务写入，`audit_events` 新增拒绝审计记录 | `[需开发]` |
| P1-RBAC-NEG-02 | 负向 | **无有效 Mandate 拒绝**：`AIN-1` 在 `mandate_id=None`、或传入已过期 `MND-exp` 时调用 `open_agent_session`（绑定任务）或 `authorize_execution_point` | `mandate_id=None` 确定性抛 `DomainError(code="mandate_required", status_code=403)`；已过期抛 `DomainError(code="mandate_expired", status_code=403)` | `[需开发]` |
| P1-RBAC-NEG-03 | 负向 | **子任务扩大权限与路径穿越拒绝**：从仅允许 `["read_file"]` 及路径 `["control_plane/"]` 的父 `MND-1` 调用 `derive_child_mandate` 请求新增 `"run_command"`，或传入路径 `["control_plane/../migrations/"]`；或由项目角色为 `tester` 的成员尝试签发包含 `"task.update"` / `max_merge_risk="M3"` 的根 Mandate | 全部确定性抛 `DomainError(code="mandate_escalation_denied", status_code=403)`；`task_mandates` 无违规子记录落盘 | `[需开发]` |
| P1-RBAC-NEG-04 | 负向 | **授权撤销后继续执行与自动恢复均被拒绝**：`AIN-1` 持 `MND-1`（`mandate_version=1`）与活跃租约 `LSE-1` 运行中，人类调用 `revoke_task_mandate(MND-1)`；随后 `AIN-1` 尝试 ① 调工具 `authorize_execution_point`、② 提交结果 `transition_attempt`、③ 失联恢复 `rebuild_agent_instance_on_daemon` / `resume_task` | `revoke_task_mandate` 同事务将 `MND-1.status` 置 `'revoked'`（`mandate_version == 2`）且 `LSE-1.status == 'revoked'`；后续动作 ① 与 ③ 确定性抛 `DomainError(code="mandate_revoked", status_code=403)`，动作 ② 抛 `DomainError(code="lease_revoked", status_code=409)`（或 `mandate_revoked` 403）；任务无法自行恢复执行 | `[需开发]` |

---

## 3. ③ 多维原子预算契约（`Budget Engine` 九项核心机制）

- **关联 CORE**：CORE-014、CORE-020、CORE-006（支撑 CORE-001、CORE-015）。
- **核心目标**：在不改动既有 `org_governance` 静态配额评估行为的前提下，建立支持并发槽位、调用次数、可强制保守上界、精确 Token/金额、单事务多维原子预留、父子继承归集、幂等结算释放、未知消耗保守占用及恢复对账的独立强制 `Budget Engine` `[需开发]`。

### 3.1 九项机制语义、对象主键与外键不变量

#### 3.1.1 九项核心机制冻结规范（`[需开发]`）

1. **并发槽位（Concurrent Slots）**：每次执行预留同时占用三级并发槽——节点物理槽（`min(workers.slots, worker_instances.slots)`）、预算池并发槽（`budget_pools.max_concurrent_slots`）与根任务预算信封并发槽（`task_budget_envelopes.max_concurrent_slots`）。预留行以 `active_slot_held INTEGER NOT NULL CHECK (active_slot_held IN (0, 1))` 独立追踪槽位占用。
2. **调用次数（Call Count）**：每次外部 CLI/API 调用前必须预留 `reserved_calls >= 1`（整数）；任何重试、Session 轮转后续调均独立计次，**严禁将调用次数重命名或换算冒充精确 Token 计量**。
3. **可验证保守用量上界（Enforceable Conservative Upper Bound）**：预留请求必须声明 `bound_tokens >= 0`、`bound_cost_micros >= 0` 与 `bound_enforcement_mode IN ('native_hard_cap', 'gateway_hard_cap', 'deterministic_local', 'unenforceable')`。当关联预算池或任务信封启用了 Token 或金额硬上限（`enforce_token_cap = 1` 或 `enforce_cost_cap = 1`），若目标执行器通道的 `bound_enforcement_mode == 'unenforceable'`（例如当前 Codex CLI `0.171.0-alpha.13.2` 无显式输出 Token 硬上界配置面 `[暂不可行]`，或 OpenCode / Claude Code 预算硬限制尚未经真实调用闭环验证 `[待验证]` 且未挂载确定性网关/外层硬截断器），`reserve_budget` **必须在发起任何外部调用前确定性拒绝派发**（错误码 `budget_bound_unenforceable`，HTTP 409）。
4. **精确 Token 或金额（Exact Token / Cost Metering）**：结算计量强制标注 `usage_kind IN ('pending', 'actual', 'estimated', 'unknown')`，金额统一采用整数微单位 `cost_micros`（$10^{-6}$ 货币单位，严禁使用浮点数存储金额）：
   - `actual`：仅接受执行器机器事件流可验证精确字段（如 Codex `turn.completed` 返回的 `input_tokens`、`cached_input_tokens`、`cache_write_input_tokens`、`output_tokens`、`reasoning_output_tokens`，总消耗计为各有效计费分量之和 `[实测]`）或真实计费账单回执；
   - `estimated`：仅用于保守高估扣减，严禁写入 `actual_tokens` / `actual_cost_micros` 冒充精确值；
   - `unknown`：调用已发出但无精确回执（如当前 OpenCode 429 失败无用量、全通道当前无真实金额回执 `[实测]` / `[待验证]`）；若池启用了金额上限但通道无金额回执，结算时金额维度不得记 `0` 释放，必须维持保守上界占用或仅对已验证维度结算。
5. **多维原子预留（Multi-Dimensional Atomic Reservation）**：`reserve_budget` 在单事务内对 `budget_pools` 与根/子 `task_budget_envelopes` 同时检查四维不等式（对任一启用上限的维度 $d \in \{\text{slots}, \text{calls}, \text{tokens}, \text{cost\_micros}\}$）：
   $$\text{settled}_d + \text{reserved}_d + \text{conservative\_held}_d + \Delta_d \le \text{limit}_d$$
   并发槽维度满足 $\text{active\_slots\_held} + \Delta_{\text{slots}} \le \text{max\_concurrent\_slots}$。四维同成同败；任一维度超限则整笔事务回滚并抛 `budget_exceeded`（或 `parent_budget_exceeded`），零残留扣减。
6. **父子预算继承与归集（Parent-Child Rollup Without Double Counting）**：
   - 根任务建立根信封 `root_envelope`（`parent_envelope_id IS NULL, root_envelope_id = id`），绑定项目 `pool_id`；
   - 子任务通过 `allocate_task_budget_envelope` 从父信封划拨子信封上限 `child.max_*`，满足同父信封下所有非取消子信封配额或父自身直接预留之和不超过 `parent.max_*`；**划拨子信封本身不在 `budget_pools` 产生消耗扣费**；
   - 叶子任务执行 `reserve_budget` / `settle_budget_reservation` / `hold_unknown_usage` 时，单笔 `reservation_id` 在同一事务中沿 `child_envelope -> ... -> root_envelope` 逐层更新信封级聚合计数，且**在顶层 `budget_pools` 仅归集扣减 1 次**，彻底杜绝父子向同一 `budget_pools` 重复计费，同时保证所有子孙消耗总和永不突破父信封与根信封硬上限。
7. **幂等结算与释放（Idempotent Settlement & Slot/Quota Decoupling）**：
   - 预留状态枚举：`reserved`、`settled`、`released`、`conservative_held`、`reconciled_settled`、`reconciled_released`。
   - 调用外部执行器前持久化标记 `dispatch_committed = 1`（`mark_reservation_dispatched`）。
   - `release_budget_reservation`：**仅允许在 `dispatch_committed == 0`**（调用确未发出）时将 `status` 置 `'released'`，归零 `active_slot_held` 并将全部预留的 `calls / tokens / cost_micros` 返还可用池；若 `dispatch_committed == 1` 调用此接口，确定性抛 `reservation_already_dispatched` (409)。
   - `settle_budget_reservation`：凭 `(reservation_id, settlement_idempotency_key)` 幂等执行；释放 `active_slot_held = 0`，将 `reserved_*` 转为 `settled_* = actual_*` 并退还 `max(0, reserved_* - actual_*)`；若真实消耗意外超过预留保守上界（`actual > reserved`），如实记账全部 `actual`、标记 `overrun_recorded = 1`，扣减池余量（下溢截断可用余量为 0，总已用如实保留超限值以阻断后续所有预留），绝不静默抹平真实超支。相同幂等键与相同回执重复提交直接返回首次结算快照，池计数器零变化。
8. **未知消耗保守占用（Unknown Usage Conservative Hold）**：当 `dispatch_committed == 1` 的调用因崩溃、超时、429 或手动取消终止而无法获得可验证 `actual` 用量时，调用 `hold_unknown_usage`：在确认关联执行进程树已终止（`process_terminated_verified == True`）后，**立即释放执行槽（`active_slot_held = 0`）以允许其他合规任务使用计算节点槽位**，但将该笔预留的 `calls / tokens / cost_micros` 全额转入 `conservative_held_*` 桶（`status = 'conservative_held'`），持续扣占预算池与任务信封额度；若进程尚未确认终止，则 `active_slot_held` 保持 `1` 连同槽位一并冻结。
9. **恢复及对账（Crash Recovery & Deterministic Reconciliation）**：
   - 控制面重启或周期巡检执行 `recover_dangling_reservations`：扫描关联租约已 `revoked / expired` 或守护进程已 `offline` 但仍处于 `reserved` 的记录——`dispatch_committed == 0` 者自动转 `released`；`dispatch_committed == 1` 者自动转 `conservative_held`（视守护进程存活状态释放或保留 `active_slot_held`）。
   - 仅 `reconcile_conservative_hold` 可凭非空可验证对账证据（`evidence_ref`、`evidence_sha256`、核定 `verified_tokens` / `verified_cost_micros`）将 `conservative_held` 转为 `reconciled_settled` 或 `reconciled_released`；缺失证据确定性抛 `reconciliation_evidence_required` (422)。

#### 3.1.2 新增表字段与约束定义（`[需开发]`）

1. **`budget_pools` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（`BPL-<hex>`）、`project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT`、`pool_key TEXT NOT NULL`（`UNIQUE(project_id, pool_key)`）、`account_entry_id TEXT REFERENCES account_pool_entries(id) ON DELETE RESTRICT`；
   - 上限列：`max_concurrent_slots INTEGER NOT NULL CHECK (max_concurrent_slots >= 1)`、`max_calls INTEGER NOT NULL CHECK (max_calls >= 0)`、`max_total_tokens INTEGER NOT NULL CHECK (max_total_tokens >= 0)`、`max_cost_micros INTEGER NOT NULL CHECK (max_cost_micros >= 0)`、`enforce_token_cap INTEGER NOT NULL DEFAULT 1 CHECK (enforce_token_cap IN (0, 1))`、`enforce_cost_cap INTEGER NOT NULL DEFAULT 0 CHECK (enforce_cost_cap IN (0, 1))`；
   - 实时原子聚合列（全部 `INTEGER NOT NULL DEFAULT 0 CHECK (... >= 0)`）：`active_slots_held`、`reserved_calls`、`settled_calls`、`conservative_held_calls`、`reserved_tokens`、`settled_tokens`、`conservative_held_tokens`、`reserved_cost_micros`、`settled_cost_micros`、`conservative_held_cost_micros`；
   - `status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'frozen', 'disabled'))`、`version INTEGER NOT NULL DEFAULT 1`、`created_by`、`created_at`、`updated_at`。

2. **`task_budget_envelopes` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（`ENV-<hex>`）、`project_id`、`pool_id TEXT NOT NULL REFERENCES budget_pools(id) ON DELETE RESTRICT`、`task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE RESTRICT`、`mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT`、`parent_envelope_id TEXT REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT`、`root_envelope_id TEXT NOT NULL REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT`；
   - 包含与 `budget_pools` 同构的四维上限列（`max_*`）与实时原子聚合列（`active_slots_held`、`reserved_*`、`settled_*`、`conservative_held_*`）及 `version`。

3. **`budget_reservations` 表 `[需开发]`**：
   - `id TEXT PRIMARY KEY`（`BRV-<hex>`）、`project_id`、`pool_id`、`envelope_id`、`root_envelope_id`、`task_id`、`mandate_id`、`lease_id TEXT REFERENCES execution_leases(lease_id) ON DELETE RESTRICT`、`attempt_id TEXT REFERENCES execution_attempts(id) ON DELETE RESTRICT`、`agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT`、`session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT`；
   - `executor_kind TEXT NOT NULL`、`bound_enforcement_mode TEXT NOT NULL CHECK (bound_enforcement_mode IN ('native_hard_cap', 'gateway_hard_cap', 'deterministic_local', 'unenforceable'))`；
   - `status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'released', 'conservative_held', 'reconciled_settled', 'reconciled_released'))`；
   - `dispatch_committed INTEGER NOT NULL DEFAULT 0 CHECK (dispatch_committed IN (0, 1))`、`active_slot_held INTEGER NOT NULL DEFAULT 1 CHECK (active_slot_held IN (0, 1))`、`usage_kind TEXT NOT NULL DEFAULT 'pending' CHECK (usage_kind IN ('pending', 'actual', 'estimated', 'unknown'))`、`overrun_recorded INTEGER NOT NULL DEFAULT 0 CHECK (overrun_recorded IN (0, 1))`；
   - 预留与结算数值列：`reserved_slots`、`reserved_calls`、`reserved_tokens`、`reserved_cost_micros`、`actual_calls`、`actual_tokens`、`actual_cost_micros`、`held_calls`、`held_tokens`、`held_cost_micros`；
   - 幂等与对账列：`reserve_idempotency_key TEXT NOT NULL`（`UNIQUE(project_id, reserve_idempotency_key)`）、`settlement_idempotency_key TEXT`、`reconciliation_evidence_ref TEXT`、`reconciliation_evidence_sha256 TEXT`、`created_at`、`updated_at`、`settled_at`、`version`。

4. **`budget_ledger_events` 表（追加只读账本）`[需开发]`**：记录每次 `reserve / dispatch / settle / release / hold_unknown / reconcile / recover` 前后差额快照，配 `BEFORE UPDATE` 与 `BEFORE DELETE` 触发器强制不可篡改。

### 3.2 服务层方法签名与输入输出语义（`[需开发]`）

```python
def create_budget_pool(
    self,
    actor: ActorContext,
    project_id: str,
    *,
    pool_key: str,
    max_concurrent_slots: int,
    max_calls: int,
    max_total_tokens: int,
    max_cost_micros: int = 0,
    enforce_token_cap: bool = True,
    enforce_cost_cap: bool = False,
    account_entry_id: str | None = None,
    idempotency_key: str | None,
) -> dict: ...

def allocate_task_budget_envelope(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    pool_id: str,
    mandate_id: str,
    parent_envelope_id: str | None = None,
    max_concurrent_slots: int,
    max_calls: int,
    max_total_tokens: int,
    max_cost_micros: int = 0,
    idempotency_key: str | None,
) -> dict: ...

def reserve_budget(
    self,
    actor: ActorContext,
    *,
    envelope_id: str,
    mandate_id: str,
    expected_mandate_version: int,
    agent_instance_id: str,
    session_id: str,
    lease_id: str | None = None,
    attempt_id: str | None = None,
    executor_kind: str,
    bound_enforcement_mode: str,
    slots: int = 1,
    calls: int = 1,
    bound_tokens: int,
    bound_cost_micros: int = 0,
    idempotency_key: str | None,
) -> dict:
    """单事务多维原子预留；校验 Mandate 有效性与执行器保守上界可强制性，沿叶子->根信封->预算池同步扣占余量；返回 {"reservation": dict, "envelope": dict, "pool": dict}。"""

def mark_reservation_dispatched(
    self,
    actor: ActorContext,
    reservation_id: str,
    *,
    external_request_ref: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """在真正派生外部 CLI 进程或发送 API 请求的临界点持久化置 dispatch_committed=1；此后禁止无对账证据直接 release。"""

def settle_budget_reservation(
    self,
    actor: ActorContext,
    reservation_id: str,
    *,
    usage_kind: str,
    actual_calls: int,
    actual_tokens: int,
    actual_cost_micros: int = 0,
    evidence_ref: str,
    idempotency_key: str | None,
) -> dict: ...

def release_budget_reservation(
    self,
    actor: ActorContext,
    reservation_id: str,
    *,
    reason: str,
    idempotency_key: str | None,
) -> dict: ...

def hold_unknown_usage(
    self,
    actor: ActorContext,
    reservation_id: str,
    *,
    process_terminated_verified: bool,
    reason: str,
    evidence_ref: str | None = None,
    idempotency_key: str | None,
) -> dict: ...

def reconcile_conservative_hold(
    self,
    actor: ActorContext,
    reservation_id: str,
    *,
    resolution: str,  # "reconciled_settled" | "reconciled_released"
    verified_calls: int,
    verified_tokens: int,
    verified_cost_micros: int,
    evidence_ref: str,
    evidence_sha256: str,
    idempotency_key: str | None,
) -> dict: ...

def recover_dangling_reservations(self, actor: ActorContext | None = None) -> dict: ...
```

### 3.3 确定性拒绝错误码

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `budget_bound_unenforceable` | 409 | `[需开发]` | 池/信封要求 Token 或金额硬上限控制，但请求通道 `bound_enforcement_mode == 'unenforceable'` 或 `bound_tokens <= 0`（当 `enforce_token_cap=1`） |
| `budget_exceeded` | 409 | `[需开发]` | `budget_pools` 在 `slots`、`calls`、`tokens`、`cost_micros` 任一维度上 `settled + reserved + conservative_held + req > max_*`（`details.dimension` 标明超限维度） |
| `parent_budget_exceeded` | 409 | `[需开发]` | 子任务预算信封划拨或执行预留超出任一祖先 `task_budget_envelopes` 上限 |
| `budget_conservative_hold_blocked` | 409 | `[需开发]` | 因历史 `conservative_held` 未知用量未完成可信对账导致剩余可用额度不足，阻断新预留（`details.conservative_held_*` 返回当前冻结量） |
| `reservation_already_dispatched` | 409 | `[需开发]` | 对 `dispatch_committed == 1` 的预留尝试调用无对账证据的 `release_budget_reservation` |
| `invalid_reservation_transition` | 409 | `[需开发]` | 对非 `reserved` 记录重复异构结算，或将 `usage_kind='unknown'` 传入 `settle_budget_reservation` 企图按 0 结算 |
| `reconciliation_evidence_required` | 422 | `[需开发]` | `reconcile_conservative_hold` 缺失 `evidence_ref`、缺失 64 位十六进制 `evidence_sha256` 或传入负数核定值 |
| `idempotency_conflict` | 409 | `[实测]`（复用） | 复用相同 `idempotency_key` 但传入不同的预留/结算参数载荷 |

### 3.4 同事务边界

1. **固定锁序防死锁与串行化竞争 `[需开发]`**：`reserve_budget`、`settle_budget_reservation`、`release_budget_reservation`、`hold_unknown_usage` 与 `reconcile_conservative_hold` 均在单一写事务内按严格锁序执行空值自更新加写锁（SQLite 下触发写事务互斥）：① `budget_pools` 行 → ② `root_envelope` 行 → ③ 中间祖先至叶子 `envelope` 行（按层级自顶向下）→ ④ `budget_reservations` 行 → ⑤ 追加写入 `budget_ledger_events` 与 `audit_events`。
2. **并发竞争零超卖保证 `[需开发]`**：当两个并发线程同时申请竞争同一预算池剩余额度（如池剩余 `tokens = 1000`，双方各请求 `bound_tokens = 800`）时，写事务串行化保证第 1 个提交者扣占后 `reserved_tokens = 800`，第 2 个请求在事务内读取最新聚合值计算 `800 + 800 > 1000` 立即整笔回滚并抛 `budget_exceeded`（若遇 SQLite 忙锁超时则映射为确定性冲突拒绝，绝不双双放行）。

### 3.5 既有资产复用与不触碰边界

- **直接复用**：`AccountPoolEntry`、`IdempotencyKey`、`AuditEvent`、`Database` 事务封装 `[实测]`。
- **严禁触碰**：[org_governance.py](../../control_plane/org_governance.py) 中 `evaluate_governance`、`record_quota_usage` 及 `quota_policies` / `quota_usage_ledger` 保持原样不动，确保 [test_org_governance.py](../../tests/stage6_org_governance/test_org_governance.py) 全部既有断言（含 `test_org14b_concurrent_evaluations_do_not_reserve_quota`）继续 100% 通过 `[实测]`。

### 3.6 正负向验收矩阵（第 ③ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-BDG-POS-01 | 正向 | 创建池 `BPL-1`（`slots=2, calls=10, tokens=10000`），分配根信封 `ENV-root`（`tokens=6000`）与子信封 `ENV-child`（`tokens=3000`）；子任务预留 `bound_tokens=2000`，置 `dispatch_committed=1`，随后凭精确回执结算 `actual_tokens=1200, usage_kind='actual'`，并以相同 `idempotency_key` 重放结算一次 | 首次结算与幂等重放返回完全相同快照；`ENV-child.settled_tokens == 1200`、`ENV-root.settled_tokens == 1200`、`BPL-1.settled_tokens == 1200`（池仅计 1 次 1200，无父子双重扣减 2400）；剩余 800 Token 差额返还，`active_slots_held == 0` | `[需开发]` |
| P1-BDG-NEG-01 | 负向 | **双并发竞争同一预算整笔拒绝超限方**：`BPL-1` 剩余可用 `tokens=1000, slots=2, calls=5`；启动 2 个并发线程同时调用 `reserve_budget(slots=1, calls=1, bound_tokens=700)` | 恰好 1 个线程成功返回 `status='reserved'`，另 1 个线程确定性抛 `DomainError(code="budget_exceeded", status_code=409)`；失败方 `slots` 与 `calls` 零残留占用（`BPL-1.active_slots_held == 1, reserved_calls == 1, reserved_tokens == 700`） | `[需开发]` |
| P1-BDG-NEG-02 | 负向 | **执行器不可强制上界调用阻断**：对 `enforce_token_cap=True` 的预算池，传入 `executor_kind="codex_cli"` 且 `bound_enforcement_mode="unenforceable"` 调用 `reserve_budget` | 调用发出前确定性抛 `DomainError(code="budget_bound_unenforceable", status_code=409)`；`budget_reservations` 无活跃预留记录，池计数器零变动 | `[需开发]` |
| P1-BDG-NEG-03 | 负向 | **已发出未知消耗禁止直接释放并持续保守占用**：预留 `bound_tokens=900`（池总上限 `1000`）并调用 `mark_reservation_dispatched` 后：① 尝试调用 `release_budget_reservation`；② 确认进程终止后调用 `hold_unknown_usage(process_terminated_verified=True)`；③ 在无对账证据时调用 `reconcile_conservative_hold(evidence_ref="")`；④ 新请求申请 `bound_tokens=200` | ① 确定性抛 `DomainError(code="reservation_already_dispatched", status_code=409)`；② 状态转为 `'conservative_held'`，`active_slots_held` 降为 `0`（释放执行槽），但 `conservative_held_tokens == 900`；③ 确定性抛 `DomainError(code="reconciliation_evidence_required", status_code=422)`；④ 因 `900 + 200 > 1000` 确定性抛 `DomainError(code="budget_conservative_hold_blocked", status_code=409)`（或 `budget_exceeded` 409） | `[需开发]` |
| P1-BDG-NEG-04 | 负向 | **子任务突破父信封或异构幂等重放拒绝**：子信封上限 `3000` 时请求预留 `3500`（即使顶层池余量 `8000` 充足）；或对同一 `settlement_idempotency_key` 先传 `actual_tokens=500` 再传 `actual_tokens=400` | 前者确定性抛 `DomainError(code="parent_budget_exceeded", status_code=409)`；后者确定性抛 `DomainError(code="idempotency_conflict", status_code=409)` | `[需开发]` |

---

## 4. ④ `Task` 生命周期 + `Agent` 生命周期协同契约

- **关联 CORE**：CORE-001、CORE-004、CORE-005、CORE-015、CORE-016（支撑 CORE-019、CORE-020）。
- **核心目标**：在完整保留既有测试/合并/构建/发布/验收主干流转的基础上，增量冻结任务暂停/恢复、取消三态、目标修订失效写回阻断、异常退出接力，以及动态 `Agent Instance` 九态生命周期与四层寿命正交规则 `[需开发]`。

### 4.1 4A `Task` 生命周期契约

#### 4.1.1 对象增量列与状态不变量（`[需开发]`）

保留 [models.py](../../control_plane/models.py) `tasks`、`task_revisions`、`task_events`、`execution_attempts`、`execution_leases`、`lease_handoffs` 全部既有列与外键 `[实测]`；`014+` 为 `tasks` 追加以下兼容列 `[需开发]`：

- `paused_from_status TEXT`（当 `lifecycle_status = 'paused'` 时记录暂停前状态，非暂停态可空）
- `pause_reason TEXT`
- `cancellation_state TEXT NOT NULL DEFAULT 'none' CHECK (cancellation_state IN ('none', 'cancel_requested', 'stopping', 'terminated'))`
- `cancel_requested_at TEXT`、`cancel_terminated_at TEXT`、`cancel_side_effects_json TEXT`

关键状态不变量 `[需开发]`：

1. **暂停与恢复（`paused`）**：
   - 允许从 `ready`、`running`、`blocked` 执行 `pause_task` 进入 `lifecycle_status = 'paused'`；同事务撤销活跃 `execution_leases`（`reason="task_paused"`）并取消 `worker_pool_queue` 排队项。
   - 处于 `paused` 的任务禁止获取租约、禁止入队、禁止推进执行结果（返回 `task_paused`，HTTP 409）。
   - `resume_task` 仅允许从 `paused` 迁回 `ready`（`execution_status = 'pending'`），且必须在同事务内通过 `Task Mandate` 有效性与预算余量重验。
2. **取消三态严格区分（严禁取消受理冒充执行已终止）**：
   - 无活跃租约且无运行中外部执行进程时：调用 `request_task_cancel`（或兼容旧 `transition_task(transition="cancel")`）直接置 `cancellation_state = 'terminated'`、`lifecycle_status = 'cancelled'`（100% 兼容既有单测）。
   - 存在活跃租约或已发出（`dispatch_committed == 1`）未终结的外部执行进程时：`request_task_cancel` 立即同事务置 `cancellation_state = 'cancel_requested'`、`lifecycle_status = 'cancelling'`，**当场撤销活跃 `execution_leases`（`reason="task_cancel_requested"`）使旧 Worker 立即丧失一切结果写回与合并资格**；守护进程开始执行终止动作（如 `$/cancelRequest` + `taskkill /T /F`）时置 `cancellation_state = 'stopping'`；仅当 `confirm_task_cancel_terminated` 提交进程树终止核验回执（并完成预算结算或 `conservative_held` 保守占用及外部不可逆副作用登记）后，方可置 `cancellation_state = 'terminated'`、`lifecycle_status = 'cancelled'`。在 `'cancelling'` 期间任何尝试读取交付状态或提前当作已终结清理资源的操作均能准确识别其尚未完成进程停止。
3. **目标修订失效与三重写回围栏**：
   - `create_revision` / `patch_task` 生成 `revision_no + 1` 时，同事务撤销旧版活跃租约（`reason="revision_superseded"` `[实测]`），同时将绑定旧 `revision_id` 的活跃 `task_mandates` 置 `status = 'superseded'` 并取消旧版队列项 `[需开发]`。
   - 任何执行结果写回、产物登记（`create_delivery`）、验收提交或合并申请必须同时通过四项确定性校验：`revision_id == task.current_revision_id`、`lease.status == 'active' and lease.epoch == lease_epoch`、`fencing_token == lease.fencing_token == max_fencing_token(task_id)`、`task.lifecycle_status not in {'paused', 'cancelling', 'cancelled'}`。
4. **重启与异常退出任务接力**：
   - 节点心跳超时、进程崩溃或守护进程换代触发 `_reclaim_lease` 后，运行中任务自动回退 `ready`（`execution_status = 'pending'`），旧 `ExecutionAttempt` 封存为 `failed`（附 `interrupted=True` 与原 `fencing_token`）；接力的新 `Agent Instance` 申请新租约时分配严格递增 `epoch / fencing_token`，并在追加只读表 `lease_handoffs` 中持久化记录 `from_lease_id -> to_lease_id` 交接链（非原生 8 类枚举的回收原因自动映射为 `handoff_reason='manual_revoke'` + `handoff_reason_detail=<具体原因>`，无需破坏 `007` 只读触发器 `[实测]`）。

### 4.2 4B `Agent` 生命周期契约（`[需开发]`）

#### 4.2.1 `Agent Instance` 九态确定性状态机

| 当前状态 | 允许迁移目标 | 触发动作 / 协同条件 |
| --- | --- | --- |
| `created` | `starting`、`stopped`、`failed`、`recycled` | `spawn_agent_instance` 初始态；启动会话前可安全停止或回收 |
| `starting` | `running`、`idle`、`failed`、`stopped` | `open_agent_session` 完成环境与 Mandate 校验后进入 `running`（有任务）或 `idle`（待命） |
| `running` | `idle`、`paused`、`stopped`、`failed` | 单步/单任务完成后释放租约进入 `idle`；收到暂停进入 `paused`；节点失联/换代/异常退出进入 `failed` |
| `idle` | `running`、`paused`、`stopped`、`recycled` | 领取新任务重验 Mandate 与预算后进入 `running`；空闲回收进入 `recycled` |
| `paused` | `resuming`、`stopped`、`failed`、`recycled` | 暂停期间不占活跃租约；发起恢复先入 `resuming` |
| `resuming` | `running`、`idle`、`failed`、`stopped` | **强制重验节点在线、未换代、Mandate `active` 及预算充足**；任一重验失败退回 `failed` 或阻断恢复 |
| `stopped` | `recycled` | 正常受控停止，活跃会话已 `closed`，证据保留只读 |
| `failed` | `recycled` | 异常或失联终止，活跃租约已撤销、未知预算已 `conservative_held`，旧 `Session` 证据只读封存 |
| `recycled` | （终态，无迁出边） | 槽位与可回收资源已确认归还，历史行与关联 `agent_sessions` 永久只读可查，严禁物理删除 |

#### 4.2.2 四层寿命解耦与节点失联/失败轮转铁律

1. **寿命正交**：`Session` 轮转不终止 `Agent Instance`；`Agent Instance` 失败回收不禁用 `Agent Profile`、不重启健康的 `Node Daemon`；`Node Daemon` 崩溃或换代不抹除 `Compute Node` 设备档案与 `Agent Profile` 模板。
2. **节点失联停派与恢复重验**：`sweep_state` 或心跳检测到 `Node Daemon` 离线时，同事务将该节点下所有 `starting / running / idle / paused / resuming` 的 `Agent Instance` 置为 `failed`（`stop_reason="node_offline"`），撤销其活跃租约并停止向该节点派发任何新任务；节点重新上线注册新 `boot_id` 后，后续恢复或接力实例必须重新执行 `authorize_execution_point` 与 `reserve_budget` 全量校验。
3. **失败轮转证据保留**：当 `AIN-1`（含 `SES-1`、`SES-2`）执行失败进入 `failed -> recycled`，调度器派生新实例 `AIN-2`（`SES-3`）接力同一任务时，通过 `list_agent_sessions(agent_instance_id="AIN-1")` 及 `list_task_attempts(task_id)` 仍可完整只读检索 `SES-1`、`SES-2` 的 `external_thread_ref`、`handoff_ref`、`evidence_summary_json` 与关闭原因。

### 4.3 服务层方法签名与确定性拒绝错误码（`[需开发]`）

```python
def pause_task(
    self, actor: ActorContext, task_id: str, *, expected_version: int, reason: str, idempotency_key: str | None
) -> dict: ...

def resume_task(
    self, actor: ActorContext, task_id: str, *, expected_version: int, mandate_id: str, idempotency_key: str | None
) -> dict: ...

def request_task_cancel(
    self, actor: ActorContext, task_id: str, *, expected_version: int, reason: str, idempotency_key: str | None
) -> dict: ...

def confirm_task_cancel_terminated(
    self,
    actor: ActorContext,
    task_id: str,
    *,
    expected_version: int,
    terminated_pids: list[int],
    residual_pids: list[int],
    irreversible_side_effects: list[dict] | None = None,
    idempotency_key: str | None,
) -> dict: ...

def transition_agent_instance(
    self,
    actor: ActorContext,
    agent_instance_id: str,
    *,
    target_status: str,
    expected_version: int,
    reason: str = "",
    mandate_id: str | None = None,
    idempotency_key: str | None,
) -> dict: ...

def list_agent_sessions(self, actor: ActorContext, agent_instance_id: str) -> list[dict]: ...
```

**确定性错误码**：

| 错误码（`DomainError.code`） | HTTP | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `revision_conflict` / `revision_mismatch` / `stale_revision` | 409 | `[实测]`（复用） | 基于旧 `revision_no` / `revision_id` 发起修订、续租、队列认领或执行结果写回 |
| `version_conflict` | 409 | `[实测]`（复用） | `Task` 或 `AgentInstance` 乐观锁 `expected_version` 失配 |
| `lease_revoked` / `lease_expired` / `stale_epoch` | 409 | `[实测]`（复用） | 租约已因取消、暂停、修订推进、节点失联被撤销或代次过期后继续写回 |
| `stale_fencing_token` | 409 | `[需开发]`（统一显式码） | 写回请求携带的 `fencing_token` 小于当前任务最新已签发 `fencing_token` |
| `task_paused` | 409 | `[需开发]` | 任务处于 `paused` 状态时尝试获取租约、入队或写回结果 |
| `task_cancelled_or_stopping` | 409 | `[需开发]` | 任务 `cancellation_state != 'none'`（含 `cancel_requested` / `stopping` / `terminated`）时尝试派发、获租、写回结果或提交合并 |
| `cancel_termination_unverified` | 422 | `[需开发]` | `confirm_task_cancel_terminated` 中 `residual_pids` 非空且未显式登记异常隔离受阻原因时，禁止谎报 `terminated` |
| `invalid_agent_lifecycle_transition` | 409 | `[需开发]` | 违反 4.2.1 九态转移矩阵（如从 `recycled` 迁回 `running`，或跳过重验从 `failed` 直接迁回 `running`） |

### 4.4 正负向验收矩阵（第 ④ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-LC-POS-01 | 正向 | `TASK-1` 在 `AIN-1`（`LSE-1`, `fencing_token=1`）运行中因节点心跳超时被 `sweep_state` 回收；随后在线节点上新实例 `AIN-2` 获取新租约 `LSE-2` 接力完成并查询 `list_lease_handoffs` 与旧 `AIN-1` 会话证据 | `AIN-1.lifecycle_status == 'failed'`，`LSE-1.status == 'revoked'`；`LSE-2.fencing_token == 2 > 1`，`lease_handoffs` 存在 `from_lease_id=LSE-1 -> to_lease_id=LSE-2` 记录；`list_agent_sessions("AIN-1")` 完整返回 `AIN-1` 历史会话证据 | `[需开发]` |
| P1-LC-NEG-01 | 负向 | **新修订使旧执行写回失效**：`AIN-1` 持 `REV-1` 的 `LSE-1`（`fencing_token=1`）运行期间，开发者调用 `create_revision` 推进至 `REV-2`；旧 `AIN-1` 随后尝试提交 `transition_attempt(status="succeeded")` 或 `create_delivery(revision_id=REV-1)` | `create_revision` 同事务将 `LSE-1` 置 `'revoked'`、旧 `MND-1` 置 `'superseded'`；旧 `AIN-1` 写回确定性抛 `DomainError`（`lease_revoked` / `revision_mismatch` / `stale_fencing_token`，HTTP 409），`TASK-1` 保持 `REV-2` 未被旧产物污染 | `[需开发]` |
| P1-LC-NEG-02 | 负向 | **取消三态门禁与旧写回拒绝**：对有活跃进程（`dispatch_committed=1`）的 `TASK-1` 调用 `request_task_cancel`；在未调用 `confirm_task_cancel_terminated` 前：① 检查 `TASK-1` 状态；② 旧 Worker 尝试写回 `execution_succeeded`；③ 传入 `residual_pids=[9999]` 调用确认终止 | ① `cancellation_state == 'cancel_requested'` 且 `lifecycle_status == 'cancelling'`（未谎报为 `'cancelled'`），`LSE-1.status == 'revoked'`；② 旧 Worker 写回确定性抛 `DomainError(code="task_cancelled_or_stopping", status_code=409)`（或 `lease_revoked` 409）；③ 残留 PID 非空确定性抛 `DomainError(code="cancel_termination_unverified", status_code=422)`；待 `residual_pids=[]` 确认后才转为 `'terminated'` / `'cancelled'` | `[需开发]` |
| P1-LC-NEG-03 | 负向 | **节点失联停派与恢复未重验拒绝**：节点 `WRK-1` 离线后尝试对其 `spawn_agent_instance` 或 `acquire_lease`；节点恢复上线后，对暂停态 `AIN-paused` 绑定的已撤销 Mandate 调用 `transition_agent_instance(target_status="resuming")` -> `"running"`，或对 `recycled` 终态实例请求恢复 | 离线节点派发确定性抛 `DomainError(code="worker_offline", status_code=409)`；恢复时 Mandate 已撤销确定性抛 `DomainError(code="mandate_revoked", status_code=403)`；从 `recycled` 恢复确定性抛 `DomainError(code="invalid_agent_lifecycle_transition", status_code=409)` | `[需开发]` |

---

## 5. ⑤ 兼容迁移契约（追加顺序、旧 ID/FK、运行中租约、客户端兼容、故障恢复）

- **关联 CORE**：CORE-001、CORE-020（保障 Stage 0–7 全部既有控制面资产与数据库可升级、可恢复）。
- **核心目标**：基于 Phase 0 对 SQLite WAL 备份与 `Database.migrate()` 的 `[实测]` 证据，冻结零破坏追加迁移、运行中旧租约隔离、旧客户端兼容与升级前强制 `backup()` 备份恢复规范 `[需开发]`。

### 5.1 迁移与数据结构不变量

1. **历史 13 份迁移字节级冻结（`[实测]` 基线保护）**：
   - [001_initial.sql](../../migrations/001_initial.sql) 至 [013_knowledge_skill_ledger.sql](../../migrations/013_knowledge_skill_ledger.sql) 共 13 份文件的文件名、语句顺序与原始字节 SHA-256 永久只读；[db.py](../../control_plane/db.py) 第 60–63 行 `schema_migrations.checksum` 校验原样保留，任何历史迁移字节篡改在启动时确定性抛 `RuntimeError("migration checksum mismatch: <version>")` `[实测]`。
2. **`014+` 纯追加迁移顺序（`[需开发]`）**：
   - Phase 1 首批契约统一由 `migrations/014_phase1_d3d4_core_contracts.sql`（及后续严格递增编号 `015_*.sql`）纯追加承接。
   - 表创建拓扑顺序严格遵循外键被引用方先行：`agent_profiles` → `task_mandates` → `mandate_events` → `agent_instances` → `agent_sessions` → `budget_pools` → `task_budget_envelopes` → `budget_reservations` → `budget_ledger_events` → 既有表增量列（`tasks`、`execution_attempts`、`execution_leases`）→ 唯一索引无损替换（`uq_active_lease_per_legacy_daemon` + `uq_active_lease_per_agent_instance`）→ 追加只读表触发器。
3. **旧 ID / 外键 / 触发器零破坏兼容**：
   - 既有 50 张表（见 [sqlite-restore.json](../../evidence/phase0/sqlite-restore.json) `[实测]`）的主键格式、外键引用及全部既有只读/单调递增触发器（如 [007_worker_fencing_handoff.sql](../../migrations/007_worker_fencing_handoff.sql) 的 `trg_lease_fencing_token_increase`、`trg_lease_handoffs_no_update/delete` 与 [012_org_governance_ledger.sql](../../migrations/012_org_governance_ledger.sql) 的 `trg_quota_usage_ledger_no_update/delete`）保持 100% 有效。
   - 既有表新增列一律为可空列（如 `execution_leases.agent_instance_id TEXT`、`mandate_id TEXT`、`budget_reservation_id TEXT`）或带安全默认值的非空列（如 `tasks.cancellation_state TEXT NOT NULL DEFAULT 'none'`），确保旧库已有历史数据无需手工填补即可无损完成 `001..013 -> 014+` 升级。
4. **运行中旧租约（In-Flight Legacy Leases）双轨门禁（`[需开发]`）**：
   - 升级完成时库内若存在 `status = 'active'` 且 `mandate_id IS NULL` 的历史遗留活跃租约：
     - 在既有 Stage 1–7 兼容端点（`renew_lease`、`release_lease`、`revoke_lease`、`transition_task` 旧本地路径）中允许正常续期、释放或过期回收，不制造升级死锁；
     - 在 Phase 1+ 新 Runtime 执行链路（`open_agent_session`、`authorize_execution_point`、`reserve_budget` 及任何外部 CLI/API 执行器派发入口）中，检测到关联租约 `mandate_id IS NULL` 或 `budget_reservation_id IS NULL` 时，**确定性拒绝进入新执行器调用链**（错误码 `legacy_lease_upgrade_required`，HTTP 409），强制先补绑有效 `Task Mandate` 与原子预算预留或安全重领新租约。
5. **客户端与测试套件向后兼容**：
   - `stage1_checks.py`（含 `health["migrations"] == len(migration_files)` 动态断言 `[实测]`）、[test_migrations.py](../../tests/stage1/test_migrations.py)（含 `001` 旧库直升最新迁移断言 `[实测]`）及 `tests/` 下全部 Stage 0–7 回归用例在合入 `014+` 后必须零修改或仅随新增能力追加测试而保持全绿。

### 5.2 故障恢复契约与服务层接口（基于 `executescript` 实测特性）

#### 5.2.1 根因约束与备份恢复铁律

- **Phase 0 实测根因 `[实测]`**：[db.py](../../control_plane/db.py) 第 67 行通过 `raw.executescript(script)` 执行迁移脚本；Phase 0 临时库注入合成失败脚本已 `[实测]` 证明：`executescript()` 在多语句脚本中途报错时**不会回滚报错前已执行的 DDL 语句**（半截表/列会残留在库中），且 WAL 模式下直接复制 `.db` 主文件会丢失未 checkpoint 的 WAL 事务 `[实测]`。
- **强制执行规则 `[需开发]`**：
  1. 严禁在任何代码或文档中假设 SQLite 多语句迁移脚本具备自动原子 DDL 回滚；
  2. 新增受控升级入口 `migrate_with_backup`：对待升级的持久化文件型 SQLite 数据库，在执行未应用的 `014+` 脚本前，**必须先通过 `sqlite3.Connection.backup()` 创建一致性备份文件并计算记录备份 SHA-256**（内存库或全新空临时库可按配置跳过外部备份文件落盘，但决不污染仓库追踪目录）；
  3. 迁移完成后同流程执行三项强制校验：`PRAGMA integrity_check`（结果必须为 `["ok"]`）、`PRAGMA foreign_key_check`（结果必须为空列表 `[]`）、`schema_migrations` 已登记版本集合及 SHA-256 与磁盘 `.sql` 文件完全一致；
  4. 一旦 `executescript()` 抛出异常或上述三项校验任一失败，立即阻断服务启动并抛 `MigrationFailureError(code="migration_failed_dirty_schema")`，由 `restore_database_from_backup` 使用升级前 `backup()` 快照恢复至目标库路径，恢复后再次强制通过 `integrity_check`、`foreign_key_check` 与全库关键表摘要核对后方可重新开放服务。

#### 5.2.2 服务层/数据库层方法签名与确定性错误码（`[需开发]`）

```python
def create_consistent_backup(self, backup_path: Path) -> dict:
    """使用 sqlite3.Connection.backup() 生成包含未 checkpoint WAL 提交的一致性备份；返回 {"backup_path": str, "sha256": str, "size_bytes": int}。"""

def verify_database_integrity(self) -> dict:
    """执行 PRAGMA integrity_check、PRAGMA foreign_key_check 与 schema_migrations 校验和核对；返回 {"ok": bool, "integrity": str, "foreign_key_violations": list, "schema_version": str | None}。"""

def migrate_with_backup(self, *, backup_dir: Path) -> dict:
    """对既有持久化 SQLite 库先执行 create_consistent_backup，再运行 migrate() 与 verify_database_integrity()；失败时阻断启动并保留备份供确定性恢复。"""

def restore_database_from_backup(
    self, *, backup_path: Path, target_db_path: Path, expected_sha256: str | None = None
) -> dict:
    """校验备份文件 SHA-256 后通过 sqlite3.backup() 恢复至独立或目标数据库路径，并强制复跑 verify_database_integrity()；返回恢复核验报告。"""
```

| 错误码 / 异常标识 | HTTP / 层级 | 状态 | 触发条件 |
| --- | --- | --- | --- |
| `migration checksum mismatch: <version>` | 启动阻断（`RuntimeError`） | `[实测]`（复用） | 已登记的历史迁移文件（`001`–`013` 任一）内容字节与库内 `schema_migrations.checksum` 不一致 |
| `migration_failed_dirty_schema` | 启动阻断（500 / CLI 非 0） | `[需开发]` | `014+` 脚本执行中途失败或迁移后 `integrity_check` / `foreign_key_check` 未通过，标记当前库处于不可继续读写的半迁移污染态 |
| `backup_checksum_mismatch` | 恢复阻断（422 / CLI 非 0） | `[需开发]` | `restore_database_from_backup` 时备份文件实际 SHA-256 与登记的 `expected_sha256` 不一致 |
| `legacy_lease_upgrade_required` | 409 | `[需开发]` | 持升级前遗留的无 `mandate_id` / 无 `budget_reservation_id` 旧活跃租约尝试调用 V2.2 新 Runtime 执行器或预算结算链路 |

### 5.3 正负向验收矩阵（第 ⑤ 节）

| 用例编号 | 类型 | 前置与输入操作 | 确定性期望结果（返回值 / 错误码 / 数据库不变量断言） | 状态 |
| --- | --- | --- | --- | --- |
| P1-MIG-POS-01 | 正向 | 在 `tempfile.TemporaryDirectory` 中构造仅应用 `001`–`013` 且预置历史项目、任务、租约、交接与配额记录（含未 checkpoint WAL 事务）的旧 SQLite 库，执行 `migrate_with_backup` 升级至 `014+` | 备份与迁移均成功；`001`–`013` 校验和零变化；`integrity_check == 'ok'`、`foreign_key_violations == []`；历史数据行数与主键/外键 100% 完好；旧 `stage1_checks` 与 `org_governance` 接口读写全通 | `[需开发]` |
| P1-MIG-NEG-01 | 负向 | **历史迁移篡改阻断**：在临时测试环境模拟修改已应用迁移版本对应的校验和比对输入后调用 `migrate()` / `migrate_with_backup()` | 确定性抛 `RuntimeError("migration checksum mismatch: ...")` 阻断启动，禁止跳过校验继续执行后续迁移 | `[需开发]` |
| P1-MIG-NEG-02 | 负向 | **多语句迁移中途失败中断与 `backup()` 精确恢复**：在临时旧库（含 WAL 提交数据，记升级前全库转储哈希 $H_0$）执行 `create_consistent_backup` 后，注入第 2 条语句语法/约束报错的合成 `015` 迁移，验证失败态后再调用 `restore_database_from_backup` 恢复至独立临时库 | 迁移确定性失败并报 `migration_failed_dirty_schema`（忠实捕获第 1 条 DDL 残留的污染态，不谎称自动回滚）；从 `backup()` 快照恢复后的临时库 `integrity_check == 'ok'`、`foreign_key_violations == []`、WAL 提交零丢失且逻辑转储 SHA-256 严格等于升级前 $H_0$ | `[需开发]` |
| P1-MIG-NEG-03 | 负向 | **升级窗口运行中旧租约越界调用新 Runtime 拒绝**：旧库中保留 1 条 `status='active'` 且 `mandate_id IS NULL` 的历史租约 `LSE-legacy` 升级至 `014+` 后：① 尝试凭 `LSE-legacy` 直接进入新 Runtime 执行器派发；② 调用旧 `release_lease(LSE-legacy)` 正常释放 | ① 确定性抛 `DomainError(code="legacy_lease_upgrade_required", status_code=409)` 阻断无授权裸跑；② 旧兼容释放接口成功将 `LSE-legacy.status` 置为 `'released'`，历史闭环不死锁 | `[需开发]` |

---

## 6. 本批冻结结论与待办清单（供独立复核）

1. **本轮完成落盘范围**：已在单文件 `docs/contracts/phase1-core-d3d4-contracts.md` 内按 `①→②→③→④→⑤` 顺序完成 Phase 1 首批 D3/D4 五项核心契约（对象身份、RBAC 与 `Task Mandate`、多维原子预算九项、`Task + Agent` 生命周期、兼容迁移与恢复）的主键/外键不变量、服务层方法签名、确定性错误码、同事务边界、既有资产保护边界及 23 条可执行正负向验收用例（含 17 条确定性负向用例）定义。
2. **Phase 1 后续待办（编码前门禁与下一批切片）**：
   - 待 `Grok` 对本文档完成独立复核通过后，方可按最小原子切片启动 `014` 迁移与服务层 TDD 编码（全部 `[需开发]` 条目在真实单测通过前维持未实现状态）；
   - [ADR-08_FINAL](../adr/ADR-08_FINAL.md) 七项增量契约（T 停止准入、P 三档、D/M/R 正交、人类归属分离、无主任务策略、5 类外部可替换边界、核心共享事务与失效阻断）留待下一批契约切片落盘冻结；
   - 执行器通道限制（Codex 配置面硬上界 `[暂不可行]`、OpenCode / Claude Code 真实预算强制与计费金额 `[待验证]`）、上下文具体水位参数（留 Phase 4 `[待验证]`）、运行态 SQLite 热备 `[待验证]`、多设备连通 `[暂不可行]` 及 `TD-P0-GIT-001` 机理层 `[待验证]` 维持非冻结原标签，不在本批越界拍板。
