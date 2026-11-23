# 阶段 1 第二批交付报告：单真实 Worker + 持久化安全租约 + GUI V0.2

## 0. 结论摘要

当前结论以本节接管记录为准；下方旧轮次记录保留为历史证据，不代表当前验收状态。

### 2026-11-21 接管修复与冻结候选

[实测] A：租约入口要求四维完整配置、有效最近 CPU/RAM/磁盘指标；实例不能新增未授权维度，已有维度只能继承或收紧。零槽拒绝租约，按 Worker 活跃租约统计槽占用；槽必须整数，心跳自报槽不得超过权威上限。连接 online 与接单资格分离：缺配置可以保持连接，但不能获取租约。保留每实例单租约唯一索引。旧迁移未修改。

[实测] B：host CPU 改用 0.1 秒有效区间采样；新增回归修前因 interval=None 失败，修后通过。host/process 指标继续分离。

[实测] C：仅修 fixture owner_actor_id，生产授权未放宽；前轮 403 失败及修后单项通过证据仍有效。

[实测] D/F：纠正报告当前资源口径；正常 Worker E2E 内存上限取实测物理总量 16068 MB，磁盘取实际采样分区容量。修正把注册时空 metrics 当心跳的竞态：必须等待非空采样。独立 daemon limit=1 的负向运行触发 resource_exceeded。

[实测] G：三个独立中央进程复用隔离 SQLite；有效租约跨重启保留，旧 boot 撤租原因为 new_boot，超时撤租为 worker_offline。超时写入明确返回 lease_revoked，并直接查 DB 和对应 attempt 拒绝审计 code。此为同机进程测试。

[待验证] E：DOM 脚本改为 1440/390 两次独立浏览器登录、完整任务操作和导航；杀死真实 daemon 后等待 6 秒超过 5 秒窗口，再刷新 Worker GUI 验证 offline。Playwright 未安装，两项测试明确报错，不能以 skip 作为通过。浏览器安装曾被拒，本轮未尝试安装或绕过。最小解除条件：在获准环境提供 Playwright 与可运行浏览器后执行原 DOM 用例。该脚本尚未真实运行，截图和窄屏控件可用性没有实测结论。

接管实际修改文件（均相对本 worktree）：

- control_plane/service.py；control_plane/worker/resources.py
- scripts/stage1_checks.py；scripts/stage1_worker_e2e_check.py；scripts/stage1_central_restart_check.py
- tests/stage1/test_ledger.py
- tests/stage1_worker/conftest.py；test_worker_service.py；test_worker_daemon_unit.py；test_worker_http_round2.py；test_worker_registration.py；test_worker_safety_round2.py（后五项均位于 tests/stage1_worker）
- tests/stage1_gui_v02/test_gui_v02_dom.py
- docs/stage1/08-worker-lease-api-contract.md；本报告

实际验证命令与结果：

| 命令 | exit | 实际结果 |
|---|---:|---|
| `python scripts/stage1_checks.py` | 0 | TEST-01 至 TEST-09 PASS，服务层 |
| `python scripts/verify_stage0.py` | 0 | 全部 PASS，批准 DOCX 校验一致 |
| `python -m unittest discover -s tests -v` | 0 | 25 tests OK |
| `python -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage1_gui_v02 --tb=short -q` | 1 | 90 passed，2 errors；均为 Playwright 缺失的 DOM setup 错误 |
| `python scripts/stage1_worker_e2e_check.py` | 0 | 独立中央/daemon HTTP 注册、心跳、租约、执行/释放、下线、真实 limit=1 拒绝 |
| `python scripts/stage1_central_restart_check.py` | 0 | 三进程重启、租约保留、旧 boot 和超时拒写、DB 和审计断言通过 |
| `git diff --check` | 0 | 无空白错误；既有 Web 文件有换行提示 |

失败记录：[实测] 接管基线 1 failed/77 passed/1 skipped（C）；B 新测试修前 1 failed；A 收紧后旧 fixture 缺完整配置导致 17 failed/62 passed/1 skipped，补齐隔离 fixture 配置与真实心跳调用后通过；首次 Worker E2E 因注册空 metrics 被误认心跳而 409/exit1，修正等待非空采样后 exit0。未删掉负向断言换绿灯。

