# Imperial-loop · 历史缺陷修复合并最终收口报告

## 0. 文档控制

| 项目 | 内容 |
|---|---|
| 日期 | 2026-11-26 |
| 授权 | 所有者《Imperial-loop · 三项历史缺陷修复正式合并指令》 |
| 范围 | PR #27、#28、#29 的标准合并、联合兼容性、最终主线回归与工程台账收口 |
| 三修复最终代码主线 | `d9841055be58eae20e437e18b5bdec1fb674836e` |
| 证据规则 | 本机实际执行标 `[实测]`；所有者授权结论标 `[文档依据·未实测]`；未执行或受阻标 `[待验证]` |

本报告不证明 Master PRD 全阶段验收、产品刑部验收、正式发布或跨物理机恢复能力。

## 1. 合并结果

| PR | 缺陷 | 已审核 Head | 合并前主线 | Merge Commit | 合并时间（UTC） |
|---|---|---|---|---|---|
| [#27](https://github.com/hayden726020/Imperial-loop/pull/27) | RW-01 旧合并转换门禁绕过 | `617f2caab384aa7413cfbf7055483e86700fd509` | `c65f9036da424c8d8222a0e0bbea267f503a6775` | `b5e7bbf9d5f68713c6d0d6d631caacbadc4a6bf1` | 2026-11-26T05:11:03Z |
| [#28](https://github.com/hayden726020/Imperial-loop/pull/28) | RW-03 Worker 释放后恢复与队列漏单 | `861f8727f8b80bbb565be3a8c1c0b4a6ac02dbb6` | `b5e7bbf9d5f68713c6d0d6d631caacbadc4a6bf1` | `550d27a5871d1b00a6eec5700e34367d7e49dce3` | 2026-11-26T05:18:10Z |
| [#29](https://github.com/hayden726020/Imperial-loop/pull/29) | 未注册动作键权限默认拒绝 | `abd79538f573dfce8b0e0465540d463973eb93f1` | `550d27a5871d1b00a6eec5700e34367d7e49dce3` | `d9841055be58eae20e437e18b5bdec1fb674836e` | 2026-11-26T05:22:51Z |

`[实测]` 三个 PR 均通过 GitHub 标准 Merge 合入，Merge Commit 均为双亲提交；实际 Head 与授权 SHA 完全一致。未 rebase、未强推、未使用管理员绕过、未修改保护规则。

## 2. 独立审核与代码版本对应

`[文档依据·未实测]` 所有者正式指令明确：三个 PR 均已通过原独立审核 Agent 的工程复审，联合兼容性在独立临时环境按 #27 → #28 → #29 合并成功，97 项相关测试通过，无文本冲突。

`[实测]` 本轮核对到三个 PR 的精确 Head 分别为 `617f2ca`、`861f872`、`abd7953`，与上述授权版本一一对应，未发生实质性代码变化。GitHub PR 的 `reviews` 为空，评论为开发侧证据回执，不是独立 Review 对象；因此本报告的独立 PASS 依据所有者授权回执，而非开发自测或 GitHub Review 字段。

## 3. 合并预检与联合兼容性

| PR | 预检合并树 | 实际 Merge Tree | 结果 |
|---|---|---|---|
| #27 | `466e4f58dd005138920cc985a8f6c0018427c616` | 一致 | 无冲突；RW-01 9 项通过 |
| #28 | `9c80cc3e18cf2dc80b583c7e4298f954705b549f` | 一致 | 无冲突；RW-01 + RW-03 15 项通过 |
| #29 | `7f046b8b5bf2f06d066d6f5e0f2e0889650661e4` | 一致 | 无冲突；RW-01 + RW-03 + 默认拒绝 18 项通过 |

`[实测]` 预检使用临时双亲提交与隔离工作树，直接测试实际合并树；未修改已审核分支。权限动作键覆盖保持已注册动作可用，未注册动作对 developer/governor 均返回 403，并写入 `auth.forbidden` 审计。

## 4. CI Run 与结果

| 范围 | Run | Head | 结果 |
|---|---|---|---|
| PR #27 | [`45749197665`](https://github.com/hayden726020/Imperial-loop/actions/runs/45749197665) | `617f2ca` | 三 Job success |
| #27 合并后主线 | [`45759905063`](https://github.com/hayden726020/Imperial-loop/actions/runs/45759905063) | `b5e7bbf` | 三 Job success |
| PR #28 | [`45749207265`](https://github.com/hayden726020/Imperial-loop/actions/runs/45749207265) | `861f872` | 三 Job success |
| #28 合并后主线 | [`45760699739`](https://github.com/hayden726020/Imperial-loop/actions/runs/45760699739) | `550d27a` | 三 Job success |
| PR #29 | [`45748898828`](https://github.com/hayden726020/Imperial-loop/actions/runs/45748898828) | `abd7953` | 三 Job success |
| 三修复代码主线 | [`45761212713`](https://github.com/hayden726020/Imperial-loop/actions/runs/45761212713) | `d9841055` | 三 Job success；JUnit 365 + 3，0 failure/error/skip |
| 并发 PR #30 后手动 CI | [`45764407972`](https://github.com/hayden726020/Imperial-loop/actions/runs/45764407972) | `c3c6c92` | **failure**；Stage 0 README 链接回归，static-gate 阻断，其余 Job skipped |

`[实测]` 最终代码主线的三个 Job 为 `static-gate`、`control-plane-tests`、`gui-regression`，全部 success。分支保护与 ruleset API 因仓库计划限制返回 403，无法读取规则详情；本轮未尝试绕过，标准 Merge 由平台自行执行规则。

## 5. 最终主线回归

### 5.1 本机必检与静态检查 `[实测]`

| 命令 | 退出码 | 关键输出 |
|---|---:|---|
| `python -B scripts/stage1_checks.py` | 0 | TEST-01～09 全部 PASS |
| `python -B scripts/verify_stage0.py` | 0 | 10 项 PASS；177 份文本；批准 DOCX 哈希未变 |
| `python -B -m unittest discover -s tests -v` | 0 | 25 tests OK |
| `python -B -m ruff check --no-cache control_plane/ tests/ scripts/ --per-file-ignores "tests/stage1/run_checks.py:E402" --per-file-ignores "tests/test_stage0_artifacts.py:E402" --per-file-ignores "scripts/stage1_api_checks.py:E402" --per-file-ignores "scripts/stage1_api_direct_checks.py:E402"` | 0 | All checks passed |
| `git diff --check` | 0 | 无输出 |

### 5.2 缺陷与迁移回归 `[实测]`

| 命令 | 退出码 | 关键输出 |
|---|---:|---|
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1/test_authz_default_deny.py tests/stage2_cabinet/test_merge_transition_gate.py tests/stage3_worker_pool_queue/test_release_recovery.py -v --tb=short` | 0 | 18 passed |
| `NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1/test_migrations.py tests/stage7_knowledge_skill/test_migrations.py -v --tb=short` | 0 | 4 passed |
| 临时 SQLite 全新迁移、`001→013`、`012→013`、重复迁移脚本 | 0 | 13 份迁移连续、校验和精确、`013_knowledge_skill_ledger`、integrity ok、幂等 |

### 5.3 Stage 1–7 全量回归 `[实测]`

| 范围 | 退出码 | 关键输出 |
|---|---:|---|
| Stage 1–7 非 GUI 全量回归 | 0 | **365 passed in 439.72s** |
| 远端 `control-plane-tests` JUnit | 0 | 365 tests，0 failure/error/skip |
| 远端 `gui-regression` JUnit | 0 | 3 tests，0 failure/error/skip |

本机非 GUI 全量命令：

```bash
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage2 tests/stage2_admission tests/stage2_cabinet tests/stage2_mvp_e2e tests/stage2_xingbu tests/stage3_worker_fencing tests/stage3_worker_daemon tests/stage3_worker_pool_queue tests/stage4_multimodule_ci tests/stage4_multimodule_e2e tests/stage5_bug_lifecycle tests/stage5_release_rollback tests/stage6_org_governance tests/stage7_knowledge_skill -q --tb=short
```

### 5.4 本机 GUI 环境限制 `[待验证]`

本机在临时虚拟环境安装 Playwright 1.65.2 并使用 Microsoft Edge 后，静态契约与两个真实 DOM 测试体均 PASS；pytest 退出码仍为 1，因为两次 teardown 删除 `central.log` 时出现 Windows `WinError 32` 句柄锁。该错误在仓库工作树和 `/tmp` 隔离工作树均复现，因此不记作本机 GUI 全绿。远端 Windows `gui-regression` 在最终代码主线上 success，作为 GUI 的远端实测证据。

## 6. 三项缺陷验证结论

| 缺陷 | 实际修复与验证 | 状态 |
|---|---|---|
| RW-01 | `begin_merge` / `merge` 必须存在当前 Revision 的正式合并记录；缺记录、无效证据、篡改、旧 Revision、越权均拒绝；合法流程回归通过 | `review_passed / merged / verified` |
| RW-03 | `abandon` / `release_lease` 走统一回收通道；running→ready、attempt 失败并留中断证据、队列只重入一次、fencing 递增、幂等重放与 stale 拒绝均通过 | `review_passed / merged / verified` |
| 未注册动作键 | 未注册动作默认 403 并写 `auth.forbidden`；已注册 `task.read` 等合法动作仍可用 | `review_passed / merged / verified` |

## 7. 并发文档回归与收口处理

`[实测]` 三修复合并完成后，并发 PR [#30](https://github.com/hayden726020/Imperial-loop/pull/30) 将 `main` 推进到 `c3c6c92e7bf30a95264b032033810574eae6a82c`，只修改 `README.md`，未运行 CI。该提交删除六份 Stage 0 基线文档链接，导致 Stage 0 `document_content` 失败，手动 CI Run `45764407972` 的 static-gate failure。

本收口 docs-only PR 保留 PR #30 的全部新内容，只补回以下六个链接，并更新工程台账与本报告：

- `docs/reports/stage0-repository-baseline.md`
- `docs/reports/stage0-dsbot-dsh-feasibility.md`
- `docs/reports/stage0-local-environment.md`
- `docs/reports/stage0-open-issues-risks.md`
- `docs/reports/stage0-review-followup.md`
- `docs/reports/stage0-remote-integration.md`

`[实测]` 不改代码、迁移、Master PRD、AGENTS.md、Stage 8 或其他 Agent 的未跟踪文件。

## 8. 未处理事项与验收边界

- `[待验证]` D-01～D-04 仍待所有者裁决；本轮未定位到其独立报告正文，因此不臆述内容，也不视为已解决。
- `[待验证]` O-01（`_deny` 显式短路）为非阻断改进，本轮不修改已审核 PR，可另立后续任务。
- `[待验证]` 阶段 2 真实端到端与产品刑部独立验收尚未完成。
- `[待验证]` 阶段 3–9 的正式阶段验收、跨物理机并发/恢复、真实外部模型与 CLI 全链调用、生产级 GitHub/CI 信任、真实构建签名与部署均未由本轮证明。
- `[待验证]` Stage 8 仍未准入，本轮未开发 Stage 8。

## 9. 收口声明

`[实测]` 三个代码修复已完成标准合并、精确版本对应、联合兼容性验证、最终代码主线三 Job CI 与 Stage 1–7 回归。工程修复台账状态为：

- RW-01：`review_passed / merged / verified`
- RW-03：`review_passed / merged / verified`
- 未注册动作键权限加固：`review_passed / merged / verified`

本轮可宣布：**集中独立复审发现的三个代码修复事项已完成工程收口。** 不得据此宣布全部 Master PRD 阶段验收完成，或所有历史设计风险已经清零。
