# 阶段 2–5 通用控制面 CI 工作流与历史工程收口集成契约方案

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.6 |
| 日期 | 2026-11-24 |
| 任务 | `INT-B01-01`（工作线 B 首单） |
| 工作树 | `.runtime/worktrees/stage2-5-ci-integration-closure` |
| 分支 | `feat/stage2-5-ci-integration-closure`（基线 `main` `7d8331d` / PR #17） |
| 依据 | [AGENTS.md](../../AGENTS.md)、[总路线图](stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[补充协议](../standards/autonomous-stage2-9-supplement.md) |
| 证据等级 | 本方案中所有技术结论均标注 `[实测]` / `[文档依据·未实测]` / `[需开发]` / `[待验证]` |

### 修订历史

| 版本 | 日期 | 修订人 | 修订说明 |
|---|---|---|---|
| v0.1 | 2026-11-24 | 千问大小姐 | 初始版本。完成主线工程只读核查、7 切片 `git merge-tree` 冲突探测（全 clean）、通用控制面 CI 工作流（Job 1–3）及 Batch-2～4 收口批次划分。 |
| v0.2 | 2026-11-24 | 千问大小姐 | 经 Grok 独立复核首轮评审，完成 4 项必改硬伤修订：<br>1. **Job 2 动态目录发现**：接通测试目录自动发现，显式排除 `tests/stage1_gui_v02`，解决硬编码未合入目录导致 pytest 收集报错缺陷；<br>2. **Job 1 浅克隆与 diff 门禁修正**：显式设置 `fetch-depth: 0`，PR 采用 `base...sha`、push 采用 `before..sha`（含初始/空 before 兜底），修复 `HEAD~1` 漏检与浅克隆报错；<br>3. **Job 3 GUI 回归兼容性修正**：采纳推荐方案 A，使用 `windows-2025` Runner（预装 Edge，与阶段 1 `w12-full-regression.yml` 运行时环境一致），钉扎 `playwright==1.65.2` 与 `psutil==7.2.2`，首跑如实标为 `[待验证]`；记录 Job 1/Job 2 在 `ubuntu-24.04` 下 Python 3.14 依赖库 Linux wheel 已由 Grok 核准可用；钉扎 `ruff` 版本范围；<br>4. **实测数据与状态对账**：纠正 `main` 阶段 2 为 5 目录 63 项 `def test_`；纠正阶段 3/4/5 用例数（阶段 3 为 55 项、阶段 4 为 37 项、阶段 5 为 33 项）；依据千巡巡查实测补充本地与远端 `main`（`7d8331d`）一致性核验与全仓唯一 open PR #8 状态分析；清理盘符敏感字面量；纠正 Batch-2 线性包含说明与 ST6-S1 现状表述；<br>5. **Grok 第 1 轮补充口径对齐（同版并入）**：PR 事件明确检出并核验 `github.event.pull_request.head.sha`（push 事件核验 `github.sha`），diff 口径统一为 PR `base.sha...HEAD`、push `before..HEAD`；§1.3 补入 7 切片相对各自父提交的文件数实测值（18 / 10 / 18 / 20 / 8 / 20 / 21）并修正共享文件仅涉及 5 个切片；§1.4 修正 `tests/stage1_worker` 为 69 项（其中 27 项为本机沙箱受阻 TCP 项）；新增 §3.5 授权边界统一声明，§3.3 与 §6.2 同句对齐。 |
| v0.3 | 2026-11-24 | 千问大小姐 | 按 Grok 完整版补充意见与总管核验意见最终收口（保留 v0.1/v0.2 全部历史）：<br>1. **Job 1 PR 检出与 diff 口径固化**：PR 事件显式检出 `github.event.pull_request.head.sha` 并核验 `HEAD` 与其一致（push 核验 `github.sha`）；`fetch-depth: 0`；PR 用 `base.sha...HEAD`，push 用 `BEFORE...${{ github.sha }}`，空/全零 before 兜底 `HEAD~1 HEAD`；<br>2. **实测数字与 PR #8 表态**：§1.3 文件数列（18/10/18/20/8/20/21）与共享文件仅 5 切片修改、§1.4 `stage1_worker` 69 项（27 项受阻）均保持实测口径；§5 PR #8 行明确表态“Batch-1 不改 W12、不把 PR #8 当未落地依赖、本方案不合并 PR #8”；<br>3. **授权边界四处同句**：§3.1、§3.3、§3.4、§6.2 与 §3.5 使用同一句；§3.4 清除陈旧的 ST6-S1 `[待准入]` 旧表述，统一为“当前 `main` 无 `tests/stage6*`，阶段 6 在独立隔离工作树另行并行推进”；§6.2 第 4 步明确须在 Batch-1 首绿与各批独立门禁/复核前提下逐批推进，批准本方案不构成自动合流授权。 |
| v0.4 | 2026-11-24 | 千问大小姐 | 按 Grok 第 2 轮复核最后 2 处精准微调收口（保留 v0.1–v0.3 历史）：<br>1. **阶段 3 用例数口径修正**：`c808b46` 上三个 `tests/stage3*` 目录共 55 个 `def test_` 且无 `parametrize`（ST3-S1 20 + ST3-S2 20 + ST3-S3 15），pytest 收集同为 55 项；全文清除阶段 3 旧口径中的参数化用例数字表述；<br>2. **权威句补全并五处逐字统一**：将“批准本方案不构成任何合流授权”写入 §3.5 唯一权威句，§3.1、§3.3、§3.4、§3.5、§6.2 五处逐字一致使用完整权威句。 |
| v0.5 | 2026-11-24 | 千问大小姐 | Batch-1 实施期实测收口（保留 v0.1–v0.4 历史；**§3.1/§3.3/§3.4/§3.5/§6.2 五处权威句与阶段 3 的 55 项口径零改动**）：<br>1. **Ruff 精确豁免与版本对齐**：`[实测]` 在 `7d8331d` 上 `ruff check --no-cache control_plane/ tests/ scripts/` 有 8 处阶段 1 既有 E402（`tests/stage1/run_checks.py` 3 处、`tests/test_stage0_artifacts.py` 1 处、`scripts/stage1_api_checks.py` 2 处、`scripts/stage1_api_direct_checks.py` 2 处）；`control_plane/` 本身 0 告警。故采用**按文件精确豁免**：仅上述 4 个冻结历史文件豁免 `E402`，`control_plane/` 与所有新文件保持零豁免；`ruff` 钉扎 `>=0.15.0,<0.16.0`（对齐本机实测 0.15.10），该完整命令实测 `All checks passed!`、EXIT=0；<br>2. **Job 2 补装 `psutil==7.2.2` + `pip check`**：`[实测]` `tests/stage1_worker/test_worker_daemon_unit.py:71,92` 依赖 `resources.psutil`，与 W12/Job 3 对齐；<br>3. **Job 2 动态发现空目录防错**：脚本改为 `if dirs: print('\n'.join(dirs))` 并以 `mapfile -t TEST_DIRS` 按行读入，避免空目录时读入空串绕过空值检查。 |
| v0.6 | 2026-11-24 | 千问大小姐 | Batch-1 PR #18（Actions Run `#45411942055`）首跑实测收口（保留 v0.1–v0.5 历史；**§3.1/§3.3/§3.4/§3.5/§6.2 五处权威句与阶段 3 的 55 项口径零改动**）：<br>1. **首跑结果**：`[实测]` `Checkout`（PR head `ref` + `fetch-depth: 0`）、`Verify checked-out SHA`、Python 3.14 + 依赖 + `ruff` 安装、`git diff --check`、`Ruff check`（4 文件精确 `--per-file-ignores`）全部一次通过；仅 `Verify stage 0 baseline` 因 Runner 账号名假阳性失败；<br>2. **精确源码根因**：`[实测]` `scripts/verify_stage0.py:16-17` 与 `tests/test_stage0_artifacts.py:15-16` 均以 `HOME = Path.home()`、`USERNAME = HOME.name` 取当前账号名，而 `sensitive_hit()` 把 `HOME` 与 `USERNAME` 同时列为敏感候选；GitHub Ubuntu Runner 的 `$HOME` 目录名即账号名，使 `USERNAME="runner"`，将仓库内正常英文技术词 `runner` 判为敏感用户名泄露；<br>3. **修复口径**：`Verify stage 0 baseline` 与 `Run unittest suite` 两个 `shell: bash` 步骤内用 `mktemp -d` 生成运行时随机临时目录并 `trap 'rm -rf "${ci_home}"' EXIT` 自动清理，以 `HOME="${ci_home}"` 前缀执行，使 `Path.home().name` 为随机目录名（如 `tmp.XXXXXXXXXX`）而绝不写入仓库文本；**不在 YAML 内写死任何静态 HOME 目录名**，否则该字面量会命中工作流文件自身再次失败；<br>4. **零触碰边界**：不修改 `scripts/verify_stage0.py`、`tests/test_stage0_artifacts.py`、`w12-full-regression.yml`，完整保留全部真实敏感模式扫描。 |

---

## 1. 现状只读核查

### 1.1 当时主线（`main` `7d8331d`）工程状态（历史快照）

**`[实测]`** 以下结论在当时的隔离工作树内只读探测得到，仅用于追溯该方案制定时的工程状态；当前主线与工程状态以 [README](../../README.md)、[总路线图](stage2-9-roadmap.md) 与 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md) 为准。

| 维度 | 状态 |
|---|---|
| 提交 | `7d8331d6` Merge PR #17: docs(stage5): sync ST5-S2 release rollback checkpoint and ST6-S1 readiness |
| `control_plane/` 模块 | `admission.py`、`api.py`、`cabinet.py`、`db.py`、`intent.py`、`models.py`、`schemas.py`、`service.py`、`xingbu.py`、`__init__.py`、`__main__.py`（11 文件） |
| `control_plane/worker/` | `client.py`、`daemon.py`、`resources.py` |
| `migrations/` | `001_initial.sql` → `006_git_merge_cabinet.sql`（6 文件） |
| `tests/` 目录结构 | • `tests/test_stage0_artifacts.py`：根目录阶段 0 产物验证（25 项 unittest）<br>• `tests/stage1/`：阶段 1 核心服务层（4 文件，13 项 `def test_`）<br>• `tests/stage1_gui_v02/`：阶段 1 Web GUI 双视口测试（2 文件，2 项 `def test_`，依赖 Playwright + Edge）<br>• `tests/stage1_worker/`：阶段 1 Worker 调度与租约（9 文件，69 项 `def test_`，含本机沙箱受阻 27 项）<br>• `tests/stage2*`：阶段 2 控制面测试，共 **5 个目录、63 项 `def test_`**（`stage2` 26 + `stage2_admission` 10 + `stage2_cabinet` 10 + `stage2_mvp_e2e` 6 + `stage2_xingbu` 11，共 5 测试文件）<br>• **当前 `main` 上无 `tests/stage3*`、`tests/stage4*`、`tests/stage5*`、`tests/stage6*` 目录**（阶段 6 ST6-S1 在独立隔离工作树另行并行推进，不影响本方案） |
| 依赖 | `requirements-control-plane.txt`（fastapi/uvicorn/SQLAlchemy/pydantic/httpx/pytest 固定版本）；**无 `pyproject.toml`** |
| 现有 CI | `.github/workflows/w12-full-regression.yml`：`pull_request: labeled`（仅 `w12-full-regression` 标签）、仅适用于 `feat/stage1-worker-lease-gui-v02` 分支、`windows-2025` Runner、三目录 `tests/stage1 tests/stage1_worker tests/stage1_gui_v02`、37 文件冻结快照验证 |
| 阶段 2 S1–S5 | 已随 PR #10 `ebbdb8c` 按方案 A 冷启动合入 `main` `ebbdb8c`（合后主线 108/108，`[文档依据·未实测]`），后续 PR #11–#17 为文档同步 |

### 1.2 七切片与主线 merge-tree 冲突探测结果

**`[实测]`** 使用 `git merge-tree --write-tree --name-only --no-messages 7d8331d <sha>` 对 7 个历史工程提交逐一探测，结果如下：

| 切片 | Commit | merge-tree 结果树 | 内容冲突文件 |
|---|---|---|---|
| ST3-S1 | `a6782b5` | `f318376` | **无**（clean） |
| ST3-S2 | `3fd48ed` | `181fc87` | **无**（clean） |
| ST3-S3 | `1560f2a` | `0b16163` | **无**（clean） |
| ST4-S1 | `3ac7f17` | `ac58629` | **无**（clean） |
| ST4-S2 | `013dc60` | `3a15517` | **无**（clean） |
| ST5-S1 | `e523c34` | `9bf58d2` | **无**（clean） |
| ST5-S2 | `c808b46` | `f0f7476` | **无**（clean） |

**结论：** 所有 7 个切片与当前 `main` `7d8331d` 的 `merge-tree --write-tree` 结果树全部成立且无内容冲突（clean merge）。这意味着 7 个切片的改动可以与主线干净地合并，不存在文件内容重叠冲突标记。

### 1.3 七切片增量改动范围与真实用例统计

**`[实测]`** 以下是每个切片相对于其**直接前驱**的增量改动及新增测试目录/用例核验数据：

| 切片 | 改动文件数（相对父提交） | 增量控制面修改 | 新增迁移 | 新增测试目录 | 真实用例数（`def test_`） |
|---|---|---|---|---|---|
| ST3-S1 | 18 | `api`、`cabinet`、`intent`、`models`、`schemas`、`service`（6M） | `007` | `tests/stage3_worker_fencing/`（5A） | 20 项（`test_fencing_concurrency` 9 + `test_handoff_queries` 11） |
| ST3-S2 | 10 | `worker/client`、`worker/daemon`、`worker/resources`（3M，**仅 `worker/*`**） | — | `tests/stage3_worker_daemon/`（5A） | 20 项（`test_client_contract` 7 + `test_daemon_fencing` 13） |
| ST3-S3 | 18 | `api`、`models`、`schemas`、`service`、`worker/client`、`worker/daemon`（6M） | `008` | `tests/stage3_worker_pool_queue/`（4A） | 15 项（`test_worker_pool_queue` 15） |
| **阶段 3 小计** | 46（3 切片） | — | `007`–`008` | 3 个目录（14A） | **55 项 `def test_`（无 `parametrize`，pytest 收集同为 55 项）** |
| ST4-S1 | 20 | `api`、`cabinet`、`models`、`schemas`、`service`、`xingbu`（6M） | `009` | `tests/stage4_multimodule_ci/`（5A） | 26 项（`test_merge_tier` 9 + `test_multimodule_ci` 17） |
| ST4-S2 | 8 | `git_adapter.py`（1A，**仅新增该文件，未触碰 `api`/`models`/`schemas`/`service`**） | — | `tests/stage4_multimodule_e2e/`（5A） | 11 项（`test_adapter` 8 + `test_e2e_regression` 3） |
| **阶段 4 小计** | 28（2 切片） | — | `009` | 2 个目录（10A） | **37 项 `def test_`** |
| ST5-S1 | 20 | `api`、`models`、`schemas`、`service`（4M）+ `bugs.py`（1A） | `010` | `tests/stage5_bug_lifecycle/`（5A） | 13 项（`test_bug_lifecycle` 9 + `test_bug_migrations` 4） |
| ST5-S2 | 21 | `api`、`models`、`schemas`、`service`（4M）+ `release.py`（1A） | `011` | `tests/stage5_release_rollback/`（5A） | 20 项（`test_migrations` 4 + `test_release_rollback` 16） |
| **阶段 5 小计** | 41（2 切片） | — | `010`–`011` | 2 个目录（10A） | **33 项 `def test_`** |

> **文件数口径：** 上表“改动文件数”为 `git diff --name-only <sha>^ <sha>` 的实测结果（含文档、迁移与测试文件），非仅控制面代码文件数。

**高频修改共享文件（4 个）：** `control_plane/api.py`、`control_plane/models.py`、`control_plane/schemas.py`、`control_plane/service.py`。**`[实测]`** 这 4 个文件**仅在 ST3-S1、ST3-S3、ST4-S1、ST5-S1、ST5-S2 共 5 个切片被修改**；ST3-S2 仅改 `control_plane/worker/*`（`client.py`、`daemon.py`、`resources.py`），ST4-S2 仅新增 `control_plane/git_adapter.py`，二者均未触碰这 4 个共享文件——不得表述为“7 切片均修改 4 个共享文件”。

**依赖链关系：** 切片间呈严格累积线性链式依赖（ST3-S1 `a6782b5` → ST3-S2 `3fd48ed` → ST3-S3 `1560f2a` → ST4-S1 `3ac7f17` → ST4-S2 `013dc60` → ST5-S1 `e523c34` → ST5-S2 `c808b46`），必须严格按序合流。

### 1.4 现有 CI 与目标 CI 的缺口

**`[文档依据·未实测]`** `.github/workflows/w12-full-regression.yml` 仅适用于阶段 1 `feat/stage1-worker-lease-gui-v02` 分支的三目录测试，触发条件为 `labeled` 事件，Runner 为 `windows-2025`。阶段 2–5 的测试套件（`tests/stage2*`、`tests/stage3*`、`tests/stage4*`、`tests/stage5*`）**无任何通用 CI 覆盖**。当前缺口：

| 缺口 | 说明 |
|---|---|
| `tests/stage1_worker`（**共 69 项**） | 本机沙箱长期受阻的为其中 **27 项 TCP/本地网络相关项**，全部 69 项整体仍标 `[待验证]` |
| `tests/stage1_gui_v02` Playwright | 本机缺 Playwright 环境，`test_gui_v02_dom.py:309` 写死 `channel="msedge"`，`[待验证]` |
| `tests/stage2*`（5 目录，63 用例） | 无 CI 覆盖，合入 main 时回执 108/108 来自本地 `[文档依据·未实测]` |
| `tests/stage3*`（3 目录，55 项 `def test_`，pytest 收集同为 55 项） | 仅在本地分支提交，未合入 `main`，无 CI，仅 Grok 工程复核 `[文档依据·未实测]` |
| `tests/stage4*`（2 目录，37 用例） | 仅在本地分支提交，未合入 `main`，无 CI，仅 Grok 工程复核 `[文档依据·未实测]` |
| `tests/stage5*`（2 目录，33 用例） | 仅在本地分支提交，未合入 `main`，无 CI，仅 Grok 工程复核 `[文档依据·未实测]` |

---

## 2. Batch-1：通用多阶段控制面 CI 工作流设计

### 2.1 设计原则

