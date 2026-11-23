# 阶段 1 子 PRD：单真实 Worker + 持久化安全租约 + GUI V0.2

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.2（工作副本） |
| 状态 | 执行中 / 待独立审查 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| 继承基线 | `docs/stage1/01-sub-prd-control-plane.md`、`02-architecture.md`、`03-api-contract.md`、`06-sub-prd-ledger-v01.md` |
| 分支 | `feat/stage1-worker-lease-gui-v02` |
| 基线 SHA | `51c4b881db5509dc7d9d8457ec9823b0138546cf` |
| 隔离工作树 | `.runtime/worktrees/stage1-worker-lease-gui-v02` |
| 本批主责 | 执行 Agent（本仓工作副本）；独立审查 Grok |

## 1. 目标与真实问题

- 用户问题：V0.1 账本允许在没有 Worker 实例和租约的情况下创建 Attempt；旧 Worker 或旧修订可能覆盖新结果；GUI 只有单一任务列表视图，无法区分个人工作台、任务中台与 Worker 管理。
- 期望结果：同一时刻每个任务最多一个活跃租约、每个 Worker 实例最多一个活跃租约；租约带 epoch 与过期时间；Worker 实例可注册、心跳、暂停、恢复、下线；GUI 提供个人工作台 / 任务中台 / Worker 管理三主视图。
- 为什么现在做：阶段 1 的退出证据要求“真实 Worker 注册/心跳 + GUI 可操作 + 状态持久化”；阶段 2 的闭环必须建立在租约和实例事实之上。
- 不做的后果：多个 Worker 可并发写同一任务；重启后无法判断谁仍持有执行权；GUI 展示的“进行中”无法对应真实执行者。

## 2. 范围与非目标

### 2.1 本次范围

- `migrations/003_worker_leases_v02.sql`：只增迁移，新增 `worker_instances`、`execution_leases`、实例/租约索引与 Attempt 快照字段。
- 服务层：Worker 归属、实例注册/心跳/暂停/恢复/下线、心跳硬限检查、离线扫描、租约获取/续约/释放/撤销、epoch 拒绝、Attempt 自动创建、旧写入口关闭、修订变更撤销活跃租约。
- HTTP API：实例与租约端点，`X-Lease-Id` / `X-Lease-Epoch` 头。
- Worker 守护进程：Token 登录、注册实例、周期心跳、资源指标、优雅下线、重启后重新注册。
- GUI V0.2：个人工作台 / 任务中台 / Worker 管理三主视图、普通/高级筛选、搜索、深浅色、响应式、键盘快捷键；群聊不在本批范围。
- 测试与脚本：真实 HTTP + 临时 SQLite + 随机 loopback 端口；静态 GUI 契约检查。

### 2.2 明确非目标

- 不实现阶段 2 的完整调度、模型调用、Git/PR/CI 闭环、跨物理机接力。
- 不实现真实群聊、消息持久化、WebSocket 或通知。
- 不修改 `001_initial.sql` / `002_ledger_v01.sql`、`Plan/` 基线、远端 `main`。
- 不引入付费模型、公网监听、Tailscale/Funnel、系统权限修改。
- 不把同机双进程结果表述为跨物理机实测。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/models.py`、`service.py`、`schemas.py`、`api.py`、`__main__.py`。
- `control_plane/worker/`（新增守护进程）。
- `control_plane/web/`（GUI V0.2）。
- `tests/stage1_worker/`、`tests/stage1_gui_v02/`、`scripts/stage1_worker_e2e_check.py`、`scripts/stage1_gui_v02_e2e_check.py`。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、测试员受限 | 实例/租约动作沿用 `ACTION_ROLES` 与项目成员检查；Worker 增加 owner 校验 |
| 账本与状态语义 | 唯一事实源、TaskRevision、旧租约失效 | 租约与实例写入同一 SQLite 事务；修订变更撤销旧租约；epoch 拒绝旧租约 |
| Git 与合并 | 独立 Worktree/分支、基线 SHA、M 分级 | 在隔离工作树内开发；不改 PR2/`main`；不推送 |
| 独立验收 | 工部不得自批，刑部独立证据 | 交付只读证据，审查由独立方执行 |
| 模型与额度 | D1–D4 准入、账号授权、未知额度不当无限 | 本批不调用任何模型 |
| GUI / 视觉 | 御金×石墨黑、状态语义独立于品牌色 | 沿用 `#C4A052` / `#202428` / `#F7F7F5`；状态用独立语义色 |
| 安全与隐私 | 不记录长期密钥、最小权限、审计 | Token 仅内存/sessionStorage；日志不打印 Token；关键动作写审计 |
| 资源硬限 | CPU/RAM/磁盘/并发上限、可暂停共享 | 心跳携带指标；超限标记 `resource_exceeded` 并撤销租约，恢复需显式 resume |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| `psutil` 可用于采集 CPU/内存/磁盘 | `[实测]`（本机导入成功） | 缺失/非法指标对已声明上限保守判为 `resource_exceeded`，需显式 resume |
| `uvicorn` / `httpx` 可用于真实 loopback HTTP 测试 | `[实测]`（版本读取成功） | 退回 ASGI 测试并标注“HTTP 未实测” |
| Playwright / 浏览器可用于 DOM 验收 | `[待验证]`（未安装） | 仅做静态 DOM 契约；DOM 交互标 `[待验证]` |
| 同一 SQLite 支持部分唯一索引 | `[实测]`（迁移执行） | 失败则改为事务内互斥校验并记录 |
| 同机双进程可模拟 Worker 重启 | `[实测]` | 不得表述为跨物理机断电恢复 |

## 5. 功能与流程

### 5.1 正常路径

1. 最高治理者创建 `worker_service` 身份与 Worker 记录，并授予项目 `worker_service` 成员关系。
2. Worker 守护进程以 `worker_service` Token 注册实例（`boot_id` 幂等），开始周期心跳。
3. 任务进入 `ready` 后，Worker 以实例身份获取租约；服务端在同一事务创建 `pending` Attempt、写入 `lease_epoch=1`。
4. Worker 通过 `X-Lease-Id` / `X-Lease-Epoch` 推进 Attempt：`pending → running → succeeded/failed/cancelled`。
5. 结束时租约自动 `released`；Worker 停机时实例 `offline`。

### 5.2 失败与返工路径

- 失败条件：缺租约头、epoch 过期、租约已撤销/过期、实例离线、任务或修订不匹配。
- 证据：API 返回稳定 `error.code`；`audit_events` 记录租约获取/续约/释放/撤销与实例状态。
- 返工责任与次数上限：按阶段 1 任务计划，不新增返工闭环。
- 复验方式：同一租约场景重放并检查错误码与审计。

### 5.3 异常恢复路径

- Worker 离线 / 断电：心跳超过 `offline_seconds` 后实例 `offline`，活跃租约 `revoked(worker_offline)`；Worker 重启以新 `boot_id` 注册新实例。
- 租约失效：过期扫描将租约置 `expired`；旧 epoch 请求返回 `stale_epoch`。
- 权限或资源撤销：暂停/资源超限立即撤销该实例活跃租约；恢复需 `resume`。
- 中央不可用：Worker 心跳失败进入退避；不产生第二套本地状态。

## 6. 验收标准

### 6.1 功能验收

- [x] Worker 实例注册幂等，重复 `boot_id` 不产生重复实例。`[实测]`（服务层）
- [x] 心跳更新实例状态与指标，并写入审计。`[实测]`（服务层）
- [x] 暂停阻止心跳，恢复后心跳恢复。`[实测]`（服务层）
- [x] 超过硬上限标记 `resource_exceeded` 并撤销活跃租约。`[实测]`（服务层）
- [x] 离线实例被扫描为 `offline`，其租约被撤销。`[实测]`（服务层）
- [x] 同一任务同时最多一个活跃租约；同一实例同时最多一个活跃租约。`[实测]`（服务层，含 4 线程并发）
- [x] 租约获取自动创建 Attempt，`epoch` 单调递增。`[实测]`（服务层）
- [x] 缺租约头、旧 epoch、已撤销租约均被拒绝。`[实测]`（服务层）
- [x] 旧 `POST /tasks/{id}/attempts` 入口返回 `lease_required`。`[实测]`（服务层）
- [x] 修订更新使旧租约 `revoked(revision_superseded)`。`[实测]`（服务层）
- [x] GUI 三视图、Worker 管理、普通/高级筛选、深色模式、键盘快捷键静态契约成立。`[实测]`（静态）
- [x] 实例不能抬高管理端硬限；非法配置 422 拒绝且不落库；`{}`/null/仅 CPU 拒绝，memory 缺省不视为无限制；缺失/非法指标保守超限；零值合法。`[实测]`（服务层）
- [x] 心跳写回使用 version+status CAS，旧读不能覆盖已提交失效状态。`[实测]`（并发）
- [x] Worker 级 heartbeat 写口废止，固定 409 `worker_heartbeat_deprecated`。`[实测]`（服务层）
- [x] Attempt 推进校验 lease 所属 Worker owner 与实例在线，同项目 agent 冒用 403。`[实测]`（服务层）
- [x] 任务执行转换要求当前 Revision 活跃租约并推进 Attempt；仅租约持有 Worker 可写，supreme/developer/agent 均拒绝。`[实测]`（服务层）
- [x] 新 boot 同事务下线旧实例并撤销租约；sweep 在写路径独立提交；旧 boot 心跳/resume/续租/写入均被拒。`[实测]`（服务层）
- [x] 直接 renew/写入（不先 list）也会持久化 offline/revoked 并拒绝；重开独立 session 可见。`[实测]`（服务层）
- [x] 普通成员 Worker 列表按项目过滤，跨项目 403。`[实测]`（服务层）
- [ ] 独立 central 停止/重启（W-07）`[待验证]`（脚本已实现，子进程被拒）
- [ ] 真实独立 Worker 注册与 HTTP 心跳（W-01/W-02）`[待验证]`
- [ ] 浏览器创建/修改/筛选/历史/详情（W-09）、真实 Worker GUI 上下线（W-10）、手机无关键溢出（W-11）`[待验证]`

### 6.2 异常 / 边界 / 负向验收

- [x] 无权限操作被拒绝并留痕。`[实测]`（跨项目租约 403）
- [ ] Worker 不可用时不在中央偷偷执行。`[待验证]`（真实 Worker 链路）
- [x] 旧 TaskRevision / 旧租约不能覆盖新结果。`[实测]`（服务层）
- [ ] 失败或受阻显示真实状态，不显示伪成功。`[待验证]`（浏览器 DOM）

### 6.3 工程证据标准

```text
Task ID → TaskRevision → ExecutionAttempt/租约 → WorkerInstance
```

- 测试命令：见交付报告“验证”一节。
- 证据路径：`tests/stage1_worker/`、`tests/stage1_gui_v02/`、`scripts/stage1_worker_e2e_check.py`、`scripts/stage1_gui_v02_e2e_check.py`。
- 审查者：Grok。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| W-01~W-12 定义已由治理者补齐，但外部网络/DOM/真机证据缺失 | W-01/W-02/W-09/W-10/W-11/W-12 仍为部分验证 | 执行 Agent / 审查者 | 下一轮验收 |
| Playwright 未安装 | 浏览器 DOM 交互未实测 | 执行 Agent | 后续批次 |
| SQLite 单写者 | 多 Worker 高并发需 PostgreSQL | 架构 | 阶段 2 前 |
| 同机双进程非跨物理机 | 断电接力未实测 | 执行 Agent | 阶段 2 |
| 群聊不在本批主视图 | 本批三主视图为工作台/任务中台/Worker；真实群聊未实现 | 产品 | 阶段 2 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 见同目录 API 契约与 `docs/reports/stage1-worker-gui-v02-report.md` |
| 测试与结果 | 服务层/单元/静态：`stage1_checks`、`verify_stage0`、`unittest` 25 项、worker 服务 21 + 安全 9 项、daemon 5 项、GUI 静态 1 项、文档 1 项通过；独立进程 HTTP/重启、TEST-10 与 DOM/真机 `[待验证]`（详见交付报告） |
| 合并链接 / SHA | 本批不推送、不合并、不建 PR；git add 被环境拒绝，当前未提交快照 |
| 未完成项 | W-01/W-02 独立进程 HTTP、W-09/W-10/W-11 浏览器/真机、TEST-10、跨物理机断电、真实群聊 |
| 阻塞原因 | Playwright 缺失；沙箱对部分测试命令的审批限制 |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.2 | 2026-11-21 | 执行 Agent | 初稿 | 本批实现与验收 |
| v0.3 | 2026-11-21 | 执行 Agent | 补齐 W-01~W-12 映射与并发/过期/重启/跨项目测试 | W-03~W-08 服务层实测 |
| v0.4 | 2026-11-21 | 执行 Agent | Grok 第 1 轮返工：契约、鉴权、硬限、sweep、执行转换、GUI 三视图、文档纠错 | 服务层回归 20 项；HTTP/DOM 待验证 |
| v0.5 | 2026-11-21 | 执行 Agent | Grok 第 2 轮返工：严格限制、写路径扫描、旧 boot 约束、TEST06 隔离、进程指标、W07 脚本、DOM 脚本、执行 owner | 32 项可执行测试通过；独立进程/DOM 待验证 |
| v0.6 | 2026-11-21 | 执行 Agent | Grok 第 3 轮返工：资源必填/默认、host/process 指标、HTTP 错误码拆分、心跳 CAS、SHA 断言、重启超时场景、DOM 脚本补强 | 37 项可执行测试通过；独立进程/DOM 待验证 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE 或经批准的正式变更
- [x] Master PRD 版本正确，未使用过期基线
- [x] 权限、项目隔离、预算与资源边界已确认
- [x] 非目标明确，未自行扩大产品范围
- [x] 正常、失败、异常路径均有可执行验收
- [x] 工程证据链可采集
- [x] 与生效 Master PRD 无硬约束冲突

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 执行 Agent | 待审查 | 2026-11-21 |
| 独立审查 | Grok | 未开始 | — |
| 治理批准（如需要） | 治理者 | 待定 | — |