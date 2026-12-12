# Phase 2 E2E-A/B/C 收口报告（P2-S5）

- 基线：`v2.2-migration`，起点 `f8df3dc7da8099ad9f87c29c454f22d3da130e79`（C11）。
- 契约：`docs/contracts/phase2-runtime-gui-p0-contracts.md` §5.3（及 §1–§4）。
- 性质：本报告只记录离线确定性模拟与合法宿主 linked Worktree 的本地实测；
  不把离线模拟 PASS 写为真实在线 Codex E2E-A PASS。

## 1. 严格区隔与证据口径

| 口径 | 状态 | 依据 |
| --- | --- | --- |
| 离线确定性全链（本地 Python JSONL 子进程 + 临时 SQLite） | `[实测]` | `tests/test_phase2_e2e_abc.py` E2E-A |
| 合法宿主 linked Worktree（`git worktree add`、`--git-common-dir`） | `[实测]` | E2E-A 源仓 HEAD 零污染断言 |
| 失败注入 → 证据返工 → 复验 | `[实测]` | E2E-B |
| 预算硬帽/未知用量/越权/三态取消 | `[实测]` | E2E-C |
| 真实在线 `codex exec` 全链（外网真实调用） | `[暂不可行]` / `[待验证]` | 未执行真实模型调用，仅探针 |
| HTTP 端到端（真实回环） | `[待验证]` | 本机沙箱 `WinError 10051` 阻断 |
| 外部分支保护 | `DEFERRED_TO_PHASE_6` | 不标 PASS |
| 容器层干净 `git init`（TD-P0-GIT-001） | `[暂不可行]` | 宿主 linked worktree 不冒充容器根治 |
| 真实浏览器 / 外网预览入口 | `[待验证]` | 未在本机执行 |

Codex 探针实测（隔离临时 HOME/USERPROFILE）：

- `codex --version` → `codex-cli 0.173.0-alpha.4.1`（exit 0）；
- `codex login status` → `Logged in using ChatGPT`（exit 0）；
- stderr 同时出现 `WARNING: proceeding, even though we could not create PATH aliases: 拒绝访问。 (os error 5)`。
- 该探针只证明二进制存在与登录态输出，**不证明真实在线调用成功**；真实 E2E-A 仍 `[暂不可行]`/`[待验证]`。

## 2. P2-S1..S5 契约覆盖映射

| 切片 | 契约条目 | 本报告覆盖 |
| --- | --- | --- |
| P2-S1（P2-RTR） | §1 scope_key/入队/领取/回奏 | E2E-A Router 入队 → 领取 → 授权 → 完成 → 回读 |
| P2-S2（P2-CTL） | §2 控制快路径/三态取消 | E2E-C 取消抢占修订 409 |
| P2-S3（P2-EXE） | §3 执行器/预算/Worktree/双角色 | E2E-A/B/C 全链与负向 |
| P2-S4（P2-GUI） | §4 DeliverySummary/风险/三层分离 | E2E-A/B 的 summary、机器角标、`DEFERRED_TO_PHASE_6` |
| P2-S5（E2E） | §5.3 E2E-A/B/C | 本报告与 `tests/test_phase2_e2e_abc.py` |

## 3. E2E-A（离线确定性 + 合法宿主 Worktree）

`[实测]` 步骤与断言：

1. 临时源仓 `git init` + 初始提交，经真实 `git worktree add -b feat/<key>` 建 linked Worktree；
   `git rev-parse --git-common-dir` 解析后等于源仓 `.git`。
2. `build_codex_cli_registry` 静态装配 `codex_cli` 槽位并 `MandatoryKernelGuard.verify_ready()`；
   `service.adapters.executors["codex_cli"]` 指向该适配器。
3. 执行前状态 `ready → running`；离线 JSONL 子进程产出 `runtime.started` / `process.spawned` /
   `test.completed` / `turn.completed`，`actual` 结算释放槽位。
4. linked Worktree 内真实改码并提交；源仓 HEAD 不变且源仓无 `artifact.txt`。
5. `git_deliveries` 登记；角色 B（tester）在 linked Worktree 真实运行测试通过并独立审查；
   同身份自审（提交者 governor）→ `self_acceptance_forbidden` 403。
6. CI `unit-test` 通过 → 受控合并（不同 actor）→ 构建签名 verified → `EnvironmentActiveRelease`
   活跃 staging 部署（非 R3）。
7. `DeliverySummary`：`gate.allowed=true`、`try_entry` 非空且与 `unavailable_reason` 互斥、
   `diff_stat.changed_files=2`、1 行机器角标无换行、`evidence_refs` 覆盖
   delivery/CI/review/merge/build/deployment、`external_branch_protection_status="DEFERRED_TO_PHASE_6"`。
8. `agent-activity` 返回当前动作与成果；Router 回奏事件 `done` 且 `task_id` 一致。
9. `git worktree remove --force` 清理，源仓 HEAD 仍为基线。

## 4. E2E-B（失败 → 证据返工 → 复验）

`[实测]`：

- 注入失败测试（`test.completed exit=1`）与 CI `failed`、审查 `failed`，并写入
  `self_claimed_available=True` 事件；`DeliverySummary` 仍不可用、`try_entry=None`、
  `unavailable_reason` 必填，受控合并被拒绝。
