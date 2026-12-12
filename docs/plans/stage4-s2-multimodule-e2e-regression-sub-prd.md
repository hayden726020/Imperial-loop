# 阶段 4 S2 子 PRD：本地多模块 Git/Worktree 执行适配器与返工回归端到端整合

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.4（Grok 第 3 轮返工修订；待四次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-007 / CORE-008（主）；CORE-001 / CORE-003 / CORE-015（支撑） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 基线 | 本地 `feat/stage4-s1-multimodule-ci-merge-tier` `3ac7f178ea6747745a13d9332b27081cca722cae`（ST4-S1 本地提交，未合入 `main`）；分支 `feat/stage4-s2-multimodule-e2e-regression` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–4 S1 的证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。S1 契约见 [ST4-S1 子 PRD](stage4-s1-multimodule-ci-merge-tier-sub-prd.md) 与 [ST4-S1 任务计划](stage4-s1-multimodule-ci-merge-tier-task-plan.md)。

> **v0.2 返工说明**：按 Grok 第 1 轮复审，① `check_merge_clean` 首选 `--write-tree` 时退出码 0 仅接受“单行 40 位树 OID”，退出码 1 必须丢弃首行 OID 仅收集后续路径，空路径 fail-closed；`--trivial-merge` 退出码恒 0，禁止复用 0/1 规则；② `execute_controlled_merge` 明确当前已干净检出 `target_branch` 且 `HEAD == expected_base_sha`，合并参数为 `head_ref`（40 位 SHA 或 `refs/heads/<feature>`），严禁把 `target_branch` 合并进自己；身份仅来自临时仓 `git config --local`，仅 `MERGE_HEAD` 存在时才 `merge --abort`；③ E2E-4B/4C 严格对齐 `3ac7f17` 状态机：层失败不改生命周期，返工走 `block → reopen → ready` 后新 attempt；换头错误码区分 `sha_mismatch`/`module_ci_missing`/`head_sha_mismatch`/`acceptance_sha_mismatch`；E2E-4C 先补齐 CI/层与 `test_passed` 再验 403，且先为旧头签发真实 M3 审批再制造冲突换头以触发 `m3_approval_stale`；④ 写死 `run_local_module_check` → `CiCheckRecord` 映射：`exit_code` 仅 `0..255`，`-1` 超时不得原样上报（映射 124 拒绝或失败上报），调用方补 `check_name`/`head_sha`/`run_ref`/新幂等键。

> **v0.3 返工说明**：按 Grok 第 2 轮复审，① 返工口径写死：MVP-B 的“直接 `reopen`”仅适用于刑部 `functional` 失败已进入 `test_failed` 的场景；本切片 E2E-4B/4C 在 `functional` 通过后任务仍为 `test_passed`，返工必须先 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`；② E2E-4B 的缺 CI/缺层拦截断言移到 `functional` 通过、任务 `test_passed` 之后且 CI/层未补齐时；`functional` 之前 `merge-gate-check` 只返回 `task_blocked` 与 `missing_xingbu_acceptance`，`create_merge` 不会进入模块门禁。

> **v0.4 返工说明**：按 Grok 第 3 轮复审，修正 E2E-4B 第 3/4 步自相矛盾——第 3 步先让刑部 `functional` 通过（任务 `test_passed`），此时**尚未向 `ci-checks` 上报任何 CI 记录、也未提交 `security` 层**（本地校验命令可先跑或延后，但向 `ci-checks` 的上报必须挪到拦截断言之后）；第 4 步在 `test_passed` 且无 CI、无 `security` 层时断言 `merge-gate-check` 的 `reasons` 同时包含 `module_ci_missing` 与 `review_layer_missing`，`create_merge` 请求 `M1` 返回 409、主错误码取 `module_reasons[0]` 即 `module_ci_missing` 且两条均在 `reasons` 中（该 409 不含合并级别；`M1` 自动提升 `M2` 在后续最终成功的 `create_merge` 响应与 `merge_records` 中断言）；第 5 步之后才向 `ci-checks` 上报本地校验 `passed`，再由刑部 `security` 层打回 `failed`，进入 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`。

## 1. 目标与真实问题

- **用户问题**：S1 已建立模块规则、交付快照、CI 台账、多层审查与 M1–M3 合并分级，但“真实 Git 动作”仍靠调用方手工填写：
  1. `base_sha`/`head_sha`/`changed_files`/`diff_summary` 由人工上报，缺少从真实仓库只读采集的确定性适配器；
  2. 合并前没有可复现的只读冲突检测，`merge_sha` 依赖人工执行 `git merge` 后回填；
  3. 本地模块检查结果需人工拼成 `exit_code`/`evidence_sha256`，缺少受控子进程与确定性证据；
  4. 缺少“真实多模块 Git 仓/Worktree + 真实 SQLite + 控制面全链”的返工回归端到端证据，S1 的账本与门禁尚未在真实 Git 动作上闭环。
- **期望结果**：适配器从调用方显式传入的本地仓库只读采集真实 40 位 SHA、规范化路径与确定性摘要；只读冲突检测不修改工作树；受控 `--no-ff` 合并仅在干净工作树、目标分支 SHA 匹配且无冲突时执行，并返回真实 `merge_sha`；受控本地检查返回真实退出码与可上报的 `evidence_sha256`；E2E-4A/4B/4C 与 NEG-4A 在临时多模块仓库上闭环。
- **为什么现在做**：阶段 4 的退出条件包含“需求→代码→独立验收→合并证据全链稳定”；不做适配器，S1 门禁仍可被人工伪造 SHA/路径绕过，返工回归也无法证明“新 head 必须重跑 CI 与多层审查”。
- **不做的后果**：CI/层/审批台账虽在，但输入与合并结果不可复现；返工后旧 head 证据可被误用；阶段 5 构建发布仍无可信 Git 基线。

## 2. 范围与非目标

### 2.1 本次范围

1. **新增适配器模块** `control_plane/git_adapter.py`（纯新增；本切片不接入 API 路由与权限矩阵）：
   - `inspect_delivery_diff(repo_path, base_ref, head_ref)`；
   - `check_merge_clean(repo_path, target_branch, head_ref)`；
   - `execute_controlled_merge(repo_path, target_branch, head_ref, *, expected_base_sha, message)`；
   - `run_local_module_check(repo_path, argv, *, timeout_seconds)`。
2. **新增端到端套件** `tests/stage4_multimodule_e2e/`：临时多模块本地仓 + 独立 `git worktree` + 临时 SQLite + `SyncASGIClient`；覆盖 E2E-4A、E2E-4B、E2E-4C、NEG-4A。
3. **零迁移**：`migrations/001`–`009` 全部零改动；不修改任何既有测试文件的迁移断言。
4. **零既有接口破坏**：不改既有控制面 API 路由契约、权限矩阵、角色枚举与响应形状。

### 2.2 明确非目标

- 不新增迁移、不改 `001`–`009`、不重建 `acceptance_reviews`/`git_deliveries`/`merge_records`。
- 不新增 API 端点、动作键或角色；适配器仅由测试与后续切片直接调用。
- 不接真实 GitHub 远端 PR/Actions/分支保护（`[需开发]`）；不虚构远端保护。
- 严禁 `git push`、`git reset --hard`、`git clean -fdx`、改全局 git config、写宿主仓库 `<redacted-repo-root>`。
- 不改 `Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot。
- 不做跨物理机断电、27 项本地 TCP、GUI 浏览器与付费调用（`[待验证]`）。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `control_plane/git_adapter.py` | 新增（唯一新增业务模块） |
| `tests/stage4_multimodule_e2e/` | 新增测试包（conftest/helpers/用例） |
| 既有 `control_plane/*` | 零改动 |
| `migrations/*` | 零改动（含 `009`） |
| 既有测试文件 | 零改动（195 项回执不得被本切片重写） |

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝、单对象统一 404 | 适配器不接收 actor/token，不参与鉴权；E2E 沿用既有 API 鉴权 |
| 账本不可变 | `acceptance_reviews`/`git_deliveries`/`merge_records` append-only | 适配器只读仓库与只写 Git 对象/ref（受控合并），不改控制面账本 |
| 交付头绑定 | 交付 `head_sha` 不可变；CI 以 `delivery_id + head_sha + check_name` 为键 | 适配器采集的真实 `head_sha` 原样进入 `create_delivery`；返工必须新 head + 新 attempt + 新 CI/层 |
| 合并语义 | `create_merge` 既有 422/403/404/409 顺序、S2 gate、M1–M3 | 适配器只负责产生真实 `merge_sha`；账本与门禁仍由 `create_merge` 判定 |
| 迁移纪律 | `001`–`009` 冻结、动态断言 | 本切片零迁移；既有测试断言零改动 |
| 宿主保护 | 不写宿主仓库、不改全局配置 | 适配器拒绝宿主仓库路径；所有命令 `shell=False` 且 `git config --local` 仅由测试夹具在临时仓执行 |
| 诚实证据 | 五类标签、回执不覆盖 | 回执标 `[文档依据·未实测]`；真实 GitHub/跨机标 `[需开发]`/`[待验证]` |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 本机 `git` 支持 `merge-tree --write-tree` | `[实测]`：`git version 2.54.0.windows.1`，`git merge-tree -h` 列出 `--write-tree` | 不支持时走 §5.3 纯只读回退；仍不可判定则 fail-closed（`clean=False` + `check_failed`） |
| `tempfile` + `git config --local` 可构造真实多模块仓/worktree | `[实测]`：S5 E2E 夹具已用同法 | 不依赖真实远端；测试自建仓 |
| 既有 `create_delivery` 接受显式 `base_sha`/`head_sha`/`changed_files` | `[实测]`：`cabinet.py` 交付写入与 S1 快照冻结 | 适配器输出字段名与既有请求体一致 |
| 返工路径：MVP-B 直接 `reopen` 仅适用于 `functional` 失败已进入 `test_failed` | `[实测]`：`tests/stage2_mvp_e2e` MVP-B | 本切片 `functional` 通过后仍 `test_passed`，须 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`；不改状态机 |
| `evaluate_merge_gate` 要求 `test_passed` 与 review 头匹配 | `[实测]`：`xingbu.py` 839–874 | E2E-4B/4C 按既有返工流程重走 |
| 本切片零迁移即可闭环 | 契约要求 | 若发现缺失字段，回到契约评审，不自行加迁移 |

## 5. 功能设计

### 5.1 适配器安全不变量（写死）

- **入口校验**：`repo_path` 必须是绝对路径、存在、为目录；`git rev-parse --show-toplevel` 解析出的顶层必须与 `repo_path` 归一化后一致（`Path.resolve()`，大小写按平台规则）。否则结构化错误 `invalid_repo_path`。
- **宿主保护**：适配器构造时接收 `forbidden_roots`（默认包含调用进程当前仓库顶层与宿主仓库根）；任何 `repo_path` 位于其下或等于之 → `forbidden_repo`。本切片测试只使用 `tempfile` 临时仓。
- **参数校验**：ref/branch 必须匹配 `^(?!-)[A-Za-z0-9._/-]{1,200}$`、无 `..`、无空白/控制字符、不以 `-` 开头；`target_branch` 额外经 `git check-ref-format --branch` 校验。所有 Git 调用都先完成校验再进入 `subprocess.run`。
- **命令执行**：全部 `subprocess.run(list[str], shell=False, cwd=<显式 repo_path>, timeout=<显式上限>, capture_output=True)`；不使用 `os.system`/`shell=True`/字符串拼接；不允许 `git push`、`reset --hard`、`clean -fdx`、`config --global`、`checkout --force`。
- **选项注入防护**：所有可能接受路径/模式的命令显式使用 `--` 分隔符（如 `git diff <base> <head> --`、`git status --porcelain --`）；对 `git merge`/`rev-parse` 这类 ref 参数不使用路径分隔的命令，仅接受经正则与 `git check-ref-format` 校验的分支名，或 40 位 SHA / `refs/heads/` 全名，且禁止 `-` 开头。
- **失败结构化**：适配器抛 `GitAdapterError(code, message, details)`；E2E 断言错误码而非文本。
- **零宿主写入**：所有 Git 命令只以 `cwd=repo_path` 运行；适配器不读取/不写入宿主仓库；NEG-4A 用宿主 `git status --porcelain` 前后快照证明零改动。

### 5.2 `inspect_delivery_diff(repo_path, base_ref, head_ref)`

- 解析：`git rev-parse --verify <base_ref>^{commit}` 与 `<head_ref>^{commit}`，必须为 40 位小写十六进制；`base_sha == head_sha` → `empty_diff`。
- 路径：`git diff --name-only -z <base_sha> <head_sha> --`；输出按字节解码后统一 `/`、去重、排序；拒绝绝对路径、`..` 段、空段与 `Plan/` 之外的危险路径（与既有 `_safe_relative` 口径一致，但适配器不依赖 Web 层）。
- 摘要：`git diff --shortstat <base_sha> <head_sha> --` 与文件数/增删行数组合为确定性字符串（无时间戳、无主机信息、排序稳定）；同时返回 `diff_sha256`（对“base_sha + head_sha + 排序后路径 + shortstat”做 SHA-256）。
- 返回：

```text
{
  "base_sha": <40 hex>,
  "head_sha": <40 hex>,
  "changed_files": [<normalized relative paths>],
  "diff_summary": <deterministic string>,
  "diff_sha256": <64 hex>
}
```

- 只读：不写 ref/index/worktree；允许 Git 读取对象库。

### 5.3 `check_merge_clean(repo_path, target_branch, head_ref)`

- 解析 `target_branch` 与 `head_ref` 为 commit SHA（40 位）；`git merge-base` 必须存在（无共同祖先 → `unrelated_histories`）。
- **首选**（本机 `git 2.54.0`，输出格式由 Grok 实测转写，`[文档依据·未实测]`）：`git merge-tree --write-tree --name-only --no-messages <target_sha> <head_sha>`。
  - 退出码 `0`：stdout 必须**仅一行** 40 位小写树 OID → `clean=True`、`conflict_files=[]`；若行数/格式不符 → `check_failed`（fail-closed）。
  - 退出码 `1`：**首行仍是 40 位树 OID，必须丢弃首行**，仅将后续非空行按换行拆分、规范化为 `/` 相对路径，作为 `conflict_files`；若丢弃首行后无任何非空路径行 → `check_failed`（严禁把树 OID 当作冲突文件），`clean=False`。
  - 其他退出码 → `check_failed`。
  - 说明：`--write-tree` 只写松散 Git 对象，不修改 ref/index/worktree；不视为工作树污染。
- **版本检测**：首次调用执行 `git merge-tree -h`，检测到 `--write-tree` 即用首选；未检测到走回退。
- **纯只读回退**：`git merge-tree --trivial-merge <base_sha> <target_sha> <head_sha>`。
  - **该模式无论有无冲突退出码均为 0，禁止复用首选的 0/1 规则**；
  - 干净输出（如 `added in remote`，无冲突标记）→ `clean=True`、`conflict_files=[]`；
  - 冲突输出（`changed in both`/`CONFLICT` 等冲突标记）→ `clean=False`，解析冲突路径；
  - 输出不可判定 → `check_failed`（fail-closed）。
- **保证**：无论首选/回退，均不执行 `git merge`、不写 worktree；结尾用 `git status --porcelain` 断言与调用前一致（若不一致 → `worktree_mutated` 并如实报错）。
- 返回：`{"clean": bool, "conflict_files": [paths], "target_sha": ..., "head_sha": ..., "method": "merge-tree-write-tree"|"merge-tree-trivial"}`。

### 5.4 `execute_controlled_merge(repo_path, target_branch, head_ref, *, expected_base_sha, message)`

执行前置（任一失败即结构化拒绝，不产生 merge commit）：

1. `repo_path` 合法且非宿主；`target_branch`/`head_ref` 通过 §5.1 校验；`message` 非空、长度 ≤ 200；
2. 调用前工作区已干净地检出 `target_branch`：`git symbolic-ref --short HEAD` 必须等于 `target_branch`（否则 `not_on_target_branch`），且 `git rev-parse HEAD` 必须等于 `expected_base_sha`（否则 `base_sha_drift`）；
3. `git status --porcelain` 必须为空（否则 `dirty_worktree`）；
4. `check_merge_clean` 必须 `clean=True`（否则 `merge_conflict` 并返回冲突路径）；
5. 临时仓 `git config --local user.name` 与 `user.email` 必须已存在（身份仅由临时仓本地配置提供；缺失 → `identity_missing`；适配器绝不写 `--global`）；
6. `head_ref` 必须可解析且一侧为**功能分支**（40 位 SHA 或 `refs/heads/<feature-branch>` 全名）。

执行：

- `git merge --no-ff --no-edit -m <message> <head_ref>`：合并一侧必须是 **`head_ref`**（功能分支的 40 位 SHA 或 `refs/heads/<feature-branch>` 全名，天然防选项注入）；**严禁把 `target_branch` 合并进它自己**；不得使用 `shell=True`。
- 成功：`git rev-parse HEAD` 得 40 位 `merge_sha`，断言其与目标分支原 SHA、`head_sha` 均不同；返回 `{"merge_sha": ..., "target_branch": ..., "base_sha": <expected_base_sha>, "head_sha": ...}`。

失败与回退：

- 合并冲突或非零退出：**仅当 `MERGE_HEAD` 存在时**执行 `git merge --abort`（唯一允许的“回退”命令）；随后 `git status --porcelain` 必须为空，否则 `merge_restore_failed`；无 `MERGE_HEAD` 时不执行 abort。
- 绝不执行 `git reset --hard`/`git clean`/`git checkout --force`；不以破坏性命令“保证洁净”。
- 结果码：`merge_conflict`、`dirty_worktree`、`not_on_target_branch`、`base_sha_drift`、`identity_missing`、`invalid_ref`、`merge_failed`、`merge_restore_failed`。

### 5.5 `run_local_module_check(repo_path, argv, *, timeout_seconds)`

- 入口校验：`argv` 为非空 `list[str]`，每项为 `str`、无 NUL；`argv[0]` 不得为空；不得包含 `shell` 元字符（仅作记录，不参与解释，实际仍 `shell=False`）；`timeout_seconds` ∈ `[1, 600]`。
- 执行：`subprocess.run(argv, cwd=repo_path, shell=False, timeout=timeout_seconds, capture_output=True)`；标准输出与错误合并，按 UTF-8/replace 解码。
- 上限与截断：输出最多保留 64 KiB，超出置 `truncated=True`；超时 → `exit_code=-1`、`timed_out=True`。
- 脱敏：命中既有敏感模式（GitHub token/AWS/OpenAI/Bearer/私钥等）时替换为 `<redacted>`，不写日志。
- 证据：`evidence_sha256 = SHA256(exit_code + "\n" + truncated 标记 + "\n" + 脱敏后输出)`；返回：

```text
{
  "exit_code": <int>,
  "timed_out": <bool>,
  "truncated": <bool>,
  "output_summary": <redacted, <=64KiB>,
  "evidence_sha256": <64 hex>,
  "duration_ms": <int>
}
```

- **到 `CiCheckRecord` 的显式映射规则（写死）**：
  - `CiCheckRecord.exit_code` 仅接受 `0..255`：`status="passed"` 必须为 `0`；`status="failed"` 必须为 `1..255`；超时返回的 `-1` 会被既有 schema 以 422 拒绝。
  - `exit_code == 0` → 上报 `status="passed"`, `exit_code=0`；
  - `exit_code ∈ 1..255` → 上报 `status="failed"`, `exit_code=<原值>`；
  - 超时（`timed_out=True` / `exit_code=-1`）**不得原样上报**：调用方必须映射为 `exit_code=124`（落在 `1..255`）并上报 `status="failed"`，或直接拒绝上报；
  - 调用方必须补齐 `check_name`、`head_sha`（当前 delivery 头）、`run_ref`（`^[A-Za-z0-9._:/#-]{1,200}$`，建议 `local/<head_sha>/<check_name>`）与**新 `Idempotency-Key`**；`evidence_sha256` 沿用本函数的确定性公式，不得由调用方重算。

### 5.6 端到端套件（`tests/stage4_multimodule_e2e/`）

夹具：`tempfile.TemporaryDirectory` + 真实多模块仓（`docs/`、`services/api/`、`migrations/` 三个目录与文件）+ 独立 `git worktree` + `git config --local user.name/user.email/commit.gpgsign=false` + 临时 SQLite WAL + `SyncASGIClient`；禁用 `tmp_path`，helper 不以 `test` 开头。

- **E2E-4A（M1 文档快通道）**：`docs/` 规则（`required_ci_checks=["docs"]`、无额外层、M1）→ worktree 真实修改 docs 文件并提交 → 适配器 `inspect_delivery_diff` 采集真实 SHA/路径/摘要 → `create_delivery` 冻结 M1 快照 → 适配器 `run_local_module_check` 运行真实文档检查并上报 CI `passed` → 刑部 `functional` 通过 → `merge-gate-check` 全绿 → `execute_controlled_merge` 真实 `--no-ff` 合并 → `create_merge` 写入 `merge_records`（M1）→ 内阁回奏。断言目标分支文件内容与 `merge_sha`。
- **E2E-4B（M2 多模块失败返工回归闭环）**：
  1. `services/api/` 规则（`unit` CI + `security` 层 + M2）→ 真实修改并交付，冻结 M2 快照；
  2. `functional` 之前任务仍 `testing` 且无 review：`merge-gate-check` 只返回 `task_blocked` 与 `missing_xingbu_acceptance`，`create_merge` 不会进入模块门禁；
  3. 先让刑部 `functional` 通过（任务进入 `test_passed`）；此时**尚未向 `ci-checks` 上报任何 CI 记录、也未提交 `security` 层**（本地校验命令可先跑或延后，但向 `ci-checks` 的上报必须挪到第 4 步断言之后）；
  4. 在 `test_passed` 且无 CI、无 `security` 层时执行拦截断言：`merge-gate-check` 的 `reasons` 同时包含 `module_ci_missing` 与 `review_layer_missing`；`create_merge`（请求 `M1`）返回 409，主错误码取 `module_reasons[0]` 即 `module_ci_missing`，且两条都在 `reasons` 中（该 409 不含合并级别；`M1` 自动提升 `M2` 在后续最终成功的 `create_merge` 响应与 `merge_records` 中断言）；
  5. 之后再向 `ci-checks` 上报本地模块校验 `passed`，再由刑部 `security` 层打回 `failed`（仍 `test_passed`）；返工必须显式 `block`（→ `blocked`）→ `reopen`（→ `ready`）→ 重新领租约 → `start_execution`（→ `running`）→ `execution_succeeded`（→ `awaiting_test`）→ 新 `create_delivery`（attempt 必须已 `succeeded`）→ `start_test`（→ `testing`）→ 新 `acceptance_reviews` 与多层重验；
  6. worktree 修复提交得到 `head_sha_2` + 新 attempt/新 delivery；
  7. 换头错误码（精确）：旧 review 对新头门禁为 `sha_mismatch`；旧 CI 对新头为 `module_ci_missing`；向**旧 delivery** 传新 `head_sha` 登记 CI 才是 `409 head_sha_mismatch`；用旧 review 对新 delivery 合并为 `409 acceptance_sha_mismatch`；
  8. 对新头重跑真实 CI、重新 `functional` 与 `security` 通过；受控合并；校验目标分支真实文件内容与 `merge_sha`。
- **E2E-4C（M3 跨模块防降级 + 快照免疫 + 冲突阻断 + 换头审批失效）**：
  1. 同时改 `docs/` 与 `migrations/` → 冻结 M3 快照（`docs` M1 + `migrations` M3 → max M3）；删除 `migrations` 规则后旧交付仍 M3；
  2. **先补齐当前头**：当前头 CI 全部 `passed`、`functional` 与所需多层全部 `passed`、任务到 `test_passed`；
  3. `agent_service` 请求 M1 → 403 `m3_requires_governor`（只有先补齐 CI/层与 `test_passed`，才不会被门禁 409 提前拦截）；
  4. `supreme_governor` 无审批请求 → 409 `m3_approval_missing`；
  5. `supreme_governor` 为**旧 `head_sha_1`** 签发一条真实 `merge_approvals` 记录（绑定旧 delivery/head/revision）；
  6. 目标分支提前提交制造真实冲突 → `check_merge_clean` 检出并阻断；在 worktree 内解决冲突并提交，产生新 `head_sha_2`；
  7. 按 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery(base=当前 target SHA, head=head_sha_2) → start_test → 新 functional/多层` 重走；
  8. 旧 M3 审批对新头触发 409 `m3_approval_stale`；补齐新头 CI/多层与新 M3 审批后受控合并成功，校验真实 `merge_sha` 与文件内容。
- **NEG-4A（适配器安全负向）**：空/非法 `argv`、含 NUL 参数、`-` 开头的 ref/branch、`..` 越界路径、脏工作树执行合并、`expected_base_sha` 漂移、宿主仓库路径拒绝、`check_merge_clean` 前后 `git status` 一致、适配器调用前后宿主 `git status --porcelain` 完全一致。

### 5.7 错误码与结构化异常

| 错误码 | 场景 |
|---|---|
| `invalid_repo_path` | 非绝对/不存在/非 Git 顶层 |
| `forbidden_repo` | 命中宿主仓库或禁止根 |
| `invalid_ref` / `invalid_branch` | 空、`-` 开头、`..`、非法字符、`check-ref-format` 失败 |
| `invalid_argv` / `invalid_timeout` | argv 空/非字符串/含 NUL；超时越界 |
| `empty_diff` | base 与 head 相同或无变更 |
| `unrelated_histories` / `check_failed` | 无共同祖先/检测或回退输出不可判定（fail-closed） |
| `dirty_worktree` / `not_on_target_branch` / `base_sha_drift` / `identity_missing` | 合并前置不满足（脏树/未检出目标分支/基线漂移/本地身份缺失） |
| `merge_conflict` / `merge_failed` / `merge_restore_failed` | 冲突/执行失败/回退后仍不洁净 |
| `worktree_mutated` | 只读检测或检查执行后发现工作树被改动 |

## 6. 验收标准

### 6.1 功能验收

- [ ] ADAPT-01：真实仓库 `inspect_delivery_diff` 返回 40 位 `base_sha`/`head_sha`、排序去重后的正斜杠路径、确定性摘要与 `diff_sha256`。
- [ ] ADAPT-02：非法 repo/ref/branch/argv 全部结构化拒绝；`-` 开头 ref 不得到达 Git。
- [ ] ADAPT-03：`merge-tree --write-tree` 退出码 0 仅接受单行 40 位树 OID；退出码 1 丢弃首行、仅收集后续路径；丢弃后无路径 fail-closed；`--trivial-merge` 回退不看退出码（恒 0）；前后 `git status` 一致。
- [ ] ADAPT-04：无冲突返回 `clean=True`；构造冲突返回 `clean=False` 与正确 `conflict_files`（不含树 OID）。
- [ ] ADAPT-05：当前已干净检出 `target_branch` 且 `HEAD == expected_base_sha`，合并一侧为 `head_ref`（40 位 SHA 或 `refs/heads/<feature>`）；真实 `--no-ff` 合并，`merge_sha` 为 40 位且不等于 base/head。
- [ ] ADAPT-06：脏工作树、`not_on_target_branch`、`base_sha_drift`、冲突均拒绝；仅 `MERGE_HEAD` 存在时才 `merge --abort`，回退后 `status` 干净；全程无 `push`/`reset --hard`/`clean`。
- [ ] ADAPT-07：`run_local_module_check` 返回真实退出码、超时/截断标记、脱敏摘要与确定性 `evidence_sha256`；`exit_code` 仅 `0..255` 可上报，超时 `-1` 映射 124 或拒绝；调用方补 `check_name`/`head_sha`/`run_ref`/新幂等键。
- [ ] E2E-4A/4B/4C/NEG-4A：按 §5.6 闭环，断言真实 Git 文件内容与控制面账本/门禁结果。

### 6.2 负向与零退化

- [ ] 适配器拒绝宿主仓库路径；宿主 `git status --porcelain` 前后零差异。
- [ ] 旧 `head_sha` 的 CI 对新头为 `module_ci_missing`；旧 review 对新头门禁为 `sha_mismatch`；向旧 delivery 传新头登记 CI 为 409 `head_sha_mismatch`；旧 review 对新 delivery 合并为 409 `acceptance_sha_mismatch`；返工必须新 attempt + 新 head + 新 CI/层。
- [ ] 层 `failed` 不改变任务生命周期；返工按 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test` 重走。
- [ ] 超时 `-1` 不原样上报 CI；`0..255` 以外被 422 拒绝，超时映射 124 或拒绝上报。
- [ ] `migrations/001`–`009` 零改动；既有测试文件零改动；既有 195 项回执不重写。
- [ ] 未注册规则项目行为与错误码不变（本切片不触碰既有推导）。

### 6.3 工程证据标准

```text
真实 diff/SHA → create_delivery 冻结快照 → 真实本地检查 → CI 台账
→ 刑部 functional/security 多层 → merge-gate-check → 受控 --no-ff 合并
→ create_merge(merge_sha) → 目标分支文件内容校验
```

- 全程 `tempfile` + `git config --local`；不得写入宿主仓库或仓库内 `.runtime`。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| `merge-tree --write-tree` 版本差异 | 只读检测不可用 | 哦鲸鲸 | 首次检测 + `--trivial-merge` 回退 + fail-closed；ADAPT-03 覆盖 |
| Git 选项注入 | 任意命令执行风险 | 哦鲸鲸 | ref/branch/argv 正则与 `check-ref-format`；NEG-4A |
| 合并失败留下脏工作树 | 后续证据不可信 | 哦鲸鲸 | 仅 `merge --abort` 回退并断言 `status` 干净；禁止 reset/clean |
| 适配器误写宿主仓库 | 污染主工作区 | 哦鲸鲸 | `forbidden_roots` 拒绝 + NEG-4A 前后状态对照 |
| 返工流程与既有状态机冲突 | E2E-4B/4C 不可闭环 | 哦鲸鲸 | MVP-B 直接 `reopen` 仅适用 `test_failed`；本切片 `functional` 通过后仍 `test_passed`，必须 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`；不改状态机 |
| 真实 GitHub/跨机验证缺失 | 不能宣称远端闭环 | 团队/环境 | `[需开发]`/`[待验证]` |
| merge-tree 退出码解析误判 | 树 OID 被当作冲突文件 | 哦鲸鲸 | 退出码 0 仅单行 OID；1 丢弃首行；空路径 fail-closed；ADAPT-03/04 |
| 超时 `-1` 误上报 CI | 422 或证据污染 | 哦鲸鲸 | `0..255` 显式映射；`-1`→124 或拒绝；ADAPT-07 |
| 本切片零迁移不足 | 若缺字段需回到契约 | 哦鲸鲸 | 先只读核对；缺口走契约修订，不自行加迁移 |

## 8. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST4-S2-01）；适配器与测试 S4-S2 起 |
| 测试与结果 | 本批未跑 pytest；仅文档检查（任务计划 §6） |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 适配器、E2E 套件、Grok 复核与产品刑部验收 |
| 阻塞原因 | 无（等待 ST4-S2-01 契约准入） |

## 9. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：适配器四接口与安全不变量、只读冲突检测与回退、受控合并、检查证据、E2E-4A/4B/4C、NEG-4A、零迁移与零宿主写入 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 1 轮返工：`merge-tree` 首行树 OID 解析与 `--trivial-merge` 恒 0 回退；受控合并一侧改 `head_ref`/当前分支与 `HEAD` 校验/仅 `MERGE_HEAD` 时 abort；E2E-4B/4C 对齐状态机与精确错误码；`exit_code` 0..255 映射（超时 124 或拒绝） | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：清理 4 处“直接 reopen”旧句（MVP-B 仅适用 `test_failed`，本切片须 `block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`）；E2E-4B 缺 CI/缺层拦截断言移至 `functional` 通过、`test_passed` 之后；`functional` 前仅 `task_blocked`/`missing_xingbu_acceptance` | 待三次准入；不改变现有实现 |
| v0.4 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 3 轮返工：E2E-4B 第 3/4 步顺序修正——先 `functional` 通过且**尚未上报任何 CI/未提交 `security` 层**，再断言 `module_ci_missing`/`review_layer_missing` 与 `create_merge` 409 主码 `module_ci_missing`（含两条 reasons），最后才上报 CI 并打回 `security` 进入 `block` 返工 | 待四次准入；不改变现有实现 |

## 10. 准入检查（编码前）

- [x] 能追溯到有效 CORE（CORE-007/008 主；001/003/015 支撑）与阶段 4 路线
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变与合并分级边界已确认（不新增路由/角色/迁移）
- [x] 非目标明确（不改 001–009、不接真实 GitHub、不写宿主仓库）
- [x] 正常、失败、异常与零破坏路径均有可执行验收（§5–§6）
- [ ] 本机 Git 版本与回退行为经 Grok 复核确认（任务计划 §5）

## 11. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST4-S2-01 评审 | — |
| 治理批准（如需要） | 所有者 | 不涉及新权限/迁移 | — |