| 验收项 | 当前证据层级与边界 |
|---|---|
| W01 | [实测] 独立 daemon HTTP 注册 |
| W02 | [实测] 心跳及超时持久化，HTTP/进程 |
| W03 | [实测] 合法租约及执行释放，HTTP/进程 |
| W04 | [实测] 四线程并发单胜者、唯一索引；并非跨机 |
| W05 | [实测] 失效拒写、DB 状态和对应审计 |
| W06 | [实测] 旧 revision 拒绝，服务/HTTP 回归 |
| W07 | [实测] 同机三个中央进程重启，非跨机接力 |
| W08 | [实测] 权限、零槽、缺配置、超资源拒绝；真实 daemon 超限 |
| W09 | [待验证] DOM 环境缺失，只有静态契约通过 |
| W10 | [待验证] 真实 Worker HTTP 已通过，GUI 超时交互未实测 |
| W11 | [待验证] 390 独立登录脚本未实测；不声称真机验证 |
| W12 | [待验证] 回归存在两项环境阻断，不宣称全绿 |

[文档依据·未实测] 2026-11-21 23:12 大肥龙规划师转达 Grok 第 5 轮独立只读复核：代码通过；完整 pytest 为 90 passed / 2 errors（1440/390 均缺 Playwright），两个真实进程脚本通过；并发双心跳独立命中一次 instance_state_conflict。此处 CAS 结论来自独立审查回报，本开发者未另行复现该探针。通过边界为代码审查及已有服务/HTTP/进程证据，不包括 W09–W11 的真实 DOM，不代表 W12 完整回归 exit0，也不构成合并或发布批准。资源准入为账本/心跳判定，并非 OS 隔离或阶段 2 任务资源预留调度。

[实测] 本轮 E2E 最终报告 processes_stopped=true；三个重启进程均由 finally 回收，随后按本轮六个 PID 查询剩余数量为 0。测试会话均需收集退出结果后冻结。未提交、推送、合并、自行派审或修改生产配置。工作区保留原有未提交资产，不能描述为 clean；测试默认零写入检查通过。冻结 manifest 写入忽略目录 .runtime，仅保存相对路径和 SHA256，不含凭据。

- 分支：`feat/stage1-worker-lease-gui-v02`
- 基线：`51c4b881db5509dc7d9d8457ec9823b0138546cf`
- 工作树：`.runtime/worktrees/stage1-worker-lease-gui-v02`
- 本批不推送、不合并、不建 PR。

W-01~W-12 采用治理者 2026-11-21 消息中的固定定义，本报告不重定义编号；当前逐号证据见第 0 节接管矩阵，第 1 节保留第 3 轮历史。

协作基线核查（时点事实）：千巡回报时点主工作区曾在 `chore/daily-patrol-code-health`；本批核查时点主工作区为 `feat/stage1-control-plane` @ `51c4b881db5509dc7d9d8457ec9823b0138546cf`，隔离工作树 HEAD 相同，`refs/remotes/origin/feat/stage1-control-plane` = `51c4b881db5509dc7d9d8457ec9823b0138546cf`。两者是不同时点的记录，不构成当前冲突；本批未写入主工作区、未切换分支、未 stash/回退/清理其改动。千巡独立分支与 PR #3 未合入本批。

CORE 映射（按 Master PRD 原文）：CORE-001 中央任务账本；CORE-003 多用户/项目权限；CORE-004 Agent 组织与部门；CORE-005 分布式 Worker；CORE-012 统一 GUI 中台；CORE-015 安全审计与应急。本批直接覆盖 CORE-001/003/005/012/015；CORE-004 仅涉及 Worker/Agent 身份归属，**未实现组织与部门编制**，不声称覆盖。

### 0.1 第 3 轮状态纠偏（2026-11-21）

- **已验证**：`stage1_checks` TEST-01~09、`verify_stage0`、unittest 25、37 项服务/安全/daemon/GUI 静态/文档断言；心跳 CAS 并发、资源必填/默认、SHA 长度与等值。
- **真实失败**：第 2 轮报告把进程 RSS 当作主机资源、资源缺省仍可绕过、HTTP 续租错误码不确定、心跳写回无 CAS、SHA 实际 39 位；本轮已逐项修复。
- **未验证**：独立 central/daemon 进程、central 停止/重启、完整 HTTP pytest、真实桌面/手机 DOM；本环境对子进程/Playwright 安装/ASGI 测试的执行均被拒绝。
- **本轮修正**：A 资源必填/有限默认；B host/process 指标分离；C 两项确定性续租测试；D 心跳 version+status CAS；E SHA 40 位断言；F 重启脚本加入超时场景；G DOM 脚本补桌面/手机/超时 UI，但无浏览器条件。
- **上下文技能说明**：当前可用技能列表无 `context-degradation`（仅有 `context-optimization`），未能加载该技能；未按通用回退建议覆盖成果，未执行 `git restore`/`git reset`。

