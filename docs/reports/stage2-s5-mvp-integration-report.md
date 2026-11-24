# 阶段 2 S5 全链整合联调报告

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.2（PR #10 方案 A 合入 `main` 同步；纯文档 M1） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `ebbdb8cb38125013888507f6ad04bb424614d2b3`（PR #10，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053`）；远端未复核 |
| 范围 | 阶段 2 控制面 S1–S4 顺序整合、S5-02~S5-07 实现与终审回执、S4×S2 真实绑定、本地 MVP-A/B/C 端到端测试、PR #10 合入 `main` |
| 状态 | **S5 已完成 S1–S4 整合与本地端到端测试，Grok 工程复核首轮通过（`e156917`）；S1–S5 已按所有者 2026-11-24 方案 A 冷启动特批经 PR #10 `ebbdb8c` 合入 `main`（合后主线 108/108 回执）；真实端到端与产品刑部验收未完成，阶段 2 未关闭** |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[S1–S4 检查点台账](stage2-s1-s4-control-plane-checkpoint.md)、[S5 子 PRD](../plans/stage2-s5-mvp-integration-sub-prd.md)、[S5 任务计划](../plans/stage2-s5-mvp-integration-task-plan.md) |

本报告只记录当前事实：不把 Grok 工程复核替代产品刑部独立验收，也不预填阶段 2 完成；S1–S5 已合入 `main` 不等于阶段 2 产品级关闭。

## 1. 合并提交链

阶段 2 全链整合在隔离工作树 `feat/stage2-s5-mvp-integration` 内完成，从本地基线 `44e7475` 起顺序整合四个控制面切片，再叠加 S5 整合提交：

| 顺序 | 内容 | 精确 Commit | 被整合切片原 Commit | 说明 |
|---|---|---|---|---|
| 0 | 基线 | `44e7475297db10694d630108d6403d45f2573b71` | PR #7 | 叠加 PR #5 `d6a9187` / PR #6 `7a089e1` |
| 1 | S5-01 契约冻结 | `e396474baeeab93bd7d5c224549e8e362f1ffeb4` | — | S5 子 PRD 与任务计划 v0.3 冻结 |
| 2 | S1 整合 | `eb5563e0a5a2933249d59bd760eb2c08289734b3` | `b9246d0` | `--no-ff`；意图账本切片 |
| 3 | S2 整合 | `50061ab181406d1bfc9ae1e08346fb6278299373` | `bcd8030` | `--no-ff`；刑部验收切片 |
| 4 | S3 整合 | `a1d45dd18f113fb83c9ca89238dc52b20e9b5434` | `e2aaa07` | `--no-ff`；准入调度切片 |
| 5 | S4 整合 | `643afd3be4101d123881c02aa0be51408c3636ed` | `1d63cdf` | `--no-ff`；Git 合并与内阁切片 |
| 6 | S5-03~S5-07 | `e1569177472091dee91caa959ac142f1f39ce5e5` | — | 终审提交：9 files，+1436/−72 |
| 7 | PR #10 合入 `main` | `ebbdb8cb38125013888507f6ad04bb424614d2b3` | 顺序 2–6 | 所有者 2026-11-24 方案 A（一次性冷启动合并特批）授权千巡标准 Merge；`--no-ff` 保留完整 S1–S5 历史与 `001`–`006` 六份迁移 |

- 整合顺序 S1→S2→S3→S4 与 S5-01 v0.3 契约一致，共享文件按并集保留（`models.py`、`service.py`、`schemas.py`、`api.py` 及各内聚模块）。
- 顺序 1–6 为隔离分支本地提交；顺序 7 为所有者方案 A 冷启动特批后经 PR #10 的标准 Merge 结果。`main` `ebbdb8c` 现已包含完整 S1–S5 历史与 `001`–`006` 六份迁移。

## 2. 测试与检查回执

以下为哈基米与 Grok 回报的复跑回执，由本报告转写；**本纯文档会话未重跑 pytest 或 ASGI**，故统一标 `[文档依据·未实测]`，不作为本机当前实测。

### 2.1 哈基米侧复跑

| 命令 | 结果 |
|---|---|
| `python -B -m pytest -p no:cacheprovider tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v` | 27/27 passed，32.76s，EXIT=0 |
| `python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission -q` | 81/81 passed，20.06s，EXIT=0 |
| 合计 | **108/108 passed** |
| `ruff`、`python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`（97 份文本）、`python -B -m unittest discover -s tests`（25/25，8.037s）、`git diff --check` | 均 EXIT=0 |

### 2.2 Grok 独立复跑

| 命令 | 结果 |
|---|---|
| 前述第一组（xingbu + cabinet + mvp_e2e） | 27/27 passed，30.62s |
| 前述第二组（stage1 + worker + stage2 + admission） | 81/81 passed，38.12s |
| 合计 | **108/108 passed**；S5-08 工程复核首轮给出**通过** |

### 2.3 合入后主线回执（2026-11-24）

| 复跑方 | 结果 |
|---|---|
| 千巡（合后 `main` `ebbdb8c`） | 108/108 passed，全量自检通过 |
| 哈基米（合后 `main` `ebbdb8c`） | 108/108 passed（27/27 16.27s + 81/81 18.30s）；`stage1_checks`、`verify_stage0`（98 份文本）、`unittest` 25/25（5.656s）均 EXIT=0 |

以上均为回执转写，标 `[文档依据·未实测]`；本纯文档会话未重跑 pytest。

### 2.4 既有 97 项与新增用例