- **保留 `w12-full-regression.yml` 零改动**：阶段 1 W12 工作流是历史基线与阶段 1 冻结依据，绝对不修改、不触碰。
- **权限最小化**：`permissions: contents: read`，无任何写权限与外部凭据持久化。
- **零付费调用与零外网密钥**：完全使用本地临时 SQLite 与同机模拟服务，不依赖任何付费模型、外部供应商 API 或外网私密密钥。
- **精确绑定 PR 最新 head SHA**：`pull_request` 事件下 `github.sha` 是 GitHub 合成的 merge commit（`refs/pull/<n>/merge`），**不是 PR head**。因此必须显式检出并核验 `github.event.pull_request.head.sha`；`push` 事件核验 `github.sha`。完整克隆（`fetch-depth: 0`）后，PR 静态 diff 用 `base.sha...HEAD`（merge-base 三点比较），push 用 `before..HEAD`。
- **不替代产品刑部验收**：CI 绿色是工程代码准入的基础门禁，不等同于产品级端到端验收通过。

### 2.2 触发条件与路径过滤

```yaml
name: CI Control Plane

on:
  pull_request:
    branches:
      - main
    paths:
      - 'control_plane/**'
      - 'migrations/**'
      - 'tests/**'
      - 'scripts/**'
      - 'requirements-control-plane.txt'
      - '.github/workflows/ci-control-plane.yml'
  push:
    branches:
      - main
    paths:
      - 'control_plane/**'
      - 'migrations/**'
      - 'tests/**'
      - 'scripts/**'
      - 'requirements-control-plane.txt'
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-cp-${{ github.event.pull_request.number || github.run_id }}
  cancel-in-progress: true
```

**说明：** 路径过滤确保纯文档修改（如 `docs/**`、`Plan/**`）不触发 CI，节省 Runner 资源。并发控制在 PR 推送新 commit 时自动终止旧运行。

### 2.3 Job 结构与执行规范

工作流拆分为 3 个高度聚焦的独立 Job：

```
                    ┌─────────────────────────┐
                    │  Job 1: static-gate     │
                    │  (ubuntu-24.04, 快速失败) │
                    └───────────┬─────────────┘
                                │
        ┌───────────────────────┴───────────────────────┐
        ▼                                               ▼
┌───────────────────────────────┐       ┌───────────────────────────────┐
│ Job 2: control-plane-tests    │       │ Job 3: gui-regression        │
│ (ubuntu-24.04, 动态探测回归)    │       │ (windows-2025, 预装 Edge GUI) │
└───────────────────────────────┘       └───────────────────────────────┘
```

#### Job 1：`static-gate`（静态与必检门禁）

```
Runner: ubuntu-24.04
Timeout: 15 minutes
```

| 步骤 | 详细实现与关键命令 | 目的与防护机制 |
|---|---|---|
| Checkout | `uses: actions/checkout@v4`<br>`with:`<br>&nbsp;&nbsp;`ref: ${{ github.event_name == 'pull_request' && github.event.pull_request.head.sha \|\| github.sha }}`<br>&nbsp;&nbsp;`persist-credentials: false`<br>&nbsp;&nbsp;`fetch-depth: 0` | **`[实测]`** 两个要点：<br>1. **必须显式检出 PR head**：`pull_request` 事件下默认 `github.sha` 指向 GitHub 合成的 merge commit（`refs/pull/<n>/merge`），直接检出会测试到与 PR head 不同的树；<br>2. **必须 `fetch-depth: 0`**：解决默认浅克隆（`depth: 1`）导致 `HEAD~1` 报错及多 commit PR 漏检前序提交的问题。 |
| SHA 校验 | `EXPECTED="${{ github.event_name == 'pull_request' && github.event.pull_request.head.sha \|\| github.sha }}"`<br>`ACTUAL=$(git rev-parse HEAD)`<br>`echo "expected=$EXPECTED actual=$ACTUAL"`<br>`if [ "$ACTUAL" != "$EXPECTED" ]; then echo "SHA mismatch"; exit 1; fi` | 校验实际检出提交等于事件声明的目标 SHA（PR 为 `pull_request.head.sha`，push 为 `github.sha`），防止退化为合成 merge commit 或悬空提交。 |
| Python 3.14 | `uses: actions/setup-python@v5`<br>`with:`<br>&nbsp;&nbsp;`python-version: "3.14"`<br>&nbsp;&nbsp;`cache: pip`<br>&nbsp;&nbsp;`cache-dependency-path: requirements-control-plane.txt` | 统一步伐。Grok 独立复核实测确认 `pydantic==2.13.4`、`fastapi==0.143.0`、`SQLAlchemy==2.0.49` 在 Linux x86_64 下均有轮子可用。 |
| 依赖安装 | `pip install -r requirements-control-plane.txt`<br>`pip install "ruff>=0.15.0,<0.16.0"` | 钉扎生产依赖与 linter 版本范围（`ruff` 对齐本机实测 `0.15.10`）。 |
| `git diff --check` | PR 触发时：<br>`git diff --check "${{ github.event.pull_request.base.sha }}...HEAD"`<br>Push 触发时：<br>`BEFORE="${{ github.event.before }}"`<br>`if [ -z "$BEFORE" ] \|\| [ "$BEFORE" = "0000000000000000000000000000000000000000" ]; then`<br>&nbsp;&nbsp;`git diff --check HEAD~1 HEAD`<br>`else`<br>&nbsp;&nbsp;`git diff --check "$BEFORE...${{ github.sha }}"`<br>`fi` | **`[实测]`** 严格检查行尾与空白冲突。<br>PR 采用三点 `base.sha...HEAD`，以 merge-base 为比较基点，避免 base 分支前进带入无关差异；push 采用三点 `before...github.sha`（checkout 已核验 `HEAD == github.sha`），并对首次 push / 空 before / 全零 before 兜底为 `HEAD~1 HEAD`。<br>PR 右端用 `HEAD`（已核验等于 `pull_request.head.sha`）；push 右端用 `github.sha`（已核验等于 `HEAD`）。 |
| Ruff 检查 | `python -B -m ruff check --no-cache control_plane/ tests/ scripts/`<br>&nbsp;&nbsp;`--per-file-ignores "tests/stage1/run_checks.py:E402"`<br>&nbsp;&nbsp;`--per-file-ignores "tests/test_stage0_artifacts.py:E402"`<br>&nbsp;&nbsp;`--per-file-ignores "scripts/stage1_api_checks.py:E402"`<br>&nbsp;&nbsp;`--per-file-ignores "scripts/stage1_api_direct_checks.py:E402"` | **`[实测]` 精确豁免（非全局放宽）**：当前 `main` `7d8331d` 上共有 **8 处阶段 1 既有 `E402`**——`tests/stage1/run_checks.py` 3 处、`tests/test_stage0_artifacts.py` 1 处、`scripts/stage1_api_checks.py` 2 处、`scripts/stage1_api_direct_checks.py` 2 处（均为 `sys.path.insert` 后导入的既有写法）；`control_plane/` 本身 0 告警。故**仅对这 4 个冻结历史文件豁免 `E402`**，`control_plane/` 与所有新文件保持零豁免；该完整命令实测 `All checks passed!`、EXIT=0。 |
| `verify_stage0` | `ci_home="$(mktemp -d)"`<br>`trap 'rm -rf "${ci_home}"' EXIT`<br>`HOME="${ci_home}" python -B scripts/verify_stage0.py` | 阶段 0 基线、文档结构、未追踪敏感词、状态标签严格验证。<br>**`[实测]` 必须以隔离 `HOME` 执行**：脚本第 16–17 行用 `HOME = Path.home()` / `USERNAME = HOME.name` 取账号名，`sensitive_hit()` 又把二者列为敏感候选；GitHub Ubuntu Runner 的 `$HOME` 目录名即账号名，会产生 `USERNAME="runner"`，把仓库内正常技术词 `runner` 误判为用户名泄露。改用 `mktemp -d` 随机临时目录后 `Path.home().name` 为随机名，且**不得在 YAML 内写死静态 HOME 目录名**（该字面量会命中工作流文件自身再次失败）。 |
| `stage1_checks` | `python -B scripts/stage1_checks.py` | 阶段 1 服务层无持久化验证。 |
| unittest 全量 | `ci_home="$(mktemp -d)"`<br>`trap 'rm -rf "${ci_home}"' EXIT`<br>`HOME="${ci_home}" python -B -m unittest discover -s tests -q` | 运行根目录与测试套件中的标准 unittest（当前 `main` 包含 25 项）。<br>**`[实测]` 同一隔离 `HOME` 必须沿用**：`tests/test_stage0_artifacts.py:15-16` 与 `verify_stage0.py` 采用相同的 `Path.home().name` 取用户名逻辑，若此步骤不隔离 `HOME`，在 Ubuntu Runner 上仍会复现 `runner` 假阳性。 |