## 1. W-01~W-12 验收矩阵（历史：2026-11-21 第 3 轮）

| 编号 | 验收要求 | 本批实现与证据 | 状态 |
|---|---|---|---|
| W-01 | 真实独立 Worker 注册 | 已修 daemon/API 扁平契约；`scripts/stage1_worker_e2e_check.py` 改为独立中央进程 + 独立 daemon 进程；本环境未执行 | `[待验证]`（独立进程 HTTP） |
| W-02 | 心跳在线与超时离线 | 实例心跳、离线扫描、心跳缺口保守超限；服务层在线/离线实测；独立进程 HTTP 未执行 | `[待验证]`（独立进程 HTTP） |
| W-03 | 有效租约 | 获取租约自动创建 pending Attempt、epoch=1、单主校验；Attempt/任务执行仅租约持有 Worker 可写 | `[实测]`（服务层） |
| W-04 | 并发重复租约拒绝 | 4 线程 barrier 并发获取；1 成功、3 `lease_conflict`；实例单主约束 | `[实测]`（服务层并发） |
| W-05 | 过期撤销拒写 | 直接 renew/写入（不先 list）触发独立提交扫描后拒绝；重开 DB 验证 offline/revoked/rejected | `[实测]`（服务层重启） |
| W-06 | 旧 Revision 拒写 | 修订更新撤销旧租约；旧租约 attempt 推进与任务执行转换均被拒 | `[实测]`（服务层） |
| W-07 | 中央重启数据/租约/审计 | 同进程 SQLite 重开已实测；独立 central 进程停止/重启脚本已实现但未执行 | 部分 `[待验证]`（独立进程） |
| W-08 | 身份跨项目资源拒绝 | 非项目成员租约 403；普通成员 Worker 列表按项目过滤，跨项目 403 | `[实测]`（服务层） |
| W-09 | 浏览器创建/修改/筛选/历史/详情 | 三主视图、筛选、历史/详情；DOM 测试已实现，Playwright 安装/执行被拒 | `[待验证]`（浏览器） |
| W-10 | 真实 Worker GUI 上下线 | Worker 主视图；DOM 测试含真实 daemon 暂停/恢复/下线，未执行 | `[待验证]`（真实链路） |
| W-11 | 手机登录/导航/任务/Worker 无关键溢出 | 900/560px 响应式、导航横向滚动、单列布局；静态检查通过；真机未实测 | `[待验证]`（真机） |
| W-12 | 原 TEST01-10 + 权限/并发/迁移/持久化回归 | `stage1_checks` TEST-01~09、unittest 25、服务 21 + 安全 9、daemon 5、GUI 静态 1、文档 1 通过；TEST-10 与 HTTP/独立进程/DOM 未执行 | 部分 `[待验证]` |

### 1.1 第 1 轮返工记录（Grok 审查退回 9 项）

| # | 缺陷 | 修复与回归测试 | 状态 |
|---|---|---|---|
| 1 | daemon 读取嵌套契约，假客户端遮蔽 | daemon 改读扁平 `id` / `instance_id`；FakeClient 改平铺；e2e 改独立进程 | `[实测]` 单元；独立进程 `[待验证]` |
| 2 | `test_ledger` 仍走旧 attempts | 改为实例注册 + 租约 + `X-Lease-*` 并发；旧入口断言 409 `lease_required` | `[待验证]`（ASGI 未执行） |
| 3 | attempt.transition 缺 owner | 校验 lease 所属 Worker owner + 实例 online；新增 agent 冒用 403 测试 | `[实测]` 服务层 |
| 4 | 旧 worker heartbeat 可伪造 | 服务层废止写口，固定 409 `worker_heartbeat_deprecated`；新增负向测试 | `[实测]` 服务层 |
| 5 | 实例上报可抬高硬限、缺指标不超限 | 服务端逐项取更严限制；缺失/非法/负数/NaN/inf 保守超限；slots 夹紧；并发注册保持单在线；不声称 OS 级隔离 | `[实测]` 服务层 |
| 6 | sweep 只 close 不 commit；旧 boot 可复活 | list/get 纳入事务；新 boot 同事务下线旧实例并撤租；重开 DB/renew/旧 boot 测试 | `[实测]` 服务层 |
| 7 | 任务执行转换绕过租约 | 执行类转换要求当前 Revision 活跃租约、Attempt 推进；**仅租约持有 Worker 可写**，supreme/developer/agent 均拒绝；修订撤销后拒绝；并发 CAS | `[实测]` 服务层 |
| 8 | GUI 第三视图为伪群聊、Worker 塞侧栏 | 三主视图改为工作台/任务中台/Worker 管理；普通成员按项目只读；创建表单高级折叠；动态动作 | `[实测]` 静态；浏览器 `[待验证]` |
| 9 | CORE 映射/时点/SHA 文档错误 | 按 Master PRD 纠正 CORE-001/003/004/005/012/015；改为时点事实；补全 SHA | `[实测]`（文档） |

