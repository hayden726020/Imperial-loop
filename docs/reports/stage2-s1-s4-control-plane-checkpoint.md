# 阶段 2 S1–S4 控制面检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（S1–S4 工程复核检查点；纯文档 M1 同步） |
| 日期 | 2026-11-23 |
| 基线 | 本地 `main` `d6a9187`（PR #5，叠加 PR #6 `7a089e1`）；远端未复核 |
| 范围 | 阶段 2 控制面 S1–S4 的本地分支、Commit、CORE、工程复核与验证边界 |
| 状态 | **S1/S2/S3/S4 工程复核通过并本地提交；均未合入 `main`；阶段 2 未完成** |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[首切片子 PRD](../plans/stage2-mvp-first-slice-sub-prd.md)、[首切片任务计划](../plans/stage2-mvp-first-slice-task-plan.md) |

本台账只记录当前事实与待裁决项；不把本地隔离分支表述为已合入 `main`，不把工程复核替代产品刑部验收，也不预填阶段 2 完成。

## 1. 四切片检查点

| 切片 | 分支 | 精确 Commit | 关联 CORE | 工程复核结论 | 当前状态 |
|---|---|---|---|---|---|
| S1 | `feat/stage2-s1-intent-ledger` | `b9246d0e7d21dd4868cb01b7ffa76f5257a9ae89` | CORE-002（主）；CORE-001/003/015（支撑） | Grok S1-07 通过 | 本地提交，未合入 `main` |
| S2 | `feat/stage2-s2-xingbu-acceptance` | `bcd803079920415148c43c4629689c1bcdcbc671` | CORE-008（主）；CORE-001/003/015（支撑） | Grok S2-07 第 2 轮通过 | 本地提交，未合入 `main`；冷启动合并特批 `[待裁决]` |
| S3 | `feat/stage2-s3-admission-dispatch` | `e2aaa07f4ea065c3a8641bfa086f78e8f3982971` | CORE-004/006/014（主）；CORE-001/003/005/015（支撑） | Grok S3-07 第 2 轮通过 | 本地提交，未合入 `main` |
| S4 | `feat/stage2-s4-git-merge-cabinet` | `1d63cdfcd6d4bdf5dc051b9c7d5d2f0eb8dc9940` | CORE-007/013（主）；CORE-001/003/008/015（支撑） | Grok S4-07 首轮通过 | 本地提交，未合入 `main` |

## 2. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本会话未重新执行这些 pytest 命令**，故统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 切片 | Grok 复跑回执 | 哈基米复跑回执 |
|---|---|---|
| S1 | `tests/stage2`：26/26 passed，5.19s，EXIT=0 | `tests/stage1`+`tests/stage2`：39/39 passed；全绿 |
| S2 | `tests/stage2_xingbu`：11/11 passed，4.45s，EXIT=0 | 含阶段 1 合计 56/56 passed；全绿 |
| S3 | `tests/stage2_admission`：10/10 passed，5.67s，EXIT=0 | 含阶段 1 合计 55/55 passed；全绿 |
| S4 | `tests/stage2_cabinet`：5/5 passed，2.63s，EXIT=0 | 含阶段 1 合计 50/50 passed；全绿 |

哈基米复跑命令与计数（回执转写；本台账会话未重跑）：

- S1：`python -B -m pytest tests/stage1 tests/stage2 -v` → `13 + 26 = 39/39` passed；
- S2：`python -B -m pytest tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2_xingbu -v` → `13 + 32 + 11 = 56/56` passed；
- S3：`python -B -m pytest tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2_admission -v` → `13 + 32 + 10 = 55/55` passed；
- S4：`python -B -m pytest tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2_cabinet -v` → `13 + 32 + 5 = 50/50` passed。

Grok 回执明确给出 EXIT=0；哈基米回执为全绿但未单列退出码，本台账不代填。

- 各切片的阶段性基础检查（`stage1_checks`、`verify_stage0`、`unittest` 25、`git diff --check`）已在各自开发/复核回执中执行；具体命令与退出码见各切片本地证据，不在本台账重复伪造。
- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git diff --check`、行尾空白检查；见 §6。

## 3. 未验证项（诚实边界）

- `tests/stage1_worker` 的 **27 项本地 TCP HTTP 用例**：本轮未在统一检查点复跑，标 `[待验证]`；不得用服务层或阶段 1 W12 历史结果替代。
- `tests/stage1_gui_v02` 的浏览器/双视口用例：本轮未在统一检查点复跑，标 `[待验证]`。
- 真实 Git/GitHub 远端交付、受控合并、PR 保护与 `main` 写入：S4 只实现账本控制面，真实执行器尚未接线，标 `[需开发]`。
- 真实外部群聊/用户消息发送：S4 只登记内阁回奏与幂等键，真实通知执行器尚未接线，标 `[需开发]`。
- 阶段 2 MVP-A/B/C 真实端到端：真实 Git/Worker/模型/额度/通知全链未执行，标 `[待验证]`。

## 4. 待裁决门禁

1. **S2 产品刑部一次性冷启动合并特批** `[待裁决]`：S2 是“产品刑部能力本身”，其代码 PR 在刑部能力合入前无法按常规刑部门禁自验收；已上报所有者，等待一次性 bootstrap 特批。未获特批前，S2 不合并。
2. **S1/S2/S3/S4 与 `004/005/006` 合并顺延顺序** `[待裁决]`：S1 无迁移；`004_xingbu_acceptance.sql` 已在 S2 `bcd8030` 本地提交，`005_admission_dispatch.sql` 已在 S3 `e2aaa07` 本地提交，`006_git_merge_cabinet.sql` 已在 S4 `1d63cdf` 本地提交；三者均尚未合入 `main`。合并顺延顺序需统一排序后由千巡串行合并。
3. **阶段 2 全链整合联调（S5）未执行** `[待验证]`：S1–S4 只是控制面切片，MVP-A/B/C 的端到端链路（真实 Git/Worker/模型/额度/通知/产品刑部）尚未联调；不得表述为阶段 2 已完成、已合入 `main` 或产品验收通过。

## 5. 结论

- S1–S4 四个控制面切片均已通过 Grok 独立工程复核，并在各自隔离分支完成本地提交。
- 当前 `main` 尚未包含这四个工程提交；覆盖矩阵按 `开发中` 记录，而不是“已验证/已完成”。
- 下一可续接步骤是所有者裁决 S2 冷启动与合并顺序，然后执行 S5 端到端整合联调、产品刑部验收与受控合并。

## 6. 本台账验证

```text
python -B scripts/verify_stage0.py
git diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白检查。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 7. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 新增 S1–S4 检查点、回执、未验证项与三项待裁决门禁 | 纯文档 M1 同步；不改变工程状态 |