# 阶段 4 S1 多模块门禁检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST4-S1 工程复核检查点；纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `51dab65a30b18fdf4a5e8b2e436061b7c432ca86`（PR #13，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3`）；远端未复核 |
| 范围 | 阶段 4 第一切片 ST4-S1（多模块 Git/PR/CI 门禁、刑部多层审查与 M1–M3 合并分级）的本地分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **ST4-S1 已通过 Grok 工程复核并在本地隔离分支提交；未合入 `main`、未开工程 PR、未产品验收；阶段 4 第二切片 ST4-S2 处于 `[待准入]`；阶段 2 未关闭、阶段 3 未关闭、阶段 4 未关闭** |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 3 S3 队列检查点台账](stage3-s3-worker-pool-queue-checkpoint.md)、[阶段 3 S1–S2 检查点台账](stage3-s1-s2-worker-checkpoint.md)、[S1–S4 检查点台账](stage2-s1-s4-control-plane-checkpoint.md)、[S5 全链整合报告](stage2-s5-mvp-integration-report.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程复核替代产品刑部验收，也不预填阶段 2/3/4 完成。ST4-S1 的两份已准入 v0.3 契约、`migrations/009_multimodule_ci_merge_tier.sql` 与 `tests/stage4_multimodule_ci/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. ST4-S1 隔离分支

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 |
|---|---|---|---|---|---|
| ST4-S1 | `feat/stage4-s1-multimodule-ci-merge-tier` | `1560f2aef88af019e2fd3a4a93565270d7561374`（ST3-S3） | `3ac7f178ea6747745a13d9332b27081cca722cae` | CORE-007 / CORE-008（主）；CORE-001 / CORE-003 / CORE-015（支撑） | Grok ST4-S1-08 首轮通过 |

该切片为本地隔离分支提交：未推送、未开工程 PR、未合入 `main`；工程复核不等于产品刑部验收。

## 2. ST4-S1 详情

- 范围：20 files changed，+3394/−21。
- 代码：6 个 `control_plane/` 模块（`service.py`、`models.py`、`schemas.py`、`api.py`、`xingbu.py`、`cabinet.py`）。
- 迁移：新增 `migrations/009_multimodule_ci_merge_tier.sql`（`project_module_rules`、`delivery_module_snapshots`、`ci_check_results`、`review_layer_results`、`merge_approvals` 五表，6 个 append-only 触发器）；`migrations/001`–`008` 零改动。
- 断言同步：6 个既有测试文件共 18 行迁移断言 8→9（`test_xingbu_acceptance.py`、`test_git_merge_cabinet.py`、`test_stage2_mvp_abc.py`、`test_daemon_fencing.py`、`test_fencing_concurrency.py`、`test_worker_pool_queue.py`）；动态计算文件未改。
- 测试：新增 `tests/stage4_multimodule_ci/` 5 文件 26 条用例（MIG-01~03、MM-01~04、CI-01~04、LAYER-01~05、TIER-01~04、MERGE-01、REG-01~02、NEG-01~02）。
- 契约：两份已准入 v0.3 冻结契约随分支提交（子 PRD `b92b7882f43e037a634f4218be289522aa367d992bfeae647ed077403226b68f`、任务计划 `15e97b63484676a9839a8441e90e531c4ba3ef295e7b5cbe178f257b2902d3b1`）；`main` 尚无该文件。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok（ST4-S1-08） | 8 个套件共 **114/114 passed**，52.05s，EXIT=0（含 ST4-S1 新套件 26 条） |
| 哈基米（全量） | **195/195 passed**：26 项 11.31s + 27 项 18.68s + 61 项 21.26s + 81 项 22.07s；定向 `ruff`、`stage1_checks`、`verify_stage0`（125 份文本）、`unittest` 25/25（6.376s）、`git diff --check` 均 EXIT=0 |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白检查；见 §7。
- 上述数字仅用于记录 ST4-S1 的工程复核范围；S1–S5 原始回执、PR #10 合后数字与阶段 3 S1–S3 既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **009 五表**：规则表可更新并用 `version` CAS；快照、层结果与 M3 审批为 append-only；`delivery_module_snapshots` 以 `UNIQUE(delivery_id)` 绑定交付。
- **快照冻结**：`create_delivery` 在同一事务内按路径段边界推导并冻结命中模块、必检 CI、必需层与最低合并级别；无命中时为空快照、`min_merge_tier = "M1"`；规则后续修改/删除不影响已冻结快照。
- **扩展隔离**：快照非空时，`create_acceptance_review` 的 `functional` 派生与层端点均把该 `head_sha` 对应 `git_deliveries.submitted_by` 并入原 6 身份集合；冲突 403 `self_acceptance_forbidden`，派生路径整笔不落库；无快照项目保持原 6 身份、不新增 403。
- **层聚合**：`review_layer_results` 唯一键 `UNIQUE(review_id, layer, reviewer_actor_id)`；门禁只认 `evaluate_merge_gate` 选定的当前 `review_id`，该层至少一条 `passed` 且零条 `failed` 才算通过；旧 review 不计，同 review 的 `failed` 不被他人 `passed` 抵消。
- **CI 台账**：绑定 `delivery_id + head_sha + check_name`；`pending → passed|failed` 必须使用新 `Idempotency-Key`，同键不同体 409 `idempotency_conflict`，已终态写不同值 409 `ci_check_final`。
- **合并门禁**：6 个原因码（`module_ci_missing`、`module_ci_failed`、`review_layer_missing`、`review_layer_failed`、`m3_approval_missing`、`m3_approval_stale`）登记 `xingbu.py::REASON_MESSAGES`，由 `merge-gate-check` 与 `create_merge` 共用；新增检查插在 `evaluate_merge_gate` 之后、`_idempotent` 之前。
- **合并分级**：`effective_merge_level = max(请求声明, 快照 min_merge_tier)`；effective=M3 强制 `supreme_governor`，并写入匹配审批的非空 `approval_ref` 以兼容 006 CHECK；审计同时记录 `requested_merge_level` 与 `effective_merge_level`；未注册规则（空快照）项目零新增拒绝。
- **端点**：新增 10 个（规则 4、CI 2、层 2、M3 审批 2）；写端顺序 404 → 403 → 幂等回放 → 缺键 422 → 业务 409，写锁在鉴权之后。

## 5. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，`[待验证]`；不得用服务层或阶段 1 W12 历史结果替代。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：未复跑（Playwright 缺失），`[待验证]`。
- 真实 GitHub 远端 PR/Actions/分支保护：ST4-S1 只使用临时本地多模块 Git 仓与自建门禁，原生分支保护未核实，`[需开发]` / `[待验证]`。
- 真实跨物理机断电、网络分区与多机并发：只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实模型/CLI/供应商额度探测与付费调用：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：ST4-S1 仅本地隔离分支提交，未合入 `main`；Grok 工程复核不等同产品刑部独立验收；阶段 2 真实端到端与刑部验收未完成、阶段 2 未关闭；阶段 3 未关闭；阶段 4 未关闭；下一可续接步骤 ST4-S2（本地多模块 Git 仓/Worktree 与返工回归端到端整合）保持 `[待准入]`。

## 6. 结论

- ST4-S1（`3ac7f17`）已通过 Grok 独立工程复核并在隔离分支完成本地提交；`main` 尚未包含该工程提交。
- 覆盖矩阵中 CORE-007 / CORE-008 仍记 `开发中`，其余相关 CORE 状态不提前升级。
- 下一可续接步骤是 ST4-S2 的编码前契约评审 `[待准入]`；阶段 2 产品刑部验收、阶段 3 与阶段 4 产品级关闭均未完成。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST4-S1 检查点、分支/Commit/CORE/回执、口径备注、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |