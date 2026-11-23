# 阶段 2 S4 任务计划：受控 Git 交付、M1–M3 合并证据与内阁回奏

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.2（S4-01 首轮复审 6 项返工；待第 2 轮复审） |
| 日期 | 2026-11-23 |
| 关联子 PRD | [S4 子 PRD](stage2-s4-git-merge-cabinet-sub-prd.md) |
| 关联验收方案 | [阶段 2 MVP 测试与验收方案](stage2-mvp-test-acceptance-plan.md) |
| 关联 CORE | CORE-007 / CORE-013（主）；CORE-001 / CORE-003 / CORE-008 / CORE-015（支撑） |
| 基线 | 本地 `main` `d6a9187`；S2 `bcd8030`、S3 `e2aaa07` 未合入；远端未复核 |
| 风险级 | 暂定 M2；新增角色枚举、改既有 RBAC、改 001–003、改 `TaskRevision/content_hash`、真实 Git/GitHub 远写、真实群聊发送或产品交付宣告时升 M3 |
| 迁移 | 暂定 `migrations/006_git_merge_cabinet.sql`（S2 004、S3 005；合流前统一排序；不改 001–003） |
| 测试目录 | `tests/stage2_cabinet/` |
| 当前状态 | S4-01 首轮 Grok 不通过，已按 6 项口径返工；待第 2 轮复审；S4-02~S4-08 未开工；无业务代码、无迁移、无提交 |

## 1. 切片目标与完成定义

在中央账本内建立阶段 2 控制面最后两块拼图：A-05 受控交付记录、A-07 M1–M3 合并证据、A-08 内阁唯一对外回奏与通知幂等；所有判定可由账本与审计复现。

完成定义：

- S4-01：两份契约完成并经规划师/Grok 评审准入；本批不写代码、不建迁移。
- S4-02~S4-08：按 §2 交付；全部检查通过；独立工程复核通过。
- 不新增角色枚举、不改 001–003、不改 `TaskRevision/content_hash`、不改阶段 1 `POST /tasks`/`transition`/`acquire_lease`。
- 不执行真实 Git/GitHub 写、不发送真实群聊；只做账本控制面。
- 未验证项、阻塞与风险如实记录；不得把契约表述为已实现。

### 1.1 当前项状态（2026-11-23）

| 项 | 状态 | 证据 / 限制 |
|---|---|---|
| S4-01 编码前契约 | `[待准入]` | 首轮 Grok 不通过，已按 6 项口径返工；待第 2 轮复审 |
| S4-02 006 迁移 / 模型 / 触发器 / 动态断言 | `[待准入]` | 未开始；本批禁止创建迁移文件 |
| S4-03 git_deliveries 服务/API | `[待准入]` | 未开始；A-05 字段/路径/分支规则冻结于 §5.1 |
| S4-04 merge_records 服务/API | `[待准入]` | 未开始；M1–M3/自合/M3 门禁冻结于 §5.2 |
| S4-05 cabinet_reports 服务/API | `[待准入]` | 未开始；唯一发言/状态一致性/幂等冻结于 §5.3 |
| S4-06 测试套件 | `[待准入]` | 未开始；`tests/stage2_cabinet/` 尚未创建 |
| S4-07 回归/阶段 1 兼容 | `[待准入]` | 未开始；动态迁移断言；旧契约不退化 |
| S4-08 独立复核/证据回填 | `[待准入]` | 未开始；依赖 S4-02~S4-07 |

## 2. 任务分解

