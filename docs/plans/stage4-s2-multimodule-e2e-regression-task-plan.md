# 阶段 4 S2 任务计划：本地多模块 Git/Worktree 执行适配器与返工回归端到端整合

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.4（Grok 第 3 轮返工修订；待四次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage4-s1-multimodule-ci-merge-tier` `3ac7f178ea6747745a13d9332b27081cca722cae`（ST4-S1 本地提交，未合入 `main`）；分支 `feat/stage4-s2-multimodule-e2e-regression` |
| 关联子 PRD | [stage4-s2-multimodule-e2e-regression-sub-prd.md](stage4-s2-multimodule-e2e-regression-sub-prd.md) |
| 关联 CORE | CORE-007 / CORE-008（主）；CORE-001 / CORE-003 / CORE-015（支撑） |
| 当前阶段 | ST4-S2-01 编码前契约（**本批只出两份文档**） |
| 治理口径 | 哈基米代理总管唯一指令口径；Grok 只读复核；工程 PR 在产品刑部验收前不合并 |

> **v0.2 返工说明**：按 Grok 第 1 轮返工，① `merge-tree --write-tree` 退出码 0 仅单行树 OID、退出码 1 丢弃首行后收路径、空路径 fail-closed；`--trivial-merge` 恒 0 不走 0/1 规则；② 受控合并要求当前已检出 `target_branch` 且 `HEAD == expected_base_sha`，合并一侧为 `head_ref`，身份仅临时仓 local，仅 `MERGE_HEAD` 时 abort；③ E2E-4B/4C 对齐 `3ac7f17` 状态机与精确错误码；④ `exit_code` 仅 `0..255`，超时 `-1` 映射 124 或拒绝。

> **v0.3 返工说明**：按 Grok 第 2 轮返工，① 清理“直接 `reopen`”旧句：MVP-B 仅适用于 `functional` 失败已 `test_failed`；本切片 `functional` 通过后仍 `test_passed`，须 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`；② E2E-4B 缺 CI/缺层断言移到 `functional` 通过、`test_passed` 之后；`functional` 前仅 `task_blocked`/`missing_xingbu_acceptance`。

> **v0.4 返工说明**：按 Grok 第 3 轮返工，E2E-4B 顺序改为：先 `functional` 通过（`test_passed`）且**尚未上报任何 CI、未提交 `security` 层** → 断言 `merge-gate-check` 同时含 `module_ci_missing`/`review_layer_missing`、`create_merge`（M1）409 主码 `module_ci_missing` 且两条 reasons（该 409 不含级别，M1→M2 在最终成功响应/账本断言）→ 之后才上报 CI `passed` 并打回 `security` → `block` 返工。

## 1. 目标与完成定义

**本阶段（ST4-S2-01）完成定义**：

- 两份文档落盘，覆盖适配器四接口、安全不变量、只读冲突检测与回退、受控合并、检查证据、E2E-4A/4B/4C、NEG-4A、零迁移与零宿主写入；
- 未修改业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`diff --check`、行尾/CRLF 通过；
- Grok 契约准入评审通过后进入 ST4-S2-02。

**整切片完成定义（后续任务合计）**：

- `control_plane/git_adapter.py` 四接口可用，全部 `shell=False`、参数校验、超时/输出上限与脱敏；
- `tests/stage4_multimodule_e2e/` 覆盖 E2E-4A/4B/4C 与 NEG-4A，全程 `tempfile` + 真实多模块 Git 仓/Worktree + 真实 SQLite；
- `migrations/001`–`009` 零改动；既有测试文件零改动；既有 195 项零退化；
- 适配器不写宿主仓库；NEG-4A 以宿主 `git status` 前后一致证明；
- `ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`diff --check` 全绿；
- Grok 独立工程复核通过；未合入 `main`、未产品刑部验收。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST4-S2-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST4-S2-02 ~ S2-08 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST4-S2-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/测试/迁移 |
| ST4-S2-02 | 适配器核心 | `control_plane/git_adapter.py`：repo/ref/argv 校验、`inspect_delivery_diff`、`check_merge_clean`（`--write-tree` + 回退）、`execute_controlled_merge`、`run_local_module_check`、`GitAdapterError` | `shell=False`；禁 `push`/`reset --hard`/`clean -fdx`/全局 config；禁写宿主仓库；不接路由 |
| ST4-S2-03 | E2E 夹具与 helper | `tests/stage4_multimodule_e2e/` 的 conftest/helpers：临时多模块仓、独立 worktree、`git config --local`、SQLite WAL、ASGI 客户端、CI/层/审批封装 | `tempfile`；helper 不以 `test` 开头；无内网 IP；不写仓库 |
| ST4-S2-04 | E2E-4A | M1 文档快通道：真实 docs diff → 快照 → 本地 docs 检查 → CI → functional → gate → 受控合并 → merge_records → 回奏 | 不改既有路由；断言目标分支文件内容 |
| ST4-S2-05 | E2E-4B | M2 失败返工：M2 快照；`functional` 前仅 `task_blocked`/`missing_xingbu_acceptance`；先 `functional` 通过（`test_passed`）且未上报 CI、未提交 `security` 层；此时验 `module_ci_missing`/`review_layer_missing` 与 `create_merge` 409 主码；之后才上报 CI `passed` 并打回 `security`；`block → reopen → ready → 新 attempt → succeeded → 新 delivery → start_test`；新 head 重跑；受控合并 | MVP-B 直接 `reopen` 仅适用 `test_failed`；本切片 `functional` 通过后仍 `test_passed`，必须走 `block` 链；不改状态机 |
| ST4-S2-06 | E2E-4C | M3 防降级/快照免疫/真实冲突/换头 stale：删规则仍 M3、agent 403、无审批 409、冲突阻断、新头重审、新审批合并 | 仅用既有 M3 端点；零迁移 |
| ST4-S2-07 | NEG-4A 与全量自测 | 适配器安全负向、宿主零写入、命令/退出码/计数回执 | 不报“应该通过”；失败先读错误 |
| ST4-S2-08 | 独立复核 | Grok 只读评审 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（ST4-S2-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/git_adapter.py tests/stage4_multimodule_e2e/*.py
python -B -m ruff check --no-cache control_plane/git_adapter.py tests/stage4_multimodule_e2e
python -B -m pytest -p no:cacheprovider tests/stage4_multimodule_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage4_multimodule_ci tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon tests/stage3_worker_fencing tests/stage3_worker_pool_queue -q
python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission -q
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git diff --check
```

契约阶段（本批）仅跑：

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

说明：ASGI/`socketpair`/真实 Git 被执行环境拒绝时如实标“未实测”；本批未跑 pytest。

## 4. 关键验收用例

### 4.1 适配器

| 编号 | 场景 | 断言 |
|---|---|---|
| ADAPT-01 | 真实 diff 采集 | `base_sha`/`head_sha` 为 40 位；路径统一 `/`、排序去重、无 `..`/绝对路径；summary 确定性；`diff_sha256` 64 位 |
| ADAPT-02 | 参数安全 | 空/非法 argv、含 NUL、`-` 开头 ref/branch、`..` 越界全部结构化拒绝；危险参数不到达 Git |
| ADAPT-03 | 冲突检测只读 | `--write-tree` 退出码 0 仅接受单行树 OID；退出码 1 丢弃首行、仅收后续路径；无路径 fail-closed；`--trivial-merge` 恒 0 不复用 0/1；前后 `git status --porcelain` 一致 |
| ADAPT-04 | 冲突识别 | 无冲突 `clean=True`；构造冲突 `clean=False` 且 `conflict_files` 正确、不含树 OID |
| ADAPT-05 | 受控合并 | 当前已检出 `target_branch` 且 `HEAD == expected_base_sha`；合并一侧为 `head_ref`（40 位 SHA 或 `refs/heads/<feature>`）；真实 `--no-ff` 合并；`merge_sha` 40 位且不等于 base/head |
| ADAPT-06 | 合并前置失败 | 脏工作树 → `dirty_worktree`；未检出目标分支 → `not_on_target_branch`；`expected_base_sha` 漂移 → `base_sha_drift`；冲突 → `merge_conflict`；仅 `MERGE_HEAD` 时 abort 且回退干净 |
| ADAPT-07 | 本地检查证据 | 返回真实 `exit_code`、超时/截断标记、脱敏摘要、确定性 `evidence_sha256`；`0..255` 显式映射，`-1` 映射 124 或拒绝，调用方补 `check_name`/`head_sha`/`run_ref`/新幂等键 |