### 1.2 第 2 轮返工记录（Grok 复审退回 9 项）

| # | 缺陷 | 根因修复 | 回归测试 |
|---|---|---|---|
| 1 | 非法资源限制被静默丢弃 | `_validate_limits` 严格拒绝 NaN/inf/负数/字符串/bool/未知键/越界；Worker 与实例注册前拒绝，`0` 为合法值；拒绝写独立审计，不落半行 | `test_worker_safety_round2.py`、`test_worker_http_round2.py` `[实测]` 服务层 |
| 2 | 直接 renew/写入不扫描离线，事务回滚丢事实 | 写前独立提交 `_sweep_committed`；写事务重新校验 lease/实例；拒绝审计单独提交；重开 DB 验证 offline/revoked/rejected | `test_direct_renew_rejected_after_offline_and_persisted`、`test_direct_attempt_write...` `[实测]` |
| 3 | 旧 boot 可 resume，出现双 online | 当前实例由持久化 `started_at` 推导；resume/heartbeat/renew/lease/write 统一拒绝 `instance_superseded`；新旧 boot 测试 | `test_superseded_instance_cannot_resume_or_heartbeat` `[实测]` |
| 4 | TEST06 重复 `exec-worker-{project_id}` 导致 409 | `execution_lease` 的 worker 名称/boot 加入 `key_prefix`；保留唯一约束与验收断言 | `tests/stage1/test_ledger.py`（ASGI 未执行） |
| 5 | e2e 主机已用内存 13354 超过 8192 | 第3轮改为 host/process 分离指标：硬限比较 host 已用/可用，process 仅可观测；e2e 按实际 host 已用+余量设置隔离上限 | `resources.py`、daemon 单元；e2e 未执行 |
| 6 | 子 PRD 仍写团队群聊；SHA 截断 | 统一为工作台/任务中台/Worker 管理；报告与子 PRD 基线 SHA 补全 40 位 | `verify_stage0` `[实测]` |
| 7 | 缺独立 central 停止/重启 W07 | 新增 `scripts/stage1_central_restart_check.py`：三次独立 central 进程、同一 SQLite、旧资格拒绝与持久化审计 | `[待验证]`（本环境拒绝启动子进程） |
| 8 | 桌面/手机 DOM 未测 | 新增 `tests/stage1_gui_v02/test_gui_v02_dom.py`（Playwright + msedge + 独立 central/daemon）；本环境 Playwright 安装被拒 | `[待验证]`（依赖/执行被拒） |
| 9 | 执行转换对 developer/supreme 豁免 owner | 删除宽角色豁免；Attempt/任务执行事实仅租约持有 worker_service 可写；developer/supreme/agent 负向测试；GUI 执行动作仅 worker_service 显示 | `test_task_execution_transition_requires_lease_owner`、HTTP 安全测试 `[实测]` 服务层 |

### 1.3 第 3 轮返工记录（Grok 复审退回 A–G）

