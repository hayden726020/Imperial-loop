# 阶段 2 S5 任务计划：S1–S4 控制面整合、S4×S2 强绑定与 MVP-A/B/C 本地端到端

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（S5-01 第 2 轮复审 3 处残留修复；待第 3 轮复审） |
| 日期 | 2026-11-23 |
| 关联子 PRD | [S5 子 PRD](stage2-s5-mvp-integration-sub-prd.md) |
| 关联方案 | [阶段 2 MVP 测试与验收方案](stage2-mvp-test-acceptance-plan.md)、[总路线图](stage2-9-roadmap.md)、[S1–S4 检查点](../reports/stage2-s1-s4-control-plane-checkpoint.md) |
| 基线 | 本地 `main` `44e7475`（PR #7）；远端未复核 |
| 整合分支 | `feat/stage2-s5-mvp-integration` |
| 迁移 | 六份：`001_initial` → `002_ledger_v01` → `003_worker_leases_v02` → `004_xingbu_acceptance` → `005_admission_dispatch` → `006_git_merge_cabinet` |
| 风险级 | 暂定 M2；新增角色/改 RBAC/改 001–003/改 content_hash/远端 Git/真实付费调用/产品交付宣告时升 M3 |
| 当前状态 | S5-01 契约已起草；S5-02~S5-08 未开工；无代码、无合并、无提交 |

## 1. 目标与完成定义

将四个已通过 Grok 工程复核的切片按固定顺序整合为同一可运行树，补齐 S4×S2 真实刑部绑定，并用本地真实 Git Worktree/SQLite WAL/ASGI 跑通 MVP-A/B/C。

完成定义：

- S5-01：两份契约完成并经规划师/Grok 评审准入；本批不合并、不编码。
- S5-02~S5-08：整合树 97 项既有测试全绿；S4×S2 真实绑定完成；MVP-A/B/C 本地 E2E 全绿（环境允许时）；独立复核通过。
- 六份迁移按序成功；001–003 原文件/校验和不变。
- 不新增角色、不改阶段 1 契约；不推远端、不合并 `main`。
- 未验证/阻塞/风险如实记录；不以 S5 本地通过宣布阶段 2 完成。

### 1.1 当前项状态

| 项 | 状态 | 证据/限制 |
|---|---|---|
| S5-01 整合契约 | `[待准入]` | 本文件+子 PRD；Grok 复核待执行 |
| S5-02 分支整合/迁移/共享文件/97 测试 | `[待准入]` | 未开始；按 S1→S2→S3→S4 `--no-ff` |
| S5-03 S4×S2 真实绑定 | `[待准入]` | 未开始；S4 合成 ACR 待替换 |
| S5-04 E2E 测试架构 | `[待准入]` | 未开始；`tests/stage2_mvp_e2e/` 未创建 |
| S5-05 MVP-A 闭环 | `[待准入]` | 未开始 |
| S5-06 MVP-B/C | `[待准入]` | 未开始 |
| S5-07 97 回归+E2E | `[待准入]` | 未开始 |
| S5-08 独立复核/证据 | `[待准入]` | 未开始 |

## 2. 任务分解

| ID | 任务 | 依赖 | 产出 | 验证/证据 | 责任 |
|---|---|---|---|---|---|
| S5-01 | 整合契约：顺序、迁移、共享文件、S4×S2、E2E、边界 | 子 PRD 准入 | 本文件+子 PRD | Grok 评审；无代码/合并 | 哦鲸鲸+规划师 |
| S5-02 | 按 S1→S2→S3→S4 `git merge --no-ff`；解决共享文件冲突；六迁移；统一动态断言；97 项测试 | S5-01 | 集成分支、共享四文件、六迁移 | 每步合并 SHA；`pytest` 97 项；排序后正好 001–006、`schema_version=006`；禁止旧 4/5 |
| S5-03 | S4×S2 真实绑定：查询 `acceptance_reviews`、错误序、`create_merge` 在 `begin_merge` 前、S2 纯门禁 helper、S4 tests 真实 ACR 改写 | S5-02 | `xingbu.py`/`cabinet.py`/S4 tests | 404/409/422/`merge_gate_denied`；helper 同 session 无鉴权/无审计；S2 11 项不退化 | 哦鲸鲸 |
| S5-04 | E2E harness：temp Git repo/worktree、WAL、ASGI、确定性命令、清理 | S5-02/S5-03 | `tests/stage2_mvp_e2e/` | 真实 base/head/merge SHA；无写入仓库 | 哦鲸鲸 |
| S5-05 | MVP-A A-01~A-08 正常闭环 | S5-04 | E2E A 用例 | delivery→S2 review→gate→merge→cabinet | 哦鲸鲸 |
| S5-06 | MVP-B B-01~B-06 返工/预算；MVP-C C-01~C-04 受阻恢复 | S5-04 | E2E B/C 用例 | 失败返工、blocked、门禁拒绝、恢复 | 哦鲸鲸 |
| S5-07 | 全量回归：97 既有 + E2E + 负向 | S5-05/S5-06 | 回归证据 | pytest/stage1_checks/verify/unittest/ruff | 哦鲸鲸 |
| S5-08 | 独立工程复核、覆盖/证据回填 | S5-07 | 复核记录/报告 | Grok 只读；命令/退出码/哈希 | Grok+哦鲸鲸 |

