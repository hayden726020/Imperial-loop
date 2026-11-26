# Hungerg 历史工程集成与待独立复审台账

## 0. 文档控制

| 项目 | 内容 |
|---|---|
| 日期 | 2026-11-25（2026-11-26 状态同步） |
| 授权 | 所有者《Hungerg 独立工程集成与合并专项指令 V2.0》 |
| 范围 | 仅集成已批准的 ST3-S1 至 ST7-S1 历史工程；不含 ST8 新功能 |
| 历史主线基线 | `6a6a46eb68d3805dc44081d857777fbaf4d2047b`（Batch-6 合并后、当时台账同步起点）；当前主线以 GitHub `main` 提交记录与 [README](../../README.md) 为准 |
| 审查状态 | Batch-2～Batch-6 的完整范围独立 PASS 未被证明，保持 `pending_independent_review`；集中复审仅覆盖 RW-01、RW-03 与未注册动作键默认拒绝三项缺陷，其合并与工程验证状态见 §9 与 [历史缺陷修复最终收口报告](historical-defects-final-closure.md) |
| 证据规则 | 未实际执行标 `[待验证]`；本地执行标 `[实测]`；历史记录标 `[文档依据·未实测]` |

本台账不证明产品刑部验收、正式发布、阶段关闭或跨物理机恢复。所有自动化测试、权限检查、安全门禁和迁移连续性检查仍为必需项。

### 0.1 后续状态更新（2026-11-26）

- `[实测]` Batch-2～Batch-6 的指定工程切片已分别随 PR #21（Stage 3）、#22（Stage 4）、#23（Stage 5）、#24（Stage 6）、#25（Stage 7）整批合入 `main`；Batch-6 台账随 PR #26 同步。本台账 §1–§6 的 Merkle/回归数字为当时检查点记录，不再表示“尚未合并”。
- `[实测]` 集中独立复审的三项缺陷已闭环并合入：RW-01 经 PR #27、RW-03 经 PR #28、未注册动作键默认拒绝经 PR #29，状态均为 `review_passed / merged / verified`（见 §9）。因此 §2.3、§3.3 中“需独立复审确认”的对应条目已有工程结论，但不扩展到各批次完整范围。
- `[实测]` PR #30 更新 README，PR #31 恢复 Stage 0 六份基线文档链接并同步收口台账；当前主线 CI Run `45767250307` 三个 Job 全 success。
- **审查范围边界**：`pending_independent_review` 表示原批次全部重点（§7 队列）尚未获得完整范围的独立 PASS；三项缺陷闭环不构成 Stage 3–7 整体独立验收通过，也不构成产品刑部验收或阶段关闭。D-01～D-04、O-01 继续保留为未决项（见 §9.4）。

## 1. 批次总览

| 批次 | 范围 | 来源尾提交 | 迁移 | 集成分支 | 当前状态 |
|---|---|---|---|---|---|
| Batch-2 | ST3-S1 → S2 → S3 | `1560f2aef88af019e2fd3a4a93565270d7561374` | 007、008 | `feat/hungerg-batch2-stage3-integration` | PR #21 已合并；Merge `b444da8`；合并后回归通过 |
| Batch-3 | ST4-S1 → S2 | `013dc60d7d1875814633405d2eacaf1e50ffe38f` | 009 | `feat/hungerg-batch3-stage4-integration` | PR #22 已合并；Merge `fad00ab`；合并后回归通过 |
| Batch-4 | ST5-S1 → S2 | `c808b46622d48f5677aec5033b98d715838fd4bf` | 010、011 | `feat/hungerg-batch4-stage5-integration` | PR #23 已合并；Merge `96bf194`；合并后回归通过 |
| Batch-5 | ST6-S1 | `b03bc7066ca9f89e50913aa603f70af0e37ce837` | 012 | `feat/hungerg-batch5-stage6-integration` | PR #24 已合并；Merge `2a370c7`；合并后回归通过 |
| Batch-6 | ST7-S1 | `0a1b1995921059ebee57a9852abde9045f680f16` | 013 | `feat/hungerg-batch6-stage7-integration` | PR #25 已合并；Merge `6a6a46e`；合并后回归通过；`pending_independent_review`（完整范围；三项缺陷收口见 §9） |

各来源尾提交均线性包含本批次此前切片；后续批次必须从当时最新 `origin/main` 新建独立工作树，按整批 `--no-ff` 合并，不改写来源历史。