| 项 | 缺陷 | 根因修复 | 回归/状态 |
|---|---|---|---|
| A | 资源缺省/仅 CPU 绕过 | Worker 权威限制必填 `memory_mb`；有 memory 时缺失 CPU 由服务端补有限默认 100；`{}`/null/仅 CPU 拒绝；实例缺省只能继承，不能取消或抬高 | `test_memory_only_worker_gets_finite_cpu_default_and_inherits`、`test_instance_limits_only_tighten_authoritative_worker`、HTTP 同名测试 `[实测]` 服务层 |
| B | 进程 RSS 替代主机资源，掩盖设备不足 | `resources.py` 分离 `host_*` 与 `process_*`；硬限比较 host 已用/可用/CPU；e2e 隔离配置按 host 已用+余量设限，故意超限仍用模拟输入测试 | daemon `test_collect_metrics_separates_host_and_process_usage` `[实测]`；e2e 被拒 |
| C | HTTP renew 期望错误码不确定 | 拆为“实例在线但 lease 过期”和“实例离线先撤租”两项，分别断言 `lease_expired` / `lease_revoked`、DB 状态与审计 | `test_lease_expiry_while_instance_stays_online`、`test_offline_revokes_lease_before_ttl`（HTTP 未执行） |
| D | 心跳写回无 CAS | 心跳与实例状态写入加 `version+status` 条件，冲突返回 `instance_state_conflict`；并发 heartbeat vs 新 boot 测试 | `test_concurrent_heartbeat_cannot_revive_superseded_instance` `[实测]` |
| E | SHA 仍 39 位 | 用 `git rev-parse` 值修正为 `51c4b881db5509dc7d9d8457ec9823b0138546cf`；新增长度/等值断言 | `test_doc_contract.py` `[实测]` |
| F | 重启只验证新 boot 拒绝，未验证超时/不确定资格 | 重启脚本增加：有效租约跨重启保留；`offline_seconds=0` 重启后超时实例离线、撤租、旧写入拒绝与审计 | `stage1_central_restart_check.py`（已被拒，未执行） |
| G | DOM 整模块 skip | DOM 测试已补桌面/390 手机独立登录、真实 daemon 停心跳超时 UI、创建修改筛选历史 Worker；本机无 Playwright/安装被拒 | `[待验证]`，不以 skip 标通过 |

## 2. 变更文件

### 新增

- `migrations/003_worker_leases_v02.sql`
- `control_plane/worker/__init__.py`
- `control_plane/worker/client.py`
- `control_plane/worker/daemon.py`
- `control_plane/worker/resources.py`
- `control_plane/worker/__main__.py`
- `tests/stage1_worker/__init__.py`
- `tests/stage1_worker/conftest.py`
- `tests/stage1_worker/test_worker_registration.py`（真实 HTTP）
- `tests/stage1_worker/test_worker_lease.py`（真实 HTTP）
- `tests/stage1_worker/test_worker_restart.py`（真实 HTTP）
- `tests/stage1_worker/test_worker_http_security.py`（真实 HTTP 安全回归）
- `tests/stage1_worker/test_worker_service.py`（服务层，已执行）
- `tests/stage1_worker/test_worker_safety_round2.py`（第2轮安全/重开 DB，已执行）
- `tests/stage1_worker/test_worker_http_round2.py`（HTTP 负向，未执行）
- `tests/stage1_worker/test_worker_daemon_unit.py`（单元，已执行）
- `tests/stage1_gui_v02/test_gui_v02_contract.py`（静态契约，已执行）
- `tests/stage1_gui_v02/test_gui_v02_dom.py`（Playwright 真实 DOM，未执行）
- `scripts/stage1_central_restart_check.py`（独立 central 三次进程 W07，未执行）
- `scripts/stage1_worker_e2e_check.py`（独立中央进程 + 独立 Worker daemon 进程，未执行）
- `scripts/stage1_worker_lease_service_check.py`（服务层，已执行）
- `scripts/stage1_gui_v02_e2e_check.py`（静态，已执行）
- `docs/stage1/07-sub-prd-worker-lease-gui-v02.md`
- `docs/stage1/08-worker-lease-api-contract.md`
- `docs/reports/stage1-worker-gui-v02-report.md`（本文件）

### 修改

- 旧迁移 `001_initial.sql`、`002_ledger_v01.sql` 未改，校验和不变；本批仅新增 `003`。
- `control_plane/models.py`：`Worker.owner_actor_id`、`WorkerInstance`、`ExecutionLease`、`WorkerHeartbeat.instance_id`、`ExecutionAttempt.worker_instance_id/lease_epoch`。
- `control_plane/schemas.py`：实例注册/心跳、租约创建/续约/释放/撤销请求体。
- `control_plane/service.py`：实例/租约领域逻辑、严格资源限制、写路径扫描持久化、当前实例约束、执行事实 owner 校验、旧 Attempt 入口关闭。
- `control_plane/worker/resources.py`：当前硬限使用主机 CPU、主机内存已用/可用与临时分区磁盘；daemon 进程 RSS/CPU 仅用于可观测性。第 2 轮曾使用进程口径，第 3 轮已恢复主机口径。
- `control_plane/api.py`：实例/租约路由、`X-Lease-Id` / `X-Lease-Epoch`、环境变量注入、启动扫描。
- `control_plane/web/index.html`、`styles.css`、`app.js`：GUI V0.2。
- `scripts/stage1_checks.py`：迁移数 3；并发 Attempt 测试改为租约 + `X-Lease-*` 流程；注册检查用实例。
- `tests/stage1/test_ledger.py`：旧 attempts 并发改为实例 + 租约 + `X-Lease-*`；新增旧入口 409 断言。
- `tests/stage1/test_ledger.py`：旧 attempts 并发改为实例 + 租约 + `X-Lease-*`；worker 名称/boot 加入 `key_prefix` 隔离；执行转换改为租约持有 Worker。
- `tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`：迁移数期望改为 3。