#### Job 2：`control-plane-tests`（控制面动态全量回归）

```
Runner: ubuntu-24.04
Timeout: 30 minutes
```

| 步骤 | 详细实现与关键命令 | 目的与防护机制 |
|---|---|---|
| Checkout + Setup | 同 Job 1（含 PR head `ref` 检出、`fetch-depth: 0`、Python 3.14 + `requirements-control-plane.txt`） | 统一运行环境，并确保收集与执行针对 PR head 真实源码。 |
| 依赖安装 | `python -m pip install --disable-pip-version-check --no-input -r requirements-control-plane.txt`<br>`python -m pip install --disable-pip-version-check --no-input "psutil==7.2.2"`<br>`python -m pip check` | **`[实测]`** `tests/stage1_worker/test_worker_daemon_unit.py:71,92` 依赖 `resources.psutil`；`psutil==7.2.2` 与 W12 / Job 3 钉扎一致，`pip check` 校验依赖一致性。 |
| **动态目录发现与 pytest 执行** | **执行脚本：**<br>```bash<br>mapfile -t TEST_DIRS < <(python - <<'PY'<br>import pathlib<br>p = pathlib.Path('tests')<br>dirs = [<br>    d.as_posix() for d in sorted(p.iterdir())<br>    if d.is_dir()<br>    and d.name.startswith('stage')<br>    and d.name != 'stage1_gui_v02'<br>    and any(d.glob('test_*.py'))<br>]<br>if dirs:<br>    print('\n'.join(dirs))<br>PY<br>)<br>if [ "${#TEST_DIRS[@]}" -eq 0 ]; then<br>  echo "No stage test directories discovered"<br>  exit 1<br>fi<br>printf 'Discovered test directories: %s\n' "${TEST_DIRS[@]}"<br>python -B -m pytest -p no:cacheprovider "${TEST_DIRS[@]}" -v --tb=short --junitxml=junit-control-plane.xml<br>``` | **`[实测]` 修正动态衔接与隔离：**<br>1. 动态扫描 `tests/stage*` 且包含 `test_*.py` 的有效测试目录；<br>2. **显式排除 `tests/stage1_gui_v02`**，避免因缺少浏览器环境导致整个控制面失败；<br>3. 兼容当前 `main`（自动发现 `stage1`、`stage1_worker`、`stage2*` 共 7 目录，不尝试收集不存在的 `stage3*`–`stage5*`）；<br>4. 在后续 Batch-2～4 合流后自动感知扩展，无需任何 CI 文件变更；<br>5. 以 `mapfile -t` 按行读入数组，`if dirs:` 保证空目录时输出为空而非 1 个空串，避免绕过空值检查；<br>6. 显式添加 `-p no:cacheprovider` 避免污染 `.pytest_cache`。 |
| 结果归档 | `uses: actions/upload-artifact@v4`<br>`if: always()`<br>`with:`<br>&nbsp;&nbsp;`name: junit-control-plane`<br>&nbsp;&nbsp;`path: junit-control-plane.xml`<br>&nbsp;&nbsp;`retention-days: 7` | 确保任何失败用例在 PR UI 中可视化可查。 |

**关于 `tests/stage1_worker`（共 69 项，其中 27 项为本机沙箱受阻的 TCP/本地网络项）：** 本机受 Windows 命名管道/本地网络沙箱限制长期受阻（`[待验证]`）。在 GitHub Ubuntu-24.04 Runner 环境下，采用纯 SQLite 与本地进程通信，预期能够完整跑通，CI 首次上线将提供全部 69 项的第一手实测证据。

#### Job 3：`gui-regression`（Web GUI 双视口端到端回归）

```
Runner: windows-2025
Timeout: 20 minutes
```