## 2. Batch-2 阶段 3 收口记录

### 2.1 来源与提交

| 项目 | SHA / 结果 |
|---|---|
| ST3-S1 | `a6782b5ad640a7e1cb8012091b6a84584c71f46d` |
| ST3-S2 | `3fd48ed458a66aa1180cece0973216ef7ab765df` |
| ST3-S3 | `1560f2aef88af019e2fd3a4a93565270d7561374` |
| 历史整批合并 | `b0ec99b`（本地，父主线 `91b69e3`，父来源 `1560f2a`） |
| 兼容性修复 | `dcb5c6e`（ready 领取后掉线自动重入队） |
| 台账提交 | `8936853`、`04a4309` |
| PR | [#21](https://github.com/hayden726020/Imperial-loop/pull/21)，已合并 |
| PR CI Run | [`45643349002`](https://github.com/hayden726020/Imperial-loop/actions/runs/45643349002)（head `8936853`）与 [`45643908411`](https://github.com/hayden726020/Imperial-loop/actions/runs/45643908411)（最终 head `04a4309`），均三 Job 全绿 `[实测]` |
| 主线 Merge Commit | `b444da828d35044b4defb58f93d21980729f557a` |
| 合并后主线 CI | [`45646397381`](https://github.com/hayden726020/Imperial-loop/actions/runs/45646397381)，head `b444da8`，成功 `[实测]` |

### 2.2 本地验证 `[实测]`

| 命令 | 结果 |
|---|---|
| `git diff --cached --check` | exit 0 |
| `python -B scripts/verify_stage0.py` | PASS；扫描 128 份文本 |
| `python -B scripts/stage1_checks.py` | TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 25 tests，OK |
| CI 等价 Ruff 命令 | All checks passed |
| `python -B -m pytest -p no:cacheprovider tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue tests/stage1_worker/test_worker_daemon_unit.py -q --tb=short` | 62 passed |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage2 tests/stage2_admission tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_xingbu tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue -q --tb=short` | 合并前 208 passed，129.01s；合并后主线 208 passed，266.34s |

本机默认 `NO_PROXY` 含 httpx 无法解析的 IPv6 通配 Pattern，曾导致 27 项 Worker HTTP fixture 在建客户端时失败。仅在测试进程中设置回环直连后，真实 HTTP 测试通过；未修改仓库代码或扩大跳过条件。

### 2.3 集成修复与残留风险

- `[实测]` 新增回归复现并修复：队列领取成功、任务仍为 `ready`、尚未开始执行时 Worker 掉线，原实现不会重入队；修复后保留原优先级与入队时间，`requeue_count+1`，新租约 fencing token 为 2。
- `[待验证]` Daemon 在 `_claim_lock` 内执行网络 I/O，网络阻塞可能推迟本地 abort 处理；本轮未改并发模型。
- `[待验证]` 主动 `release_lease`/`abandon` 与已领取队列项的自动恢复关系未纳入本轮回归（截至当时）；后续由 RW-03 集中复审确认并修复，经 PR #28 合入 `main`，见 §9。
- `[待验证]` SQLite 迁移执行原子性与跨物理机断电恢复仍属既有基础设施风险，不能由本机测试推定通过。

## 3. Batch-3 阶段 4 收口记录

### 3.1 来源与提交

| 项目 | SHA / 结果 |
|---|---|
| ST4-S1 | `3ac7f178ea6747745a13d9332b27081cca722cae` |
| ST4-S2 | `013dc60d7d1875814633405d2eacaf1e50ffe38f` |
| 历史整批合并 | `147cca5`（父主线 `5698084`，父来源 `013dc60`） |
| PR | [#22](https://github.com/hayden726020/Imperial-loop/pull/22)，已合并；最终 head `6d403b0`；`pending_independent_review` |
| PR CI Run | [`45653495684`](https://github.com/hayden726020/Imperial-loop/actions/runs/45653495684)（head `ddc81ac`）与 [`45655845278`](https://github.com/hayden726020/Imperial-loop/actions/runs/45655845278)（最终 head `6d403b0`），均三 Job 全绿 `[实测]` |
| 主线 Merge Commit | `fad00abb1c55ab8820e8b8227cc251476c102ce4`（2026-11-25T16:41:13Z） |
| 合并后主线 CI | [`45656598573`](https://github.com/hayden726020/Imperial-loop/actions/runs/45656598573)，head `fad00ab`，三 Job 全绿 `[实测]` |

### 3.2 本地验证 `[实测]`

| 命令 | 结果 |
|---|---|
| `git merge-tree --write-tree origin/main 013dc60` | 无冲突，tree `8bbb9dc6e65cdc3216d5ec1a1d4ebcc30cd0d9ab` |
| `git diff --cached --check` | exit 0 |
| `python -B scripts/verify_stage0.py` | PASS；扫描 143 份文本 |
| `python -B scripts/stage1_checks.py` | TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 25 tests，OK |
| CI 等价 Ruff 命令 | All checks passed |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage2 tests/stage2_admission tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_xingbu tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue tests/stage4_multimodule_ci tests/stage4_multimodule_e2e -q --tb=short` | 合并前 245 passed，421.55s；合并后主线 245 passed，417.03s |

### 3.3 当前风险

- `[待验证]` 本地 Git/Worktree 适配器与 M1–M3 门禁的独立复审尚未进行；本机 E2E 不等于真实 GitHub 分支保护或跨物理机验收。
- `[待验证]` 既有 `task_transition` 路径与受控合并门禁的优先级需独立复审确认（截至当时）；后续由 RW-01 集中复审确认并修复，经 PR #27 合入 `main`，见 §9。
- `[实测]` 只读静态审计确认 `evaluate_multimodule_requirements` 对无快照历史交付按空快照放行；ST4-S1 子 PRD 明确这是零破坏兼容策略，因此本轮不改变其业务语义，但保留给集中独立复审。
- `[实测]` `record_ci_check` 接受具备权限的请求方上报结果，未内置外部 CI 平台签名验证；`module.rule.manage` 包含 DEVELOPER。两项均为来源实现现状，不等于真实 GitHub 保护已验证，须在集中复审中确认威胁模型。
- `[需开发]` 009 前已有交付在新增匹配规则后不会被追溯冻结；需补充“缺 CI/层/审批不得静默放行，或明确接受 legacy fail-open”的契约回归。

## 4. Batch-4 阶段 5 收口记录

### 4.1 来源与提交

| 项目 | SHA / 结果 |
|---|---|
| 起点主线 | `fad00abb1c55ab8820e8b8227cc251476c102ce4` |
| ST5-S1 | `e523c34b8206ceb11a29f2a036e74f6938a923fc` |
| ST5-S2 | `c808b46622d48f5677aec5033b98d715838fd4bf` |
| 历史整批合并 | `9ac420f`（父主线 `fad00ab`，父来源 `c808b46`） |
| 集成修复 | `c946dd4`（签名引用、撤销原因审计、active 指针清理） |
| 台账提交 | `48d1b1b`、`b044545` |
| PR | [#23](https://github.com/hayden726020/Imperial-loop/pull/23)，已合并；最终 head `b044545`；`pending_independent_review` |
| PR CI Run | [`45662266033`](https://github.com/hayden726020/Imperial-loop/actions/runs/45662266033)，head `b044545`，三 Job 全绿 `[实测]` |
| 主线 Merge Commit | `96bf19421b07dc343b53eb8d35dee32d45fc2921`（2026-11-25T17:16:28Z） |
| 合并后主线 CI | [`45663002185`](https://github.com/hayden726020/Imperial-loop/actions/runs/45663002185)，head `96bf194`，三 Job 全绿 `[实测]` |

### 4.2 本地验证 `[实测]`

| 命令 | 结果 |
|---|---|
| `git merge-tree --write-tree origin/main c808b46` | 无冲突，tree `2cf636e82a03de6106fa9db5c7bacd06b4a2dca7` |
| `git diff --cached --check` | exit 0 |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage5_release_rollback -q --tb=short` | 22 passed，19.69s |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage5_bug_lifecycle tests/stage5_release_rollback -q --tb=short` | 35 passed，32.45s |
| `python -B scripts/verify_stage0.py` | PASS；扫描 157 份文本 |
| `python -B scripts/stage1_checks.py` | TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 25 tests，OK |
| `python -B -m ruff check --no-cache control_plane/release.py tests/stage5_release_rollback/test_release_rollback.py` | All checks passed |
| CI 等价 Ruff 命令 | All checks passed |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage2 tests/stage2_admission tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_xingbu tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue tests/stage4_multimodule_ci tests/stage4_multimodule_e2e tests/stage5_bug_lifecycle tests/stage5_release_rollback -q --tb=short` | 合并前 280 passed，489.22s；合并后主线 280 passed，492.18s |
| `python -B scripts/verify_stage0.py` | 合并后主线 PASS；扫描 157 份文本，批准 DOCX 哈希未变 |
| `python -B scripts/stage1_checks.py` | 合并后主线 TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 合并后主线 25 tests，OK，17.340s |
| CI 等价 Ruff 命令 | 合并后主线 All checks passed |
| 全新临时 SQLite 连续迁移检查 | 001–011 升级后 `{'migrations': 11, 'schema_version': '011_release_rollback_ledger'}`；重复执行结果一致，幂等通过 |

### 4.3 集成修复与残留风险

- `[实测]` `verify_build` 现在持久化请求提供的非空 `signature_ref`，并写入验证审计；回归覆盖响应与重新读取。
- `[实测]` `revoke_build` 现在把撤销原因和已清理环境写入审计，并在同一事务删除指向被撤销 build 的 active 指针；不自动部署或回滚。
- `[实测]` 新增回归覆盖 dev/staging 双环境指针清理、审计原因、指针删除，以及后续部署 `previous_build_id=None`。
- `[待验证]` 发布撤销与并发部署/回滚的竞争语义仍需集中独立复审；本机 SQLite 回归不能推定跨物理机行为。
- `[待验证]` 真实构建签名验证、R3 人工审批与产品发布验收未在本轮执行。

## 5. Batch-5 阶段 6 收口记录

### 5.1 来源与提交

| 项目 | SHA / 结果 |
|---|---|
| 起点主线 | `96bf19421b07dc343b53eb8d35dee32d45fc2921` |
| ST6-S1 | `b03bc7066ca9f89e50913aa603f70af0e37ce837` |
| 历史整批合并 | `3f10fbaeeeb975fb421b90eb79952c5d11574dbe`（父主线 `1671de7`，父来源 `b03bc70`） |
| 集成修复 | `72064ac`（用量日期校验、并发评估与跨项目引用回归） |
| PR / CI / 主线 Merge Commit | PR [#24](https://github.com/hayden726020/Imperial-loop/pull/24)，head `bd2bce62444d7182f48eed9659e5429b2a94ac4f`，PR CI [`45733701007`](https://github.com/hayden726020/Imperial-loop/actions/runs/45733701007)，Merge `2a370c7c9a920aaf5906f69409c23ea558c0f6c2`；`pending_independent_review` |

### 5.2 本地验证 `[实测]`

| 命令 | 结果 |
|---|---|
| `git merge-tree --write-tree origin/main b03bc70` | 无冲突，tree `beed7109754e21624204eca0edff853ae4a1b197` |
| `git diff --cached --check` | exit 0 |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage6_org_governance -q --tb=short` | 35 passed，36.62s |
| `python -B scripts/verify_stage0.py` | PASS；扫描 164 份文本，批准 DOCX 哈希未变 |
| `python -B scripts/stage1_checks.py` | TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 25 tests，OK，15.420s |
| `python -B -m ruff check --no-cache control_plane/org_governance.py tests/stage6_org_governance/test_org_governance.py` | All checks passed |
| `python -B -m ruff check --no-cache control_plane/ tests/ scripts/ --per-file-ignores "tests/stage1/run_checks.py:E402" --per-file-ignores "tests/test_stage0_artifacts.py:E402" --per-file-ignores "scripts/stage1_api_checks.py:E402" --per-file-ignores "scripts/stage1_api_direct_checks.py:E402"` | All checks passed |
| Batch-5 新增行安全扫描 | 秘密模式 0、`shell=True` 0、新增 skip/xfail 0、DROP/TRUNCATE 0 |
| 全新临时 SQLite 连续迁移检查 | 001–012 升级后 `{'migrations': 12, 'schema_version': '012_org_governance_ledger'}`；重复执行结果一致，幂等通过 |
| 既有 011 库升级检查 | 临时库预置 001–011 后执行迁移，得到 12 份迁移与 `012_org_governance_ledger`；重复执行结果一致 |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage2 tests/stage2_admission tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_xingbu tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue tests/stage4_multimodule_ci tests/stage4_multimodule_e2e tests/stage5_bug_lifecycle tests/stage5_release_rollback tests/stage6_org_governance -q --tb=short` | 315 passed，592.19s |

### 5.3 集成修复与残留风险

- `[实测]` 并发评估回归确认限额 1、估算 1 的两次同时评估均返回 `allowed=true`，用量账本不新增记录，评估审计新增两条；未把只读评估改为额度预留。
- `[实测]` 用量记录现在拒绝无效日历日期与未来日期；跨项目 roster/account 引用返回 404 且不写账本。
- `[待验证]` 用量写入时是否应额外校验当前 policy 状态、roster/account 历史状态与当前 allowed tiers，本轮不擅自扩大业务语义，保留集中独立复审。
- `[待验证]` 组织权限、账号池审批、额度软硬熔断、审计隔离与跨物理机并发行为仍须集中独立复审；本机 SQLite 回归不能替代产品验收。

### 5.4 PR、CI 与合并后主线回归 `[实测]`

| 项目 | 结果 |
|---|---|
| PR #24 合并状态 | `MERGED`；Merge `2a370c7c9a920aaf5906f69409c23ea558c0f6c2`；两个父提交为 `96bf194` 与 `bd2bce6` |
| PR CI Run `45733701007` | `static-gate`、`gui-regression`、`control-plane-tests` 三项 success |
| 主线 CI Run `45734134116` | 主线 head `2a370c7`；三项 Job 全部 success |
| 合并后快速门禁 | Stage 0 PASS（164 份文本，DOCX 哈希未变）；Stage 1 TEST-01～09 PASS；unittest 25 tests OK，7.793s；CI 等价 Ruff 通过 |
| 合并后迁移连续性 | 全新临时 SQLite `001–012` 与重复执行均得到 12 份迁移及 `012_org_governance_ledger` |
| 合并后 Stage 1–6 全量回归 | 315 passed，233.04s |

## 6. Batch-6 阶段 7 收口记录

### 6.1 来源与状态

| 项目 | SHA / 结果 |
|---|---|
| 起点主线 | `2a370c7c9a920aaf5906f69409c23ea558c0f6c2` |
| ST7-S1 | `0a1b1995921059ebee57a9852abde9045f680f16` |
| 历史整批合并 | `ecaaf2a4e876de640276b660a588171454119f86`（父主线 `e2c9120`，父来源 `0a1b199`） |
| 集成修复 | `b5923b9`（Skill 精确版本引用资格校验与回归） |
| 迁移 | `013_knowledge_skill_ledger.sql` |
| 合并前检查 | `git merge-tree --write-tree origin/main 0a1b199` 无冲突，tree `fa8c571e2bc6187ef463219f2d4c2e8890519081` |
| PR / head / CI | PR [#25](https://github.com/hayden726020/Imperial-loop/pull/25)，head `70d0a2893e21c9dfe2e6d22894d5605683173a3c`，CI [`45736875377`](https://github.com/hayden726020/Imperial-loop/actions/runs/45736875377) |
| 主线 Merge Commit | `6a6a46eb68d3805dc44081d857777fbaf4d2047b` |
| 当前状态 | PR #25 已标准合并；合并后主线 CI 与 347 项回归通过；`pending_independent_review` |

### 6.2 本地验证 `[实测]`

| 命令 / 检查 | 结果 |
|---|---|
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage7_knowledge_skill -q --tb=short` | 32 passed，16.51s |
| `python -B scripts/verify_stage0.py` | PASS；扫描 171 份文本，批准 DOCX 哈希未变 |
| `python -B scripts/stage1_checks.py` | TEST-01～09 全部 PASS |
| `python -B -m unittest discover -s tests -q` | 25 tests，OK，7.652s |
| `python -B -m ruff check --no-cache control_plane/knowledge.py tests/stage7_knowledge_skill/test_knowledge_skill.py` | All checks passed |
| CI 等价 Ruff 命令 | All checks passed |
| Batch-6 代码/迁移新增行安全扫描 | 3359 条可执行/迁移新增行；秘密模式 0、`shell=True` 0、新增 skip/xfail 0、DROP/TRUNCATE 0（文档说明行不纳入） |
| 全新临时 SQLite 连续迁移检查 | `001–013` 升级后 `{'migrations': 13, 'schema_version': '013_knowledge_skill_ledger'}`；重复执行结果一致，幂等通过 |
| 既有 012 库升级检查 | 临时库预置 001–012 后执行迁移，得到 13 份迁移与 `013_knowledge_skill_ledger`；重复执行结果一致 |
| Stage 1–7 全量回归 | 347 passed，264.28s |

### 6.3 集成修复与残留风险

- `[实测]` Skill 头表仍必须为 active；被引用精确版本现在必须存在且具有该版本的 approved/active `SkillReviewEvent` 证据。
- `[实测]` rejected v1、active v2 场景下，v1 引用返回 409 `skill_not_active` 且不写引用表；v2 引用成功并只新增一条记录。
- `[待验证]` 曾 approved/active 后又 rejected/deprecated/revoked 的历史版本是否应允许继续引用，本轮按“曾正式生效”语义保留集中独立复审；头表非 active 仍一律拒绝。
- `[待验证]` 知识/Skill 状态机、凭据过滤、引用目标隔离、审计与跨物理机并发行为仍须集中独立复审；本机 SQLite 回归不能替代产品验收。

### 6.4 PR、CI 与合并后主线回归 `[实测]`

| 项目 | 结果 |
|---|---|
| PR #25 合并状态 | `MERGED`；Merge `6a6a46eb68d3805dc44081d857777fbaf4d2047b`；2026-11-26T01:40:01Z |
| PR CI Run `45736875377` | `static-gate` success（01:36:57Z）、`gui-regression` success（01:38:06Z）、`control-plane-tests` success（01:39:15Z） |
| 证据评论 | https://github.com/hayden726020/Imperial-loop/pull/25#issuecomment-7180001376 |
| 主线 CI Run `45737288687` | head `6a6a46e`；`static-gate` success（01:40:29Z）、`gui-regression` success（01:41:46Z）、`control-plane-tests` success（01:42:47Z） |
| 合并后快速门禁 | Stage 0 PASS（171 份文本，DOCX 哈希未变）；Stage 1 TEST-01～09 PASS；unittest 25 tests OK，7.191s；CI 等价 Ruff 通过 |
| 合并后迁移连续性 | 全新临时 SQLite `001–013` 与既有 `012→013` 均得到 13 份迁移及 `013_knowledge_skill_ledger`；重复执行幂等 |
| 合并后 Stage 1–7 全量回归 | 347 passed，242.44s |

## 7. 集中独立复审队列

| 队列项 | 必审重点 | 状态 |
|---|---|---|
| Batch-2 / ST3-S1 | fencing token、不可变 handoff、旧租约拒绝写入、并发唯一租约 | `pending_independent_review` |
| Batch-2 / ST3-S2 | Daemon 自停、双实例接力、abort 与租约状态一致 | `pending_independent_review` |
| Batch-2 / ST3-S3 | 容量不超售、原子 claim-next、优先级/FIFO、断线重入队、取消与幂等 | `pending_independent_review` |
| Batch-2 / `dcb5c6e` | ready 领取窗口修复是否保持状态机、审计与无重复 queued 不变量 | `pending_independent_review` |
| Batch-3 | 多模块 Git/Worktree 隔离、M1–M3 合并门禁、返工回归 | `pending_independent_review` |
| Batch-4 | Bug 去重/复测隔离、发布双指针 CAS、R3 审批、回滚门禁 | `pending_independent_review` |
| Batch-4 / `c946dd4` | 签名引用持久化、撤销原因审计、active 指针清理与并发发布/撤销语义 | `pending_independent_review` |
| Batch-5 | 组织权限、账号池审批、额度软硬熔断、审计隔离 | `pending_independent_review` |
| Batch-5 / `72064ac` | 日期/跨项目校验、并发只读评估、历史状态与 tier 写入语义 | `pending_independent_review` |
| Batch-6 | 知识/Skill 状态机、精确引用版本资格、凭据过滤、激活/吊销 | `pending_independent_review` |
| Batch-6 / `b5923b9` | active 头表约束、被引用版本 approved/active 事件、历史版本终态引用语义 | `pending_independent_review` |

上表中的 `pending_independent_review` 指**原批次全部重点**尚无完整范围的独立 PASS；截至 2026-11-26，集中复审只对三项具体缺陷给出工程结论：RW-01（旧 `task_transition` 绕过合并门禁）、RW-03（主动释放后队列漏单）与未注册动作键默认拒绝，均经 PR #27/#28/#29 合入并标记 `review_passed / merged / verified`（见 §9）。其余队列项（如 Batch-4 发布并发语义、Batch-5 历史状态/tier 写入、Batch-6 历史版本终态引用、D-01～D-04）仍按原状态保留，不因三项缺陷闭环而改为通过。

### 7.1 只读风险审计与批次处置

`[实测]` 2026-11-25 对指定历史提交完成只读扫描：未编辑、提交或推送，未检查 ST8 工作树，未读取或输出凭据。新增行秘密模式扫描 0 命中，但不等同完整凭据审计；未发现 `shell=True`、提权、关闭审计、删除测试或新增 skip/xfail。

| 批次 | 已核对发现 | 本轮处置 |
|---|---|---|
| Batch-3 | 历史交付无快照时 fail-open；CI 结果由请求方上报；DEVELOPER 可管理模块规则；009 未回填历史快照 | 前两项与子 PRD/接口现状一致，记录为待独立复审，不擅自改变权限或兼容语义 |
| Batch-4 | `verify_build` 未持久化 `signature_ref`；`revoke_build` 忽略撤销原因；当前 active build 被撤销后 active 指针未迁移 | `[实测]` 已由 `c946dd4` 最小修复并补回归；不扩大发布策略，保留集中独立复审 |
| Batch-5 | `evaluate_dispatch` 只读、不预留额度；并发评估可同时 `allowed=true`；usage 的 policy/roster/部门/日期校验较弱 | `[实测]` 保留只读评估契约并新增并发回归；`[实测]` 由 `72064ac` 补日期与跨项目引用校验；当前状态/tier 写入语义列入集中复审 |
| Batch-6 | Skill 引用只校验头表 active 与历史版本存在，未校验被引用版本自身曾 approved/active | `[实测]` 由 `b5923b9` 补精确版本审核事件校验与 rejected v1/active v2 回归；历史版本终态引用语义保留集中独立复审 |
| 共享迁移 | 009–013 连续且为新增 DDL，未见 DROP/TRUNCATE；既有 `db.py` 使用 `executescript`，SQLite 中途失败可能部分建表 | `[待验证]` 保留既有迁移执行原子性风险；逐批核对数量、顺序、`schema_version` 和全新库升级 |

历史文档中的 Grok 工程复核只作为来源记录，不替代本轮合并结果与兼容性修复的独立复审，更不替代产品刑部验收。

`[实测]` 来源工作树基线回归：ST5 `33 passed in 29.65s`、ST6 `32 passed in 33.62s`、ST7 `31 passed in 34.50s`；该结果仅覆盖各来源切片自身测试，不代表合入最新主线后的回归。

## 8. 恢复入口

1. 从最新 `origin/main` 对账；若主线已变化，先停止并重新判断冲突。
2. 按批次总览创建新的隔离工作树，保留 ST8 工作树与主工作区未跟踪文件。
3. 完成必检、Ruff、迁移连续性、阶段测试和前序回归后，再创建 PR。
4. PR 必须包含 `Independent review deferred by owner authorization` 与 `pending_independent_review`。
5. 仅记录真实 CI Run；关键测试失败时修复或明确阻断，不删测试、不扩 skip、不伪造绿色。
6. 平台合法允许时执行标准 `--no-ff` 合并并记录 Merge Commit；若平台强制审查且无法合法满足，保留待审 PR，不绕过保护规则。
7. 每批合并后在主线重跑回归，再更新本台账与集中复审队列。

## 9. 历史缺陷修复集中收口（2026-11-26）

### 9.1 授权、版本与状态

| 缺陷 | PR / 已审核 Head | 独立复审结论 | Merge Commit | 状态 |
|---|---|---|---|---|
| RW-01 旧 `begin_merge` / `merge` 绕过正式合并门禁 | [#27](https://github.com/hayden726020/Imperial-loop/pull/27) / `617f2caab384aa7413cfbf7055483e86700fd509` | `review_passed`（所有者正式授权指令明确原独立审核 Agent PASS） | `b5e7bbf9d5f68713c6d0d6d631caacbadc4a6bf1` | `review_passed / merged / verified` |
| RW-03 Worker 主动释放后任务恢复与队列漏单 | [#28](https://github.com/hayden726020/Imperial-loop/pull/28) / `861f8727f8b80bbb565be3a8c1c0b4a6ac02dbb6` | `review_passed`（所有者正式授权指令明确原独立审核 Agent PASS） | `550d27a5871d1b00a6eec5700e34367d7e49dce3` | `review_passed / merged / verified` |
| 未注册动作键权限默认拒绝 | [#29](https://github.com/hayden726020/Imperial-loop/pull/29) / `abd79538f573dfce8b0e0465540d463973eb93f1` | `review_passed`（所有者正式授权指令明确原独立审核 Agent PASS） | `d9841055be58eae20e437e18b5bdec1fb674836e` | `review_passed / merged / verified` |

`[实测]` 三个 PR 均以 GitHub 标准 Merge 合入，保留双亲历史；实际 Head 与授权 SHA 完全一致，未发生 rebase、强推或保护规则绕过。GitHub PR 评论保存的是开发侧证据回执，不是独立 Review 对象；本轮独立 PASS 依据所有者 2026-11-26 的正式合并指令，并与上述精确 Head 一一对应。

### 9.2 合并树与联合兼容性 `[实测]`

| PR | 合并前最新主线 | 预检合并树 | 实际 Merge Tree | 联合测试 |
|---|---|---|---|---|
| #27 | `c65f9036da424c8d8222a0e0bbea267f503a6775` | `466e4f58dd005138920cc985a8f6c0018427c616` | 一致 | RW-01 9 passed |
| #28 | `b5e7bbf9d5f68713c6d0d6d631caacbadc4a6bf1` | `9c80cc3e18cf2dc80b583c7e4298f954705b549f` | 一致 | RW-01 + RW-03 15 passed |
| #29 | `550d27a5871d1b00a6eec5700e34367d7e49dce3` | `7f046b8b5bf2f06d066d6f5e0f2e0889650661e4` | 一致 | RW-01 + RW-03 + 默认拒绝 18 passed |

### 9.3 CI 与最终主线回归 `[实测]`

| 范围 | Run / SHA | 结果 |
|---|---|---|
| PR #27 CI | `45749197665` / `617f2ca` | static-gate、control-plane-tests、gui-regression 全 success |
| #27 合并后主线 CI | `45759905063` / `b5e7bbf` | 三 Job 全 success |
| PR #28 CI | `45749207265` / `861f872` | 三 Job 全 success |
| #28 合并后主线 CI | `45760699739` / `550d27a` | 三 Job 全 success |
| PR #29 CI | `45748898828` / `abd7953` | 三 Job 全 success |
| 三修复代码主线 CI | `45761212713` / `d9841055` | 三 Job 全 success；JUnit 365 + 3，0 failure/error/skip |
| 并发 PR #30 后手动 CI | `45764407972` / `c3c6c92` | **failure**；README 丢失六份 Stage 0 基线链接，static-gate 在 Stage 0 检查阻断，其余 Job skipped |

最终代码主线完整 SHA 为 `d9841055be58eae20e437e18b5bdec1fb674836e`。本机 Python 3.14.0 实测：Stage 1 TEST-01～09 PASS；Stage 0 PASS（177 份文本、批准 DOCX 哈希未变）；unittest 25 OK；CI 等价 Ruff 全通过；18 项缺陷回归全通过；Stage 1–7 非 GUI 全量回归 **365 passed in 439.72s**。全新 SQLite、`001→013`、`012→013` 升级均得到 13 份连续迁移、校验和精确、`013_knowledge_skill_ledger`、integrity ok，重复迁移幂等。

本机 GUI 在临时完整依赖环境中使用 Playwright 1.65.2 + Microsoft Edge：静态契约与两个真实 DOM 测试体均 PASS，但 pytest 退出码为 1，原因是两次 teardown 删除 `central.log` 时出现 Windows `WinError 32` 句柄锁；该环境错误不计作本机 GUI 通过。远端 Windows `gui-regression` 在 `d9841055` 上为 success，JUnit 3 项 0 failure/error/skip。

### 9.4 并发文档回归与收口边界

`[实测]` PR #30 只修改 `README.md`，未运行 CI；合并后 `c3c6c92` 的 Stage 0 `document_content` 失败，缺少 `stage0-repository-baseline.md`、`stage0-dsbot-dsh-feasibility.md`、`stage0-local-environment.md`、`stage0-open-issues-risks.md`、`stage0-review-followup.md`、`stage0-remote-integration.md` 六个链接。本收口 docs-only PR 保留 PR #30 的全部新内容，仅补回上述链接，并新增本台账与最终收口报告；不改代码、迁移、Master PRD 或 Stage 8。

D-01～D-04 仍为待所有者裁决的设计问题，本轮不视为已解决；O-01（`_deny` 显式短路）为非阻断改进，不修改已审核 PR，可另立后续任务。产品刑部真实端到端验收、跨物理机并发/恢复、正式发布与阶段关闭均未在本轮完成。