## 3. 能力与证据

| 能力域 | 实现 | 证据 |
|---|---|---|
| Worker 实例注册/查询 | `POST/GET /workers/{id}/instances`、`GET /worker-instances/{id}` | `test_worker_service.py`、`stage1_worker_lease_service_check.py` `[实测]` |
| 实例心跳/指标 | `POST /worker-instances/{id}/heartbeats` | 同上 `[实测]` |
| 暂停/恢复/下线 | pause/resume/offline 端点与租约撤销 | `test_worker_service.py`、静态契约 `[实测]` |
| 硬限 | 管理端上限权威、实例逐项取严；缺失/非法指标保守超限；撤销租约、需 resume | `test_worker_service.py` `[实测]` |
| 离线扫描 | `offline_seconds`、list/get 事务内持久化、租约撤销 | `test_worker_service.py`、服务脚本 `[实测]` |
| 单主租约 | 任务/实例部分唯一索引 + 事务校验 | `test_worker_service.py`、迁移 `[实测]` |
| epoch/旧租约 | `stale_epoch`、`lease_revoked`、`lease_expired` | `test_worker_service.py` `[实测]` |
| Attempt 自动创建 | 获取租约同事务创建 pending Attempt | `test_worker_service.py` `[实测]` |
| Attempt 推进鉴权 | 校验 lease owner + 实例在线；agent 冒用 403 | `test_worker_service.py` `[实测]` |
| 旧写入口关闭 | `POST /tasks/{id}/attempts` 409；Worker 级心跳 409；执行类任务转换要求租约 | `test_worker_service.py` `[实测]`（服务层） |
| 修订变更撤销旧租约 | `revision_superseded`；旧租约不能推进 Attempt 或任务执行 | `test_worker_service.py` `[实测]` |
| Worker 守护进程 | 注册、心跳、退避、暂停、优雅下线；扁平 API 契约 | `test_worker_daemon_unit.py` `[实测]`（fake client） |
| 项目级 Worker 可见性 | 普通成员按 `project_id` 只读；跨项目 403；写操作仍 owner | `test_worker_service.py` `[实测]` |
| GUI 三主视图/Worker 管理/筛选/深色/键盘 | 工作台、任务中台、Worker 管理；创建高级折叠；动态动作 | `test_gui_v02_contract.py`、静态脚本 `[实测]`（静态） |
| 独立进程 HTTP 链路 | 独立 central + 独立 daemon 子进程 + 随机 loopback + 临时 DB | `[实测]`（接管验证 exit0；第 5 轮复核通过，见第 0、5 节） |
| 浏览器 DOM 交互 | Playwright | `[待验证]`（未安装） |

## 4. 实际执行命令与结果（历史：2026-11-21 第 1–3 轮）

本表保留当轮执行结果及拒绝记录；当前命令退出码见第 0 节，不将当轮“未执行”沿用为当前状态。