### 4.2 端到端

| 编号 | 场景 | 断言 |
|---|---|---|
| E2E-4A | M1 文档快通道 | 真实 docs 修改 → 真实 diff/SHA → M1 快照 → 本地 docs 检查 CI passed → functional 通过 → gate 全绿 → 受控合并 → merge_records(M1) → 回奏；目标分支文件内容正确 |
| E2E-4B | M2 失败返工回归 | `functional` 前（`testing`/无 review）仅 `task_blocked`/`missing_xingbu_acceptance`，`create_merge` 不进模块门禁；先 `functional` 通过（`test_passed`）且**尚未上报任何 CI、未提交 `security` 层**；此时 `merge-gate-check` reasons 同时含 `module_ci_missing`/`review_layer_missing`，`create_merge`（M1）409 主码 `module_ci_missing` 且两条 reasons（该 409 不含级别，M1→M2 在最终成功响应/账本断言）；之后才上报 CI `passed`、`security=failed`；`block → reopen → ready → 新 attempt → succeeded → 新 delivery → start_test`；旧 review 对新头 `sha_mismatch`、旧 CI 对新头 `module_ci_missing`、旧 delivery 传新头 `head_sha_mismatch`、旧 review 对新 delivery `acceptance_sha_mismatch`；新头重跑；受控合并 |
| E2E-4C | M3 防降级/冲突/stale | docs+migrations → M3 快照；删规则仍 M3；先补齐当前头 CI/层与 `test_passed`；agent 写 M1 → 403 `m3_requires_governor`；governor 无审批 → 409 `m3_approval_missing`；governor 为旧头签发真实 M3 审批；目标分支冲突阻断；解决冲突生成新头并重走返工；旧审批对新头 → 409 `m3_approval_stale`；新审批后受控合并成功 |
| NEG-4A | 适配器安全负向 | 宿主路径拒绝；宿主 `git status` 前后零差异；脏工作树/漂移/注入全拒绝；只读检测不修改 worktree |
| REG-4A | 零退化 | `001`–`009` 零改动；既有测试文件零改动；既有 195 项回执不被本切片重写 |

## 5. 依赖、安全清单与阻塞

### 5.1 只读核对结论