| 步骤 | 详细实现与关键命令 | 目的与防护机制 |
|---|---|---|
| Runner 选择 | `runs-on: windows-2025` | **`[实测]` 采纳推荐方案 A（零改动阶段 1 测试源码）：**<br>`tests/stage1_gui_v02/test_gui_v02_dom.py:309` 明确写死 `channel="msedge"`。`windows-2025` 镜像自带 Microsoft Edge，与阶段 1 冻结工作流 `w12-full-regression.yml` 运行时完全一致。若在 Ubuntu 上运行 Chromium 会直接触发 `pytest.fail`。 |
| Checkout + Setup | `actions/checkout@v4`<br>&nbsp;&nbsp;`ref: ${{ github.event_name == 'pull_request' && github.event.pull_request.head.sha \|\| github.sha }}`<br>&nbsp;&nbsp;`fetch-depth: 0`<br>`actions/setup-python@v5`（Python 3.14） | 与 Job 1 同一口径：显式检出 PR head（而非合成 merge commit）并完整克隆，确保 GUI 回归针对 PR 真实源码。 |
| 依赖安装 | `python -m pip install --disable-pip-version-check --no-input -r requirements-control-plane.txt`<br>`python -m pip install --disable-pip-version-check --no-input "psutil==7.2.2" "playwright==1.65.2"`<br>`python -m pip check` | **严格对齐 W12**：钉扎 `psutil==7.2.2` 与 `playwright==1.65.2`，杜绝未钉扎依赖导致版本漂移。 |
| Edge 预检 | `pwsh:`<br>`$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"`<br>`if (-not (Test-Path $edge)) { $edge = "C:\Program Files\Microsoft\Edge\Application\msedge.exe" }`<br>`if (-not (Test-Path $edge)) { throw "Microsoft Edge is not installed" }` | 运行前快速阻断缺失浏览器的环境。 |
| GUI 测试运行 | `python -m pytest -p no:cacheprovider tests/stage1_gui_v02 -v --tb=short --junitxml=junit-gui.xml` | 执行 1440px 与 390px 双视口 DOM 交互验证（含 Workbench、Console、Worker 视图）。 |
| 结果归档 | `uses: actions/upload-artifact@v4`<br>`if: always()`<br>`with:`<br>&nbsp;&nbsp;`name: junit-gui`<br>&nbsp;&nbsp;`path: junit-gui.xml`<br>&nbsp;&nbsp;`retention-days: 7` | 保存 GUI 测试回执。 |

**环境差异与首跑状态：** 虽然 Windows-2025 具有 Edge 且对齐 W12，但在全新的控制面 CI 工作流中，该 Job 首跑在真实 Runner 上的执行结果仍客观标记为 **`[待验证]`**。

### 2.4 外部真实环境缺口（CI 不覆盖项声明）

以下内容属于**外部真实环境依赖或治理保留项**，明确声明不在 CI 自动化覆盖范围内，任何成员不得将 CI 绿色表述为下述能力已就绪：

| 缺口项目 | 真实环境需求 | 现状与证据等级 |
|---|---|---|
| 跨物理机断电与节点接力 | 需两台以上独立断电硬件与网络分流 | `[需开发]` — 现有测试仅覆盖单机 SQLite/进程模拟 |
| GitHub 分支保护与状态检查强制 | 需 GitHub 组织仓/专业版分支保护策略配置 | `[待验证]` — 当前依赖本地与 CI 自检门禁 |
| 真实 LLM 供应商 API 调用与配额轮换 | 需接入外网真实 Key 与计费调用 | `[暂不可行]` — 硬性红线严禁付费调用，额度控制为桩实现 |
| Android 真机环境与移动端视口 | 需真实 Android 设备/SDK/Gradle 构建链 | `[需开发]` — 阶段 5/8 主观体验与移动真机所有者保留 |
| 真实远端多 Worker 物理并发 | 需独立物理机或跨主机通信守护进程 | `[需开发]` — 当前为本地 loopback 线程/多进程模拟 |
| 阶段 2 产品刑部独立验收 | 需产品刑部依据 Master PRD 全量体验与裁决 | `[待验证]` — **阶段 2 尚未宣布产品级关闭，Grok/CI 不能替代** |

---

## 3. Batch-2～Batch-4：阶段 3–5 七切片安全集成收口路径

### 3.1 集成前提与治理边界

在推进工程代码合流前，必须严格满足以下准入关口：

1. **Batch-1 通用 CI PR 已合入 `main` 且在 GitHub Actions 首次运行全绿**；
2. **严守产品刑部独立验收边界**：阶段 2 控制面代码合入 `main` 系经所有者方案 A（一次性冷启动特批）落地，但真实端到端产品验收尚未完成。阶段 3–5 工程代码合流必须保持**独立批次、独立 PR、Grok 独立复核**，不得未经授权打包合流；
3. **主线单线性与迁移连续性**：所有合流批次必须确保 `migrations/` 连续且严格无缺口（`001` → `011`），每次合并后全量静态检查与测试通过。

**授权边界统一口径（§3.1 / §3.3 / §3.4 / §3.5 / §6.2 逐字同一句）**：Batch-1 是当前可实施的 M2 基础设施（不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8）；Batch-2～4 只是工程合流候选（门禁为最新 `main`、无冲突、适用 CI 覆盖最新 PR head、Grok 复核通过后由千巡串行合并）；**批准本方案不构成任何合流授权**；合流不等于宣布阶段 2/3/4/5 关闭，也不替代产品刑部验收；产品刑部验收通过前，不再合并新的阶段 2 工程代码 PR（方案 A 已合入的 S1–S5 不重复合并）。

### 3.2 批次划分与迁移依赖

基于 `git merge-tree` 实测无冲突结论，以及切片提交链依赖关系，划分为 3 个工程批次：

```
migrations: 001~006 (main) ──> 007~008 (Batch-2) ──> 009 (Batch-3) ──> 010~011 (Batch-4)
```

| 批次 | 覆盖阶段 | 包含切片与关键提交 | 对应迁移 | PR 性质 |
|---|---|---|---|---|
| **Batch-2** | 阶段 3 | ST3-S1（`a6782b5`）+ ST3-S2（`3fd48ed`）+ ST3-S3（`1560f2a`） | `007`、`008` | 核心 Worker 栅栏、守护进程与任务队列工程合流 |
| **Batch-3** | 阶段 4 | ST4-S1（`3ac7f17`）+ ST4-S2（`013dc60`） | `009` | 多模块 CI 合并阶梯与 E2E 回归套件工程合流 |
| **Batch-4** | 阶段 5 | ST5-S1（`e523c34`）+ ST5-S2（`c808b46`） | `010`、`011` | 缺陷生命周期账本与发布回滚账本工程合流 |

### 3.3 每批集成操作规范