| ID | 任务 | 依赖 | 产出 | 验证 / 证据 | 责任 |
|---|---|---|---|---|---|
| S4-01 | 编码前契约：交付/合并/回奏字段、M1–M3、身份、状态一致性、API/角色/幂等、测试矩阵 | 子 PRD 准入 | 本文件 + 子 PRD | 规划师/Grok 评审；无代码/迁移 | 哦鲸鲸 + 大肥龙规划师（哈基米代理统筹） |
| S4-02 | 迁移 006 与 `GitDelivery`/`MergeRecord`/`CabinetReport` 模型；约束/索引/不可变触发器；动态迁移断言 | S4-01 | `migrations/006_git_merge_cabinet.sql`、`models.py` | 空库/现库迁移；001–003 文件/校验和不变；触发器拒绝；四处阶段 1 断言改为按目录动态计算 | 哦鲸鲸 |
| S4-03 | `git.delivery.create/read`：绑定 current revision/succeeded attempt；SHA/分支/worktree/changed_files/diff/PR 校验；不可变；幂等 | S4-02 | 服务/API/schemas | A-05；Attempt 不存在/跨任务 404、同任务旧 Revision 409、非 succeeded 409；main/master 应用层 422；Plan/绝对路径拒绝；secret 422；回放 | 哦鲸鲸 |
| S4-04 | `merge.record.create/read`：M1/M2/M3；self-merge 403；M3 supreme+approval_ref；delivery/SHA 绑定；同 delivery 唯一；幂等 | S4-02/S4-03 | 服务/API/schemas | A-07/NEG-08；M3 非 supreme 在任务存在后、普通角色拒绝前 `m3_requires_governor`；ACR 格式 422/verdict 409；重复 409；不可变 | 哦鲸鲸 |
| S4-05 | `cabinet.report.create/read`：唯一对外身份；blocked/merged/delivered 状态一致；refs 白名单；幂等；不可变 | S4-02~S4-04 | 服务/API/schemas | A-08；工部/刑部/Worker 403；虚报 merged/delivered 409；secret 422 | 哦鲸鲸 |
| S4-06 | 测试集：A-05/A-07/A-08、NEG-01/02/05/08/09、M3、自合、越权回奏、虚报、不可变、并发幂等 | S4-03~S4-05 | `tests/stage2_cabinet/` | pytest + 服务层 + 临时 SQLite；HTTP 未实测需标注 | 哦鲸鲸 |
| S4-07 | 回归/阶段 1 兼容：tasks/transition/acquire_lease、迁移动态断言、旧接口不退化 | S4-06 | 回归证据 | stage1_checks/pytest；git diff --check | 哦鲸鲸 |
| S4-08 | 独立工程复核与覆盖/证据回填；Grok 只读复核；风险/缺口记录 | S4-07 | 复核记录、覆盖矩阵、报告 | Grok 复核；命令/退出码/哈希；不冒充产品刑部 | Grok + 哦鲸鲸 |

## 3. 计划验收命令（S4 实施后）

```text
python -B -m pytest tests/stage2_cabinet -q
python scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -m unittest discover -s tests -v
python -m py_compile <新增/修改 Python 文件>
ruff check --no-cache <新增/修改 Python 文件>
git diff --check
```

本批均未执行于 S4 代码（无实现）；不得以“计划命令”冒充证据。S4-01 仅执行文档级 `verify_stage0` 与 `git diff --check`。

## 4. 关键验收用例（计划）