| 事实 | 证据 |
|---|---|
| 本机 `git` 版本 | `[实测]`：`git version 2.54.0.windows.1` |
| `merge-tree --write-tree` 支持 | `[实测]`：`git merge-tree -h` 列出 `--write-tree`、`--name-only`、`--no-messages` |
| `merge-tree` 输出格式 | `[文档依据·未实测]`：Grok 实测 `2.54.0` 输出——退出码 0 仅一行树 OID；退出码 1 首行仍为树 OID、后续为冲突路径；`--trivial-merge` 恒退出 0 |
| `create_delivery` 接受显式 SHA/路径/摘要 | `[实测]`：`control_plane/cabinet.py` 交付写入与 S1 快照冻结 |
| 返工路径 | `[实测]`：MVP-B 直接 `reopen` 仅适用 `functional` 失败进入 `test_failed`；本切片 `functional` 通过后仍 `test_passed`，须 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test` |
| 门禁要求 `test_passed` 且 review 头匹配 | `[实测]`：`control_plane/xingbu.py` `evaluate_merge_gate` |
| 既有 195 项回执 | `[文档依据·未实测]`：ST4-S1 检查点台账 |

### 5.2 安全清单（写死）

- 全部 Git/子进程调用 `subprocess.run(list, shell=False)`；禁字符串命令、禁 `os.system`。
- 选项注入：路径/模式参数显式 `--`；ref 仅接受校验后的分支名或 40 位 SHA / `refs/heads/` 全名，禁 `-` 开头。
- 禁 `git push`、`git reset --hard`、`git clean -fdx`、`git config --global`、`git checkout --force`。
- ref/branch：`^(?!-)[A-Za-z0-9._/-]{1,200}$`、无 `..`、无空白/控制字符、`git check-ref-format --branch`；`head_ref` 以 40 位 SHA 或 `refs/heads/` 全名传入。
- repo 路径：绝对、存在、Git 顶层一致；命中 `forbidden_roots`（含宿主仓库）即拒绝。
- 超时：Git 60s、检查 1–600s；输出上限 64 KiB；超时/截断显式标记。
- 脱敏：GitHub/AWS/OpenAI/Bearer/私钥等模式替换，不打印原始值。
- 受控合并：调用前已检出 `target_branch` 且 `HEAD == expected_base_sha`；合并一侧为 `head_ref`（40 位 SHA 或 `refs/heads/<feature>`），严禁把 `target_branch` 合并进自己；身份仅临时仓 `git config --local`。
- CI 映射：`exit_code` 仅 `0..255`（passed=0、failed=1..255）；超时 `-1` 映射 124 或拒绝；同 delivery+head+check 的终态更新用新幂等键。
- 合并回退仅当 `MERGE_HEAD` 存在时执行 `git merge --abort`；不得用破坏性命令“保证洁净”。
- 测试全程 `tempfile` + `git config --local`；不写宿主仓库或仓库内 `.runtime`。

### 5.3 阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| Grok ST4-S2-01 准入 | 待评审 | 不得动工 | Grok 通过后 |
| `merge-tree` 回退可用性 | 本机已支持首选 | 回退需额外验证 | ADAPT-03 覆盖 |
| 既有返工状态机 | 已核对 | E2E-4B/4C 需按既有流程 | 不改状态机 |
| 零迁移 | 契约要求 | 若缺字段不可闭环 | 回到契约评审，不自行加迁移 |

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`diff --check`、行尾/CRLF、`git status --short`；
- 编码阶段：命令、退出码、用例计数、真实 Git SHA/`merge_sha`、目标分支文件内容摘要、DB 断言（脱敏）；
- 不写用户名/主机名/绝对路径/令牌；临时目录 `tempfile`。

## 7. 明确不做

- 不写业务代码/测试/迁移（本批）；
- 不改 `001`–`009`、不重建既有账本、不新增路由/动作键/角色；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不接真实 GitHub 远端 PR/Actions/分支保护、不做跨机断电/GUI/付费调用；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令、ADAPT/E2E-4A/4B/4C/NEG/REG 用例、只读核对结论、安全清单与零迁移 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 1 轮返工：`merge-tree` 输出解析与 trivial 恒 0 回退；受控合并 `head_ref`/当前分支与 `HEAD` 校验/仅 `MERGE_HEAD` abort；E2E-4B/4C 状态机与错误码对齐；`exit_code` 0..255 映射（超时 124 或拒绝） | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：清除 4 处“直接 reopen”旧句（MVP-B 仅 `test_failed`；本切片 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`）；E2E-4B 缺 CI/缺层断言移至 `functional` 通过后；`functional` 前仅 `task_blocked`/`missing_xingbu_acceptance` | 待三次准入；不改变现有实现 |
| v0.4 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 3 轮返工：E2E-4B 顺序修正——先 `functional` 通过且未上报 CI/未提交 `security` 层，再验 `module_ci_missing`/`review_layer_missing` 与 `create_merge` 409 主码，最后才上报 CI 并打回 `security` 进入 `block` 返工 | 待四次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST4-S2-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 ST4-S2-02 | — |