| # | 命令 | 退出码 | 关键输出 |
|---|---|---|---|
| 1 | `python -m py_compile control_plane/api.py control_plane/service.py control_plane/models.py control_plane/schemas.py control_plane/__main__.py control_plane/worker/client.py control_plane/worker/daemon.py control_plane/worker/resources.py scripts/stage1_worker_e2e_check.py scripts/stage1_gui_v02_e2e_check.py tests/stage1_worker/conftest.py tests/stage1_worker/test_worker_registration.py tests/stage1_worker/test_worker_lease.py tests/stage1_worker/test_worker_restart.py tests/stage1_gui_v02/test_gui_v02_contract.py` | 0 | 无输出 |
| 2 | `node --check control_plane/web/app.js` | 0 | 无输出 |
| 3 | `python scripts/stage1_checks.py` | 0 | `PASS TEST-01` … `PASS TEST-09` |
| 4 | `python scripts/verify_stage0.py` | 0 | `结果: PASS`（10 项） |
| 5 | `python -m unittest discover -s tests -v` | 0 | `Ran 25 tests` / `OK` |
| 6 | `python -m pytest tests/stage1_worker/test_worker_service.py -q` | 0 | `21 passed` |
| 6b | `python -m pytest tests/stage1_worker/test_worker_safety_round2.py -q` | 0 | `6 passed` |
| 7 | `python -m pytest tests/stage1_worker/test_worker_daemon_unit.py -q` | 0 | `4 passed` |
| 8 | `python -m pytest tests/stage1_gui_v02/test_gui_v02_contract.py -q` | 0 | `1 passed` |
| 9 | `python -m pytest tests/stage1_worker/test_worker_service.py tests/stage1_worker/test_worker_safety_round2.py tests/stage1_worker/test_worker_daemon_unit.py tests/stage1_gui_v02/test_gui_v02_contract.py tests/stage1_worker/test_doc_contract.py -q -p no:cacheprovider` | 0 | `37 passed` |
| 10 | `python scripts/stage1_worker_lease_service_check.py` | 0 | 10 个 `PASS`，`{"status": "ok"}` |
| 11 | `python scripts/stage1_gui_v02_e2e_check.py` | 0 | 静态契约 `ok`；`browser_dom: "[待验证] playwright not installed"`（**不是 e2e**） |
| 12 | `python scripts/stage1_worker_e2e_check.py` / `stage1_central_restart_check.py` | 拒绝 | 沙箱拒绝启动独立进程，未执行 |
| 13 | `python -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage1_gui_v02` | 拒绝 | 沙箱拒绝 ASGI/HTTP 测试 |

## 5. 未验证项与阻塞

### 5.1 当前状态（2026-11-21 接管收尾 / Grok 第 5 轮）

| 项 | 当前状态与证据 |
|---|---|
| 服务、ASGI/HTTP 与静态检查 | `[实测]` 完整 pytest 中 90 项通过；不能再称 HTTP 未实测 |
| 独立 Worker / 中央进程、重启 | `[实测]` 两个进程脚本 exit0；Grok 第 5 轮亦回报通过；限同机隔离 SQLite/loopback |
| W09 浏览器任务管理 | `[待验证]` 缺 Playwright，DOM 未运行 |
| W10 真实 Worker GUI | `[实测]` Worker 的 HTTP/进程链路；`[待验证]` GUI 真实上下线/心跳超时呈现 |
| W11 手机 | `[待验证]` 390 宽独立登录脚本尚无 DOM 结果；无真机结论 |
| W12 完整回归 | `[实测]` 完整 pytest exit1：90 passed，2 errors；错误均为缺 Playwright 的 1440/390 setup；不得将 90 passed 表述为整套通过 |

只读环境核对：`[实测]` 当前工作树 Python 的 `importlib.util.find_spec('playwright')` 返回 None。项目根目录和本 worktree 均未发现 `.venv/Lib/site-packages/playwright`、`node_modules/playwright`、`node_modules/@playwright/test` 或 `.cache/ms-playwright`。本机已安装 Edge 可执行文件存在；只确认文件存在，未启动浏览器，不等于当前沙箱允许无头运行。未搜索或借用其他项目、私人目录的解释器/登录态，也未修改环境。

此前拒绝的证据边界：`[文档依据·未实测]` 第 3 轮报告记录“项目局部 pip install playwright 被沙箱拒绝”，并记录 Edge 无头 crashpad “拒绝访问 0x5”。现有报告与本人历史聊天没有安装命令的完整原始审批拒绝文本，无法确认是网络、写路径、子进程还是审批策略导致；0x5 属于历史浏览器启动问题，不能当作安装被拒的根因。保留第 5.2 节原记录，不编造自动审查理由。

精确最小解除条件：由有权限者提供/批准在本 worktree 当前测试解释器可导入的 Python Playwright 及依赖；现有测试固定 `chromium.launch(channel="msedge", headless=True)`，因此还须允许该解释器通过 Playwright 启动现有 Edge、其驱动/子进程及必要临时写入。无需另装 Chromium，也无需新增公网端口或修改生产服务。若审批要求明确路径，应先取得原始拒绝日志，再仅申请被拒的必要范围。具备这些条件后执行 `python -m pytest -p no:cacheprovider tests/stage1_gui_v02/test_gui_v02_dom.py -v`，两种宽度均通过后再跑完整 pytest 判定 W12；本轮未重试安装、浏览器启动或绕过拒绝。