## 3. 计划命令

```text
python -B -m pytest tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_xingbu tests/stage2_admission tests/stage2_cabinet -q
python -B -m pytest tests/stage2_mvp_e2e -q
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
python -m py_compile <新增/修改 Python 文件>
ruff check --no-cache <新增/修改 Python 文件>
git diff --check
```

- 97 = stage1 13 + worker 32 + stage2 26 + xingbu 11 + admission 10 + cabinet 5。
- 本批均未执行；不得以计划命令冒充证据。

## 4. 关键验收用例

| 编号 | 场景 | 期望 |
|---|---|---|
| INT-01 | 顺序整合 | S1→S2→S3→S4 四 Commit 均在 S5 历史；每步 `--no-ff` 提交 SHA 记录；无丢失 |
| MIG-01 | 六迁移 | 排序后正好 001–006 六份；001–003 哈希不变；动态目录断言 + 显式名称/顺序；`schema_version=006_git_merge_cabinet`；禁止旧 4/5 |
| SHARED-01 | 共享文件并集 | models/actions/schemas/routes 四切片全部保留；97 测试无冲突 |
| S2B-01 | ACR 不存在/跨任务 | 404 `not_found`（同形正文）；零 merge |
| S2B-02 | 旧 ACR Revision | 409 `stale_acceptance_revision`；零 merge |
| S2B-03 | verdict 顺序 | 请求 verdict 检查在 404/旧 Revision 后；DB/请求非 passed → 409 `xingbu_not_passed`；零 merge |
| S2B-04 | review SHA 不一致 | 409 `acceptance_sha_mismatch`；零 merge |
| S2B-05a | failed review 合并 | 真实 `failed` review 后 create_merge → 409 `xingbu_not_passed`；零 merge |
| S2B-05b | passed 后 block | 真实 passed review 后既有 `block`（test_passed→blocked）→ create_merge → 409 `merge_gate_denied`，reasons 含 `task_blocked`；零 merge；审计 |
| CAB-ADAPT | S4 原合成 ACR 用例 | 改为真实 S2 review；原断言保留；新增 404/旧 Rev/SHA/failed review/block 负向 |
| A-01 | S1 下旨创建 | Task+Revision 1；意图分类/命令写入 |
| A-02 | 户部渠道/难度 | D1 渠道可用；admission admitted；waiting 不偷跑 |
| A-03 | 兵部调度 | Worker 在线/资源/租约；gate allowed；无 Worker 拒绝 |
| A-04 | 工部子 PRD | 结构化准入记录；门禁读取 |
| A-05 | Git delivery | 真实 base/head/Worktree/commit；S4 不可变记录 |
| A-06 | 刑部验收 | S2 真实仓库命令 passed；不可变 review |
| A-07 | 受控合并 | `create_merge` 在 `begin_merge` 前（task 仍 test_passed）；S2 gate allowed；S4 M2 merge 真实 ACR；真实本地 merge SHA |
| A-08 | 内阁回奏 | merged 只认 merge_records、delivered 需 acceptance accepted；旧 task.merge_status=merged 不成立（status_mismatch）；越权 403 |
| B-01 | 失败复现 | S2 failed review；task test_failed |
| B-02 | 失败反馈 | 不可变失败证据可读 |
| B-03 | 返工 | 新 Commit/Attempt/Delivery；rework_round 递增 |
| B-04 | 复验 | 新 head/attempt passed；不覆盖旧失败 |
| B-05 | 合并 | S2 gate/S4 merge allowed |
| B-06 | 预算封口 | 3 次失败 blocked；第 4 次 409；独立 passed 后 blocked 样本 S4 409 `merge_gate_denied` |
| C-01 | Worker 离线 | gate 200 denied，仅 `worker_unavailable`；不创建租约/不中央偷跑 |
| C-01b | Worker 超限心跳 | instance=`resource_exceeded`，仅 `worker_resource_limit_exceeded`，不得标 `worker_paused`；不超售 |
| C-01c | Worker 实例暂停 | 仅实例 `paused` 且池内无合格实例 → `worker_paused`；不得用 `workers.status` 代替 |
| C-02 | 额度 unknown/exhausted | `unknown` → waiting_quota（`quota_unknown`）；`exhausted` + `remaining_units=0` → waiting_quota（`quota_exhausted`）；`exhausted` + `None` → 422 `validation_error`；恢复后 admitted |
| C-03 | 权限/自批/自合/发言 | 403 留痕；无越权记录 |
| C-04 | 恢复 | Worker/额度恢复后 gate/admission 通过，闭环继续 |
| NEG-01 | 越权 | 403，审计 |
| NEG-02 | 跨项目 | 任务级 403、对象 404 |
| NEG-04 | 无 Worker 偷跑 | gate denied；无 Attempt/Lease/执行 |
| NEG-07 | 自批 | 仅 S2 创建验收记录时 403 `self_acceptance_forbidden` 且不落库；内部 helper 复用同一身份判定集合，不要求先通过 API 造出自批记录再走 S4 |
| NEG-08 | 未验收不得合并 | 无当前 Revision passed review 不得写 merge_records；旧 begin_merge/merge 置 task.merge_status=merged 仍不使 cabinet merged 报告成立；status_mismatch 归 A-08 |
| NEG-12 | 资源超限 | `worker_resource_limit_exceeded`；不超售 |
| REG-97 | 既有回归 | 97/97 全绿；S1/S2/S3/S4 原测试不弱化 |
| E2E-ENV | 真实本地环境 | 真实 Git SHA/WAL/ASGI；仅 `git config --local`，禁 global/system；无远端/付费/消息发送 |
| UNVER-01 | 未验证边界 | stage1_worker 27 TCP、GUI 浏览器、真实远端/通知仍 `[待验证]` |

## 5. 依赖与阻塞

| 依赖 | 状态 | 处理 |
|---|---|---|
| S5-01 评审 | `[待准入]` | Grok/规划师准入后再整合 |
| S2 冷启动特批 | `[待裁决]` | 仅阻断合入 `main`，不阻断 S5 本地整合/验证；等待所有者 |
| S1–S5 合流顺序 | `[待裁决]` | 仅阻断合入 `main`；S5 本地整合不推远端，等待统一排序 |
| S2 内部门禁 helper | `[需开发]` | S5-03 抽取纯业务判定，复用同 session、不做鉴权/不新 session/不写 merge_gate.checked；不扩大 S2 API 角色 |
| 真实本地 Git | 可用（temp）`[待验证]` | 仅本地临时仓库/Worktree；只 `git config --local`；不冒充远端 |
| pytest/ASGI 环境 | `[待验证]` | 若被拒，记录 HTTP 未实测；不伪造 |
| 真实远端 Git/通知/付费模型 | `[需开发]` | 不在 S5；后续执行器 |
| stage1_worker 27 TCP / GUI 浏览器 | `[待验证]` | 仍为未验证边界 |
| S1 IntegrityError 收紧 | `[需开发]` | 不在 S5 改 S1；另立后续加固 |

### 5.1 PR 合并前门禁

- S5 自身 PR 的合并前置与 S1–S5/004–006 排序 `[待裁决]`，仅阻断合入 `main`，不阻断本地整合/验证。
- 阶段 2 工程代码 PR 在产品刑部通过前不合并；纯文档 PR 另按 M1。

## 6. 证据与归档

- 本批证据：两份契约文档、`verify_stage0`、`git diff --check`、行尾空白检查；无代码/合并/测试。
- S5 实施后：`docs/reports/stage2-s5-mvp-integration/`（计划）；Git base/head/merge SHA、WAL/ASGI/命令退出码、review/merge/report ID、审计事件。
- 不写 Token/密钥/个人目录；不把本地临时 Git 当远端证据。

## 7. 明确不做

- 不写业务代码、不创建/改迁移、不合并分支、不推远端、不开 PR。
- 不新增角色/改 RBAC、不改 001–003/content_hash、不改阶段 1 契约。
- 不调用付费模型、不发送真实消息、不改 DS Bot/GUI/Plan。
- 不把 97 项测试或本地 E2E 通过表述为阶段 2 完成/已合入 main/产品刑部通过。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S5 整合、S4×S2 真实绑定、MVP-A/B/C E2E、风险与验证 | `[待准入]`；不合并/不编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：verdict 顺序/details、create_merge 时序、可达负向、裁决不阻断本地、Worker/额度精确码、NEG-08/六迁移/local git config | 待第 2 轮复审 |
| v0.3 | 2026-11-23 | 哦鲸鲸 | 按第 2 轮复审 3 处残留：NEG-07 仅 S2 403、C-02 三句额度精确对齐、迁移矛盾句删除 | 待第 3 轮复审 |

## 9. 批准与交接

| 角色 | 姓名/Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S5-01 工程复核 | 2026-11-23 |
| 治理批准 | 所有者/有效最高治理 | S2 冷启动、S1–S5 合流、产品刑部待裁决 | 2026-11-23 |