| 编号 | 场景 | 输入 / 步骤 | 期望 | 证据 |
|---|---|---|---|---|
| A-05-delivery | 合法隔离交付 | 当前 revision + succeeded attempt；base/head 不同；feat 分支；安全 worktree/files；diff ≥8 | 200；delivery 落盘；不可变；Task 状态不变 | delivery/事件/审计 |
| A-05-attempt | Attempt 存在性/归属/状态 | 不存在或跨任务；同任务旧 Revision；同 task+revision 但非 succeeded | 404 `not_found`（同形）；409 `attempt_mismatch`；409 `attempt_not_ready` | 响应/计数 |
| A-05-protected | 直接写主线 | branch=`main`/`master`/首尾 `/`/空白/控制字符 | 应用层 422 `protected_branch_forbidden`/`validation_error`；零写入 | 响应/计数 |
| A-05-rules | 文本与路径规则 | diff/CI/summary 空泛词；worktree/changed_files/diff/pr/target/ci/approval/summary/refs 含凭据；Plan 目录段 | 422 `evidence_insufficient`/`secret_detected`/`invalid_changed_file`；不落原文 | 响应/审计 |
| A-05-empty | 空提交冒充 | head==base | 422 `validation_error` | 响应 |
| A-05-path | 私密/越界路径 | 绝对路径/盘符/`..`/`Plan/` DOCX/worktree 用户名 | 422 `invalid_worktree_ref`/`invalid_changed_file` | 响应 |
| A-07-m1m2 | 受控合并登记 | governor/agent 登记 M1/M2；base/head 匹配；刑部 passed 声明；CI 摘要 | 200；merge 记录；不可变 | merge/事件/审计 |
| A-07-m3 | M3 硬门禁 | governor + approval_ref | 200；M3 记录 | merge/审计 |
| A-07-m3-deny | M3 降级伪装 | agent/developer/tester 提 M3；或无 approval_ref | 任务存在检查后 403 `m3_requires_governor`；无 approval_ref 422 `validation_error`；零记录 | 响应 |
| A-07-xingbu | 刑部引用/结论 | 非 ACR 格式；ACR 格式但 verdict 非 passed | 422 `validation_error`；409 `xingbu_not_passed` | 响应 |
| A-07-delivery | Delivery 存在性/归属 | 不存在或跨任务；同任务旧 Revision | 404 `not_found`（同形）；409 `delivery_mismatch` | 响应/计数 |
| A-07-self | 自审自合 | `merged_by == delivery.submitted_by` | 403 `self_merge_forbidden`；零记录 | 响应/审计 |
| A-07-sha | 证据不一致 | base/head 与 delivery 不同；merge_sha==base | 409 `base_sha_mismatch`/`head_sha_mismatch`；422 | 响应 |
| A-07-dup | 重复合并 | 同 task/revision/delivery 不同键 | 409 `duplicate_merge_record`；不回放伪造成功 | 响应/计数 |
| A-08-progress | 内阁进展回奏 | supreme/agent；progress；安全摘要/refs | 200；report 落盘；通知幂等 | report/审计 |
| A-08-unauthorized | 下级对外发言 | developer/tester/worker 回奏 | 403 `cabinet_only_reporting`；零记录 | 响应/审计 |
| A-08-blocked | 虚报受阻 | report=blocked，任务非 blocked | 409 `status_mismatch` | 响应 |
| A-08-merged | 仅提交冒充合并 | 有 delivery 无 merge，报告 merged；或仅 task.merge_status=merged | 409 `status_mismatch`；只认 merge_records | 响应 |
| A-08-delivered | 提交/合并冒充已解决 | 有 merge 但 acceptance_status!=accepted，报告 delivered | 409 `status_mismatch` | 响应 |
| A-08-refs | 引用白名单 | refs 缺 task/revision 或跨对象 | 422 `invalid_related_ref` | 响应 |
| NEG-01 | 角色越权 | tester/worker 写 delivery/merge；developer 自合 | 403 `forbidden`/`self_merge_forbidden` | 审计 |
| NEG-02 | 跨项目 | 任务级写/读；单对象直查 | 任务级 403/404；对象直查 404 | 响应/审计 |
| NEG-05 | 旧 Revision | 旧 revision_id 提交 delivery/merge/report | 409 `stale_revision`；零写入 | 响应/计数 |
| NEG-08 | 未验收合并 | ACR 格式非法；ACR 合法但 verdict 非 passed；报告 merged/delivered 不实 | 422 `validation_error`；409 `xingbu_not_passed`；409 `status_mismatch`；零记录 | 响应 |
| NEG-09 | 凭据泄漏 | worktree/changed_files/diff/pr/target/ci/approval/summary/refs 含敏感模式 | 422 `secret_detected`；不落原文；脱敏审计 | 响应/审计 |
| IMM-01 | 不可变 | UPDATE/DELETE delivery/merge/report | 触发器拒绝；无更新/删除 API | SQL/服务层 |
| IDEM-01 | 同键同体 | 重复写三类记录 | 回放原响应；只一行 | 两次响应/计数 |
| IDEM-02 | 同键异体 | 同键不同体 | 409 `idempotency_conflict`；零新增 | 响应/计数 |
| CON-01 | 幂等并发恢复 | 精确 idempotency 唯一冲突；缺失行 | 重鉴权；有行回放，无行重抛；不伪造成功 | 服务层/数据库 |
| REG-01 | 迁移兼容 | 006 无 004/005 时执行；动态断言 | 四处阶段 1 断言按 `migrations/*.sql` 目录排序；001–003 存在且顺序不变 | stage1_checks |
| REG-02 | 阶段 1 兼容 | tasks/transition/acquire_lease | 既有测试不退化 | pytest/stage1_checks |