**授权边界统一口径（§3.1 / §3.3 / §3.4 / §3.5 / §6.2 逐字同一句）**：Batch-1 是当前可实施的 M2 基础设施（不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8）；Batch-2～4 只是工程合流候选（门禁为最新 `main`、无冲突、适用 CI 覆盖最新 PR head、Grok 复核通过后由千巡串行合并）；**批准本方案不构成任何合流授权**；合流不等于宣布阶段 2/3/4/5 关闭，也不替代产品刑部验收；产品刑部验收通过前，不再合并新的阶段 2 工程代码 PR（方案 A 已合入的 S1–S5 不重复合并）。

#### Batch-2（阶段 3：ST3-S1 + ST3-S2 + ST3-S3）

- **基线**：最新 `main`（已合入 Batch-1 CI 工作流，commit SHA `7d8331d` 后续）
- **来源与结构**：提交 `1560f2a`（`feat/stage3-s3-worker-pool-queue`）在其父提交链中**已经线性完整包含了 `a6782b5`（ST3-S1）与 `3fd48ed`（ST3-S2）**。
- **推荐合流方式**：
  为保持清晰的阶段历史拓扑，采用合流分支保留阶段 3 完整线性历史：
  1. `git checkout -b feat/stage3-batch-merge main`
  2. 合并操作（选其一，推荐方式 A）：
     - **方式 A（整批 `--no-ff`）**：`git merge --no-ff 1560f2a -m "feat(stage3): integrate S1–S3 worker fencing, daemon, pool queue (migrations/007-008)"`，保留 S1→S2→S3 的完整父提交链；
     - **方式 B（分段 `--no-ff`）**：依次执行 `git merge --no-ff a6782b5` → `git merge --no-ff 3fd48ed` → `git merge --no-ff 1560f2a`。
  3. **本地验证**：
     - `python -B scripts/verify_stage0.py`
     - `python -B scripts/stage1_checks.py`
     - `python -B -m unittest discover -s tests -q`
     - 运行阶段 3 新增测试（`tests/stage3*` 共 55 项 `def test_`）
  4. **送审与合并**：交付只读证据至 Grok 独立审查；开 PR 指向 `main`；触发通用 CI 全绿后，由千巡按规范合并。

#### Batch-3（阶段 4：ST4-S1 + ST4-S2）

- **基线**：最新 `main`（已完成 Batch-2 合入）
- **来源**：提交 `013dc60`（`feat/stage4-s2-multimodule-e2e-regression`，已线性包含 `3ac7f17` ST4-S1）。
- **操作**：从最新 `main` 建立分支，`git merge --no-ff 013dc60`（或分步合入 `3ac7f17` 后合入 `013dc60`）；验证阶段 4 新增测试（`tests/stage4*` 共 37 项）；Grok 独立复核；开 PR 经通用 CI 验证后合并。

#### Batch-4（阶段 5：ST5-S1 + ST5-S2）

- **基线**：最新 `main`（已完成 Batch-3 合入）
- **来源**：提交 `c808b46`（`feat/stage5-s2-release-rollback-ledger`，已线性包含 `e523c34` ST5-S1）。
- **操作**：从最新 `main` 建立分支，`git merge --no-ff c808b46`（或分步合入 `e523c34` 后合入 `c808b46`）；验证阶段 5 新增测试（`tests/stage5*` 共 33 项）；Grok 独立复核；开 PR 经通用 CI 验证后合并。

### 3.4 冲突预防与治理红线

1. **`[实测]` 零代码冲突保证**：7 切片各自对 `main` 的 `merge-tree` 均 clean。由于后一阶段累积继承前一阶段，按顺序合流不会引入行级冲突。
2. **测试断言值同步**：合并中需注意迁移数量断言（如从 6 个扩展为 8 个、9 个、11 个），确保测试断言按最新迁移版本同步。
3. **红线绝不逾越**：
   - 不得将阶段 2–5 代码合流与阶段 6 混淆：当前 `main` 上无 `tests/stage6*`，阶段 6 在独立隔离工作树另行并行推进，不与本方案混淆；
   - 不得用 Grok 工程审查或 CI 绿色替代产品刑部验收。

**授权边界统一口径（§3.1 / §3.3 / §3.4 / §3.5 / §6.2 逐字同一句）**：Batch-1 是当前可实施的 M2 基础设施（不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8）；Batch-2～4 只是工程合流候选（门禁为最新 `main`、无冲突、适用 CI 覆盖最新 PR head、Grok 复核通过后由千巡串行合并）；**批准本方案不构成任何合流授权**；合流不等于宣布阶段 2/3/4/5 关闭，也不替代产品刑部验收；产品刑部验收通过前，不再合并新的阶段 2 工程代码 PR（方案 A 已合入的 S1–S5 不重复合并）。

### 3.5 授权边界统一声明（Batch-1 / Batch-2～4）

本节为全文授权边界的唯一权威表述；§3.1、§3.3、§3.4、§6.2 及任何对外汇报必须使用同一句，不得简写为更强的授权。

**授权边界统一口径（§3.1 / §3.3 / §3.4 / §3.5 / §6.2 逐字同一句）**：Batch-1 是当前可实施的 M2 基础设施（不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8）；Batch-2～4 只是工程合流候选（门禁为最新 `main`、无冲突、适用 CI 覆盖最新 PR head、Grok 复核通过后由千巡串行合并）；**批准本方案不构成任何合流授权**；合流不等于宣布阶段 2/3/4/5 关闭，也不替代产品刑部验收；产品刑部验收通过前，不再合并新的阶段 2 工程代码 PR（方案 A 已合入的 S1–S5 不重复合并）。

**补充边界：** CI 首绿只证明自动化门禁可运行，不构成任何阶段验收。

---

## 4. 验证与回滚策略

### 4.1 本工作树当前验证命令

在工作树路径 `.runtime/worktrees/stage2-5-ci-integration-closure` 内执行：

| 校验项 | 命令 | 预期标准 |
|---|---|---|
| 基线合规 | `python -B scripts/verify_stage0.py` | 输出全部 PASS，零警告，零报错 |
| 空白与行尾 | `git --no-optional-locks diff --check` | 无任何输出（无 CRLF，无末尾多余空格） |
| 工作区纯洁度 | `git --no-optional-locks status --short` | 仅 `?? docs/plans/stage2-5-ci-and-integration-closure-plan.md` 1 个未跟踪文件 |
| 换行检查 | 统计 `\r\n` 与 `\n` | 纯 LF 格式，CRLF = 0 |

### 4.2 CI 落地后验证路线