- 返工：`reopen → ready`、创建修订 2、重签 Mandate、停旧 Agent Instance、
  新开绑定新 Mandate 的 Agent Instance 与会话、重新租约与执行器成功结算、在新修订登记交付；
  全程断言旧实例 `bound_mandate_id` 保持旧 Mandate 不变。
- 角色 B 复测通过、复审通过、CI 通过、活跃部署对齐；`DeliverySummary` 复验通过，
  `source_revision.revision_no=2`，同一任务两条 CI 证据哈希均保留且互不相同。

## 5. E2E-C（预算/未知/越权/取消）

`[实测]`：

- `enforce_token_cap=1` + `unenforceable` → `budget_bound_unenforceable`(409)，
  适配器零启动、零预算预留残留。
- 已派发后超时树杀 → `usage_kind="unknown"`、`conservative_held`（1000 tokens）、
  后续预留被 `budget_conservative_hold_blocked`(409) 阻断；
  缺证据对账 `reconciliation_evidence_required`(422)，补齐哈希证据后 `reconciled_released`。
- WORKER 越权（含不存在 task ID）与跨项目访问 → 403，适配器零启动（零偷跑）。
- 三态取消期间创建修订 → `task_cancel_preempts_revision`(409)，任务修订数不变。

## 6. 联调发现与最小修复（严格 TDD）

本轮仅 1 处真实产品代码修复：

| 缺口 | 红灯实测 | 最小修复 |
| --- | --- | --- |
| 执行器入口先 `_require` 后鉴权，WORKER 查不存在 task 返回 404（存在性探测） | `<redacted-tmp>/whale-p2-s5-e2e-1208-r2/logs/p2s5-r2-red-auth-probe.log`：E2E-C `AssertionError: 404 != 403`，`exit=1` | `run_codex_executor_turn` 在资源读取前调用 `_precheck_actor_type`，越权先 403 |

该预检保留，红灯日志已冻结；恢复该 1 行后 E2E-C 转绿，未弱化断言。

返工的另一处只为测试返工、不涉及产品代码：E2E-B 让新 Mandate 生效改走 Phase 1 正规生命周期，即
`create_revision` → 重签 Mandate → `transition_agent_instance` 停旧实例 → `spawn_agent_instance`（绑定新 Mandate）
→ `open_agent_session`（`mandate_id` 为新 Mandate）→ `acquire_lease`，并断言旧实例
`bound_mandate_id` 仍为旧 MND-1 未被篡改；未就地改写任何既有实例或预算信封的 `mandate_id`。

P2-EXE 既有 10 项用例回归全绿（`tests.test_phase2_executor_budget`，10/10 `OK`），未弱化任何断言。

## 7. 遗留硬边界

- 外部分支保护仍 `DEFERRED_TO_PHASE_6`，任何报告不得标 PASS。
- `TD-P0-GIT-001`（容器层干净 `git init`）保持延期；本报告仅证明宿主 linked Worktree 隔离，
  不构成容器根治。
- 真实在线 Codex E2E-A、真实 HTTP 回环、真实浏览器与外网预览入口仍 `[待验证]`/`[暂不可行]`。
- 本机沙箱 `OSError: [WinError 10051]` 阻断 ASGI 回环；HTTP 业务断言待原生去代理环境补跑。

### 7.1 P2-S1..S4 既往非阻断 P2 留档索引

以下为前序切片独立审查留档的非阻断 P2 观察，本切片未重复处置，统一索引备查：

- P2-S1：`P2-RTR-POS-01` 用例入队 2 条（契约示例 3 条），且未在测试中独立重算 `router_session_id` 哈希；代码派生公式已核对与契约一致。
- P2-S2：① 同一幂等键再次调用 `cancel_task_with_executor` 时仍会再调一次 `cancel_turn`，若二次回执 `terminated=False` 或残留非空会在已 `terminated` 态抛 422 而非回放首次成功快照（不回滚已落盘状态）；② `NEG-01` 锁住 409 与修订零落库，未单独断言独立事务写入的 `revision.create.rejected`/`task.update.rejected`。
- P2-S3：① `expected_base_sha` 仅在写事务前 `_verify_executor_turn_binding` 比对，未在 `_pre_write_check` 内重读 Worktree HEAD；② 正常退出 `wait_turn` 直接返回 `terminated=True` 与空 `residual_pids`，仅超时/取消独立探测子 PID；③ `CreateToolhelp32Snapshot` 失败时树发现退化为只杀已知 PID（存活探针本身 Fail-Closed）；④ `usage_kind="actual"` 时 `cost_micros` 固定记 0（与执行器计费不可观测及本切片默认 `bound_cost_micros=0` 一致）。
- P2-S4：`ci_checks` 的 `passed`/`failed`/`pending` 仅统计同名状态，`error` 等其余状态不计入 `failed`/`pending`（`all_passed` 仍严格 Fail-Closed，`try_entry` 保持关闭，属计数粒度缺口而非放行）。

## 8. 验证摘要

- `tests.test_phase2_e2e_abc` 非 HTTP 专项：3 项 `OK`（exit 0）。
- 全文件：4 项中 3 项 `OK`，唯一 error 为 HTTP 沙箱 `WinError 10051`。
- `scripts/stage1_checks.py`：9/9 PASS，exit 0。
- `scripts/verify_stage0.py`：PASS，exit 0。
- `scripts/verify_baseline_manifest.py`：PASS（0 项失败），exit 0。
- CI Ruff（4 项 E402 豁免）：All checks passed，exit 0。
- `git diff --check`：干净；`migrations/` 18 份零变更。