## 5. 依赖与阻塞

| 依赖 | 当前状态 | 阻塞处理 |
|---|---|---|
| S4-01 评审/准入 | `[待准入]` | Grok 只读复核 + 规划师准入；未准入不编码 |
| S2 004 / S3 005 / S4 006 合入顺序 | `[待裁决]` | S2/S3 未合入 `main`；S4 暂用 006；`Database.migrate` 按文件名排序；实现阶段须同步修改 `scripts/stage1_checks.py`、`tests/stage1/test_restart.py`、`tests/stage1/test_migrations.py`、`tests/stage1_worker/test_worker_service.py` 四处断言为目录动态计算，仍断言 001–003 存在有序 |
| S2 刑部真实验收 | `[需开发]` | S4 只校验 `ACR-` 引用格式与 `xingbu_verdict=passed` 声明；合流后串联真实 `acceptance_reviews` FK/状态 |
| 真实 Git/GitHub 执行 | `[需开发]` | S4 只登记声明；不执行 commit/push/merge；端到端执行器后续 |
| 真实群聊/通知发送 | `[需开发]` | S4 只登记回奏与幂等键；CORE-013 执行器后续 |
| changed_files/diff/PR 真实性 | `[需开发]` | S4 只校验结构/路径/脱敏；真实 diff/PR 校验后续 |
| M3 owner 批准核验 | `[需开发]` | S4 只要求 approval_ref 非空并审计；真实批准后续 |
| HTTP/ASGI 测试环境 | `[待验证]` | 若被拒绝，记录 HTTP 未实测；服务层/静态优先 |

### 5.1 PR 合并前门禁（不阻塞本地编码准入）

- S4 自身代码 PR 的合并前置条件与 004/005/006 排序 `[待裁决]`，需规划师/所有者裁决。
- 实现阶段同步修改四处阶段 1 迁移断言为目录动态计算；不改 001–003 文件或校验和。
- 阶段 2 工程代码 PR 在产品刑部通过前不合并；纯文档 PR 另按 M1 门禁执行。

## 6. 证据与归档

- 本批证据：两份契约文档路径、`verify_stage0` 结果、`git diff --check` 结果；**无代码、无迁移、无测试**。
- S4 实施后计划归档：`docs/reports/stage2-s4-git-merge-cabinet/`（本批不创建）；三条记录保存 JSON、哈希、事件/审计 ID。
- 不写入 Token、Cookie、密钥、个人目录或内网地址；不把聊天摘要当证据。
- 独立复核：Grok 只读；产品刑部/真实 Git/通知执行器另行安排。

## 7. 明确不做

- 不写业务代码、不创建 `migrations/006_git_merge_cabinet.sql`、不改 001–003。
- 不新增角色枚举、不改五角色 RBAC、不修改 `TaskRevision/content_hash`。
- 不执行真实 Git/GitHub 写、commit/push/merge；不发送真实群聊/通知。
- 不改既有 `POST /tasks`、`transition`、`acquire_lease`、`control_plane/web`、`Plan/` 或 DS Bot；既有 `begin_merge`/`merge` 仍可由 supreme/developer 置 `merge_status=merged` 并绕过 `merge_records`，本切片不收紧。
- 不提交、不推送、不开 PR、不合并；本批只本地文档。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-23 | 哦鲸鲸 | 初稿：S4 编码前任务计划、S4-01~S4-08、测试矩阵与阻塞 | `[待准入]`；不编码 |
| v0.2 | 2026-11-23 | 哦鲸鲸 | 按首轮复审 6 项返工：旧合并转换绕过、Attempt/Delivery 404 vs 409、M3 免成员/顺序、ACR 格式/verdict、分支/词表/凭据/Plan、四处动态迁移断言 | 待第 2 轮复审 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 大肥龙规划师（哈基米代理统筹） | `[待准入]` | 2026-11-23 |
| 独立审查 | Grok | 待 S4-01 工程复核 | 2026-11-23 |
| 治理批准（如需要） | 所有者 / 有效最高治理 | M3/内阁/迁移排序待裁决 | 2026-11-23 |