### 5.2 历史阻塞记录（2026-11-21 第 3 轮，非当前结论）

| 项 | 状态 | 原因 |
|---|---|---|
| `python -m pytest -p no:cacheprovider tests/stage1_worker`（含 HTTP 用例） | `[待验证]` | 本环境未执行；Grok 审查环境曾报 40 passed/3 failed，本轮已修契约但未复跑 |
| `tests/stage1_worker/test_worker_registration.py`、`test_worker_lease.py`、`test_worker_restart.py`、`test_worker_http_security.py` | `[待验证]` | 含 uvicorn/loopback；“HTTP 未实测” |
| `python scripts/stage1_worker_e2e_check.py`（独立中央 + 独立 daemon 进程） | `[待验证]` | 沙箱拒绝启动独立进程；脚本已改为独立子进程 |
| `python scripts/stage1_central_restart_check.py`（独立 central 停止/重启 W07） | `[待验证]` | 沙箱拒绝启动独立进程；脚本已实现三次独立进程与同库校验 |
| `tests/stage1_gui_v02/test_gui_v02_dom.py`（Playwright 桌面 + 390x844） | `[待验证]` | 项目局部 `pip install playwright` 被沙箱拒绝；测试已实现真实 central/daemon + msedge |
| `python -m pytest tests/stage1/test_gui.py`、`tests/stage1/test_restart.py` | `[待验证]` | ASGI 测试未执行；迁移期望已同步为 3 |
| 浏览器 DOM / 响应式截图（桌面 + Android 尺寸） | `[待验证]` | 本机 Edge 存在，但无头启动被环境拒绝（crashpad `拒绝访问 0x5`）；Playwright 未安装 |
| 跨物理机断电接力 | `[暂不可行]` | 同机双进程不能替代跨物理机 |
| 真实群聊 | `[需开发]` | 本轮已移除伪群聊；三主视图为工作台/任务中台/Worker 管理 |

## 6. 风险与后续

1. SQLite 单写者：多 Worker 高并发前需评估 PostgreSQL、备份/RPO。
2. 租约过期/实例离线在写路径先独立提交扫描事实，再在写事务内重新校验；无独立后台定时器。
3. 当前硬限比较主机 CPU、主机 RAM 已用量及临时采样分区磁盘已用量，host/process 指标分离，daemon RSS/CPU 仅用于可观测性；首次 host CPU 使用 0.1 秒有效采样。`psutil` 缺失会缺少主机指标（可能仍有静态 slots），服务端保守拒绝资源准入。四维配置不全不能获租约，slots 按活跃租约计数；未实现 OS 级硬隔离。第 2 轮曾使用 daemon RSS/CPU，其历史记录保留，不能作为当前口径。
4. 本轮已移除伪群聊；群聊/消息持久化仍为 `[需开发]`，不属于本批 W-09~W-11。
5. 执行类任务转换仅允许租约持有 worker_service 写入；developer/supreme 人工执行覆盖需另立治理接口与审计，本批 `[需开发]`。
6. W01/W02/W07 已有独立进程 HTTP/重启实测；W03–W08 的证据边界见第 0 节。W09–W11 仍缺真实 DOM；W10 的 HTTP 链路通过不能替代 GUI 验收。W12 完整 pytest exit1（另记 90 passed、2 个环境错误），仍未全绿。Grok 第 5 轮代码只读通过不解除上述环境阻塞，不等于真机或发布验收。

## 7. 审查入口

- 子 PRD：`docs/stage1/07-sub-prd-worker-lease-gui-v02.md`
- API 契约：`docs/stage1/08-worker-lease-api-contract.md`
- 迁移：`migrations/003_worker_leases_v02.sql`
- 服务层：`control_plane/service.py`、`control_plane/api.py`
- Worker：`control_plane/worker/`
- GUI：`control_plane/web/`
- 测试：`tests/stage1_worker/`、`tests/stage1_gui_v02/`
- 脚本：`scripts/stage1_worker_lease_service_check.py`、`scripts/stage1_worker_e2e_check.py`、`scripts/stage1_gui_v02_e2e_check.py`

审查者只需只读证据，无需复现代理环境。