- 既有 97 项：`stage1` 13 + `stage1_worker` 32 + `stage2` 26 + `stage2_xingbu` 11 + `stage2_admission` 10 + `stage2_cabinet` 5，整合后全部保留且通过。
- 新增：`S4×S2` 强绑定 5 项（S2B-01~S2B-05b）与 `tests/stage2_mvp_e2e` 6 项（MIG-01、MVP-A、MVP-B、MVP-C、NEG-01/02、NEG-07/08）。
- 计数口径：97 + 5 + 6 = 108，与两组回执合计一致。

## 3. S5 覆盖项

| 覆盖项 | 事实 | 证据 |
|---|---|---|
| 六迁移 | `migrations/001`~`006` 按序全量应用；`001`~`003` 原文与校验和未改；动态目录断言 + 显式名称/顺序断言；`schema_version = 006_git_merge_cabinet` | MIG-01 用例；`/health` 回执 |
| S4×S2 真实绑定 | `create_merge` 查询真实 `acceptance_reviews`，错误序为 422 → 404 → 409 `stale_acceptance_revision` → 409 DB verdict → 409 请求 verdict → 409 `acceptance_sha_mismatch` → 409 `merge_gate_denied` | S2B-01~S2B-05b |
| S2 内部纯门禁 helper | `evaluate_merge_gate` 复用调用方 session，不做鉴权、不开新 session、不写 `merge_gate.checked` 审计；S2 外部 `/merge-gate-check` 仍保持 HTTP 200 | 服务层冒烟与 S2 既有 11 项回归 |
| 拒绝语义 | `merge_gate_denied` 仅在 `details.reasons` 携带原因码；其余错误响应体保持 `code`/`message`；审计 `merge.gate_rejected` 记录 `task_id`/`delivery_id`/`xingbu_review_ref`/`reason_codes`，零 `merge_records` | S2B-05b 与增量响应测试 |
| 临时本地 Git | `tempfile` 隔离仓库 + `git worktree add`；仅 `git config --local`（user.name/user.email/commit.gpgsign）；base/head/merge SHA 取真实 `git rev-parse` | MVP-A/MVP-B |
| MVP-A | S1 下旨 → S3 渠道/准入/子 PRD/调度门禁 → 阶段 1 租约/执行 → S4 delivery → S2 验收与门禁 → 本地 merge → S4 M2 merge record（真实 ACR）→ 既有合并/构建/发布/验收转换 → 内阁 `merged`/`delivered` 回奏，越权 403 | `test_mvp_a_full_chain` |
| MVP-B | 失败复现与不可变失败证据 → 返工新 Commit/新 Attempt/新 Delivery → 复验通过 → 受控合并 → 3 次失败封口 `blocked` → 第 4 次 409 `rework_budget_exhausted` → 独立 passed 后 `block` 的合并请求 409 `merge_gate_denied` | `test_mvp_b_failure_rework_and_budget` |
| MVP-C | 无 Worker 仅 `worker_unavailable` 且零租约；超限心跳仅 `worker_resource_limit_exceeded`；实例暂停 `worker_paused`；额度 `unknown`/`exhausted`/`None` 三句；恢复后准入与门禁通过 | `test_mvp_c_blocked_paths_and_recovery` |
| NEG-01/02/07/08/12 | 越权 403；跨项目 403/404；自批仅在 S2 创建时 403 且不落库；未验收不得写 `merge_records`，旧 `task.merge_status=merged` 不使内阁 `merged` 回奏成立；资源超限不超售 | 对应用例 |

## 4. 未验证项与治理边界

- `tests/stage1_worker` 的 27 项本地 TCP HTTP 用例：本轮未在纯文档会话复跑，标 `[待验证]`；不得用服务层或阶段 1 W12 历史结果替代。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：本轮未复跑，标 `[待验证]`。
- 真实远端 Git/GitHub 交付、受控合并与 PR 保护写入：S5 只在临时本地仓库验证，远端执行标 `[需开发]`。
- 真实外部群聊/用户消息发送、真实模型/CLI/付费调用、真实供应商额度探测：标 `[需开发]` / 受所有者授权约束。
- 跨物理机、断电接力与多机并发：标 `[待验证]`，同机 SQLite 隔离不等于跨机证据。
- **治理边界**：S1–S5 已按所有者 2026-11-24 **方案 A（一次性冷启动合并特批）**经 PR #10 `ebbdb8c` 合入 `main`（合后主线 108/108 回执）；S2 冷启动与 `004/005/006` 合流顺序已落地，不再列为 `[待裁决]`。但**真实端到端与产品刑部独立验收尚未完成，阶段 2 尚未宣布产品级关闭**；Grok 工程复核不替代刑部；阶段 3 第一切片仅处于 ST3-S1-01 编码前契约 `[待准入]`；阶段 4–9 未完成。

## 5. 结论

- S5 已在隔离分支完成 S1–S4 顺序整合、S4×S2 真实强绑定与本地 MVP-A/B/C 端到端测试，终审提交 `e156917`；该提交已随 PR #10 `ebbdb8c` 合入 `main`。
- 108/108 回执来自哈基米与 Grok 两侧复跑（`[文档依据·未实测]`）；S5-08 工程复核首轮通过；合入后千巡与哈基米在 `main` `ebbdb8c` 上再次得到 108/108。
- 下一步为真实端到端与产品刑部独立验收；验收完成前阶段 2 不关闭。阶段 3 第一切片待 ST3-S1-01 契约准入。

## 6. 本报告验证

```text
python -B scripts/verify_stage0.py
git diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白检查。
- 未执行 pytest/ASGI；本报告不把回执转写为本会话实测。

## 7. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 S5 合并链、108/108 回执、覆盖项与治理边界 | 纯文档 M1 同步；不改变工程状态 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 增补 PR #10 `ebbdb8c` 方案 A 合入 `main`、合后主线 108/108 回执；S5 子 PRD/任务计划改为真实相对链接 | 纯文档 M1 同步；阶段 2 仍待真实端到端与产品刑部验收 |