**`[实测]` 首跑回执（PR #18 / Actions Run `#45411942055`）**：`Checkout`（PR head `ref` + `fetch-depth: 0`）、`Verify checked-out SHA`、Python 3.14 + 全部依赖 + `ruff` 安装、`git diff --check`、`Ruff check`（4 文件精确 `--per-file-ignores`）**均一次通过**；仅 `Verify stage 0 baseline` 因 Ubuntu Runner 的 `$HOME` 目录名即账号名（`USERNAME="runner"`）产生用户名假阳性而失败。v0.6 已按上述根因在两个步骤内以 `mktemp -d` 隔离 `HOME` 修复，待下次触发复核。

1. **Batch-1 PR 触发**：推送 `.github/workflows/ci-control-plane.yml`，在 GitHub Actions 观察 3 个 Job 执行时长与退出码；
2. **Ubuntu 环境实测验证**：核查 `tests/stage1_worker` 全部 69 项（含 27 项本机沙箱受阻项）在 Linux Runner 上的通过率，给出正式实测结论；
3. **Windows-2025 GUI 回归**：观察 Playwright + Edge 在 Windows Runner 上的 DOM 交互回执与截图产物；
4. **动态探测验证**：验证 Job 2 是否准确收集当前 `main` 的 7 个 `stage*` 目录，无报错退出。

### 4.3 故障回滚机制

- **CI 工作流故障**：仅影响自动化测试门禁，不影响业务主线。若首跑出现环境异常，立即推送修复 commit，无需回滚业务代码。
- **批次合并回滚**：合流 PR 若在 CI 或合后测试发现回退，通过标准 `git revert -m 1 <merge-commit-sha>` 撤销合流，严禁对 `main` 执行 `git reset --hard` 或 `git push --force`。

---

## 5. 风险、未决与全仓状态对账

| 事项 | 现状核验事实 | 应对措施与治理结论 |
|---|---|---|
| **远端 `main` 对账** | **`[实测]`** 依据千巡 V2.0 巡查，本地 `main` 与远端 `origin/main` 均完全一致，当时 SHA 为 `7d8331d62b9f1a717994b4681b8fdc86748c4838`（截至当时的历史快照，不代表当前主线）。 | 状态完全对齐，合流基线确定为 `7d8331d`。 |
| **全仓唯一 open PR #8** | **`[实测]`** 仓库当前仅存在 1 个 open PR：[PR #8](https://github.com/hayden726020/Imperial-loop/pull/8)（分支 `chore/patrol-code-health-20261124`，提交 `58a20ac`，仅删除 `ci/w12/checkout_contract.py:6` 未用 `import sys`，当前与 `main` 零冲突）。 | **本方案明确表态**：Batch-1 不改 W12，不把 PR #8 当作未落地依赖，本方案不合并 PR #8；其最终处置仍由总管/所有者裁决（“为保持阶段 1 冻结目录零触碰而关闭”或“按 M1 卫生清理合入”），本方案不越权操作。 |
| **阶段 6 ST6-S1 边界** | 当前 `main`（`7d8331d`）上**无 `tests/stage6*` 目录**。阶段 6 由工作线 A 在独立隔离工作树另行并行推进，保持 `[待准入]`。 | 本方案专注于阶段 2–5 控制面与历史工程收口，与 ST6-S1 物理隔离、互不干扰。Job 2 动态探测确保 ST6 未来就绪时自动兼容。 |
| **产品刑部独立验收未闭环** | 阶段 2 控制面虽已入 `main`，但真实端到端产品验收未宣布关闭；阶段 3–5 亦未进行产品验收。 | 明确区分“工程代码合并”与“产品功能关闭”。合流方案仅解决工程集成与 CI 门禁，产品验收权由产品刑部与所有者保留。 |
| **Playwright GUI 兼容性** | `test_gui_v02_dom.py` 硬编码 `channel="msedge"`。 | 采纳推荐方案 A，使用 Windows-2025 Runner 并钉扎依赖版本，首跑保持 `[待验证]`。 |
| **`stage1_worker` 69 项中 27 项沙箱受阻** | 本机环境沙箱限制本地网络/命名管道。 | 待 Batch-1 CI 在 Ubuntu Runner 跑出全部 69 项的首份实测回执。 |

---

## 6. 交付物与下一步计划

### 6.1 本单交付物

- [x] `docs/plans/stage2-5-ci-and-integration-closure-plan.md`（**v0.6** 修订版落盘完成，保留 v0.1–v0.5 历史）
- [x] `.github/workflows/ci-control-plane.yml`（Batch-1 通用控制面 CI 工作流，含 v0.6 的隔离 `HOME` 首跑修复）

### 6.2 下一步路线图

1. **Grok 独立复核（第 2 轮）**：提交 v0.5 方案供 Grok 复核，确认 4 项必改硬伤、3 项补充精确口径、v0.3/v0.4 收口项与 v0.5 的 Ruff 精确豁免/Job 2 依赖与空目录防错均已闭环；
2. **总管/所有者准入审批**：Grok 签署通过后，由总管 哈基米 审批准入 Batch-1；
3. **Batch-1 实施（M2 基础设施）**：新建工作分支 `feat/ci-control-plane`，创建 `.github/workflows/ci-control-plane.yml` 并提 PR 验证首绿。边界见 §3.5：不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8；
4. **Batch-2～4 逐批送审（非自动合流）**：在满足 Batch-1 首绿及各批独立门禁/复核前提下逐批推进。**授权边界统一口径（§3.1 / §3.3 / §3.4 / §3.5 / §6.2 逐字同一句）**：Batch-1 是当前可实施的 M2 基础设施（不改业务代码、不改 `w12-full-regression.yml`、不把 PR #8 当作未落地依赖、不合并 PR #8）；Batch-2～4 只是工程合流候选（门禁为最新 `main`、无冲突、适用 CI 覆盖最新 PR head、Grok 复核通过后由千巡串行合并）；**批准本方案不构成任何合流授权**；合流不等于宣布阶段 2/3/4/5 关闭，也不替代产品刑部验收；产品刑部验收通过前，不再合并新的阶段 2 工程代码 PR（方案 A 已合入的 S1–S5 不重复合并）。

### 6.3 纪律重申

- 本单为纯规划与只读探测，严禁编写 `.yml`、代码、SQL 或测试；
- 严禁触碰 `Plan/`、`w12-full-regression.yml`、`chore/stage0-bootstrap` 及其他工作树；
- 不跑 pytest、不 commit、不 push；
- 严格区分证据标签，全文档杜绝泄露本机私密路径与环境信息。
