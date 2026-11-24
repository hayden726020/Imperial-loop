# 阶段 4 S2 本地多模块端到端与返工回归检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST4-S2 工程复核检查点；阶段 4 S1–S2 纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `c622228120297fe3fb3a1eb6597adfd50be5c210`（PR #14，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3` / PR #13 `51dab65`）；远端未复核 |
| 范围 | 阶段 4 第一切片 ST4-S1 与第二切片 ST4-S2（本地多模块 Git/Worktree 执行适配器与返工回归端到端整合）的分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **ST4-S1 与 ST4-S2 均已通过 Grok 工程复核并在本地隔离分支提交；均未合入 `main`、未开工程 PR、未产品验收；阶段 4 未关闭；阶段 2、3 未关闭** |
| 下一可续接 | ST5-S1（CORE-009 Bug 自动闭环：`BugReport → BugCase(去重) → FixTask → 目标环境复测 → 关闭`）处于 `[待准入]` |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 4 S1 检查点台账](stage4-s1-multimodule-ci-checkpoint.md)、[阶段 3 S3 队列检查点台账](stage3-s3-worker-pool-queue-checkpoint.md)、[阶段 3 S1–S2 检查点台账](stage3-s1-s2-worker-checkpoint.md)、[S1–S4 检查点台账](stage2-s1-s4-control-plane-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 2/3/4 完成。ST4-S2 的两份已准入 v0.4 契约、`control_plane/git_adapter.py` 与 `tests/stage4_multimodule_e2e/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 阶段 4 完整检查点总览

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 | 状态 |
|---|---|---|---|---|---|---|
| ST4-S1 | `feat/stage4-s1-multimodule-ci-merge-tier` | `1560f2aef88af019e2fd3a4a93565270d7561374`（ST3-S3） | `3ac7f178ea6747745a13d9332b27081cca722cae` | CORE-007 / CORE-008（主）；001/003/015（支撑） | Grok ST4-S1-08 首轮通过 | 本地提交；未合入 `main` |
| ST4-S2 | `feat/stage4-s2-multimodule-e2e-regression` | `3ac7f178ea6747745a13d9332b27081cca722cae`（ST4-S1） | `013dc60d7d1875814633405d2eacaf1e50ffe38f` | CORE-007 / CORE-008（主）；001/003/015（支撑） | Grok ST4-S2-08 第 2 轮通过 | 本地提交；未合入 `main` |

两切片均为本地隔离分支提交：未推送、未开工程 PR、未合入 `main`；工程复核不等于产品刑部验收。阶段 4 的工程链在此完成“真实本地多模块 Git/Worktree → 真实 diff/SHA → 快照 → CI/多层 → 受控合并 → 返工回归”的本地闭环，但阶段 4 尚未产品级关闭。

## 2. ST4-S2 详情

- 范围：`8 files changed, 2168 insertions(+)`（纯新增 8 文件，已跟踪文件零改动）。
- 代码：新增 `control_plane/git_adapter.py`（532 行，SHA-256 `19462f3c9db586442d5772218065f827017ee7fba230ec832171b0ac627eee48`）。
- 契约：两份已准入 v0.4 冻结契约随分支提交——子 PRD（306 行，SHA-256 `a53ca3ccbba72c1a7e2c7467c0039f007f744b8c9649057afdbe7f066bddb155`）与任务计划（175 行，SHA-256 `b407062d3d0997a3140c47399a7f03230db502e590af081786e0eb74fb7ad3d9`）；`main` 尚无该文件。
- 测试：新增 `tests/stage4_multimodule_e2e/` 5 文件（`__init__.py` 0 行、`conftest.py` 74 行、`helpers.py` 277 行、`test_adapter.py` 280 行、`test_e2e_regression.py` 524 行），覆盖 ADAPT-01~07、NEG-4A、E2E-4A/4B/4C 共 11 条用例。
- 零迁移：`migrations/001`–`009` 与既有 195 项测试零改动。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok ST4-S2-08 R1 | 独立复跑 64/64 passed（53.23s）；指出宿主 `--git-common-dir` 隔离与 3 处断言缺口 |
| Grok ST4-S2-08 R2 | **通过**：`tests/stage4_multimodule_e2e` **11/11 passed（35.78s，EXIT=0）**，确认宿主隔离、`check-ref-format` 脱离宿主 cwd、`Plan/` 拒绝与全部断言落地 |
| 哈基米 R2 全量 | ST4-S2 **11/11 passed（42.09s）**；既有全回归 **195/195 passed**（53/53 30.63s + 61/61 23.15s + 81/81 23.02s），合计 **206/206 passed**；定向 `ruff`、`stage1_checks`、`verify_stage0`（132 份文本）、`unittest` 25/25（6.098s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白与 CRLF 检查；见 §7。
- 上述数字仅用于记录 ST4-S2 的工程复核范围；S1–S5、PR #10、阶段 3 S1–S3 与 ST4-S1 的既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **四个本地受控接口**：`inspect_delivery_diff`（真实 40 位 SHA、规范化正斜杠路径、确定性摘要）、`check_merge_clean`（只读冲突检测）、`execute_controlled_merge`（受控 `--no-ff`）、`run_local_module_check`（受控子进程与确定性证据）。
- **宿主隔离**：比对规范化后的 `git rev-parse --git-common-dir`，拒绝与宿主共用 `.git` 的主工作区及全部链接工作区；`git check-ref-format` 在隔离目标仓（或系统临时目录）执行，不再以宿主仓库为 cwd。
- **路径校验**：`inspect_delivery_diff` 统一拒绝绝对路径、`..` 段、空段与 `Plan/` 路径，不误伤 `docs/`、`services/api/`、`migrations/` 等合法多模块测试路径。
- **冲突检测**：首选 `git merge-tree --write-tree --name-only --no-messages`；退出码 0 仅接受单行 40 位树 OID，退出码 1 丢弃首行 OID 后收集冲突路径，空路径 fail-closed；保留 `git merge-tree --trivial-merge` 只读回退，且不复用 0/1 退出码规则。
- **受控合并**：要求当前已干净检出目标分支且 `HEAD == expected_base_sha`，合并一侧为 `head_ref`；仅当 `MERGE_HEAD` 存在时执行 `git merge --abort`，禁止 `reset --hard`/`clean`/`push` 与全局 git config。
- **CI 映射**：`run_local_module_check` 的 `exit_code` 仅 `0..255` 可上报（`0` → `passed`，`1..255` → `failed`）；超时 `-1` 映射 `124` 或拒绝直接上报，调用方补齐 `check_name`/`head_sha`/`run_ref`/新幂等键。
- **返工链**：`block → reopen → ready → 新 attempt → execution_succeeded → 新 delivery → start_test`；MVP-B 的“直接 `reopen`”仅适用于 `functional` 失败已进入 `test_failed` 的场景，不复用到本切片。
- **端到端覆盖**：E2E-4A（M1 文档快通道）、E2E-4B（M2 失败返工与换头证据失效）、E2E-4C（M3 防降级、快照免疫、真实冲突阻断与旧审批 `m3_approval_stale`）。

## 5. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：未复跑（Playwright 缺失），`[待验证]`。
- 真实 GitHub 远端 PR/Actions/分支保护：ST4-S2 只使用临时本地多模块 Git 仓/worktree 与自建门禁，原生分支保护未核实，`[需开发]` / `[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：ST4-S1 与 ST4-S2 均仅本地隔离分支提交，未合入 `main`；Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3 未关闭；阶段 4 未关闭。
- **下一可续接**：ST5-S1（CORE-009 Bug 自动闭环）保持 `[待准入]`。

## 6. 结论

- ST4-S1（`3ac7f17`）与 ST4-S2（`013dc60`）均已通过 Grok 独立工程复核并在隔离分支完成本地提交；`main` 尚未包含这两个工程提交。
- 覆盖矩阵中 CORE-007 / CORE-008 仍记 `开发中`，其余相关 CORE 状态不提前升级。
- 阶段 4 工程链已本地闭环，但产品刑部验收、阶段 4 产品级关闭与阶段 2/3 关闭均未完成；下一可续接步骤是 ST5-S1 的编码前契约评审 `[待准入]`。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白/CRLF 检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST4-S2 检查点与阶段 4 S1–S2 总览、分支/Commit/CORE/回执、口径备注、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |