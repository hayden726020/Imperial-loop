# 阶段 6 S1 组织/部门编制、认证与账号池/额度治理检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST6-S1 工程终审检查点；阶段 6 S1 纯文档 M1 同步） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `main` `7d8331d62b9f1a717994b4681b8fdc86748c4838`（PR #17，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3` / PR #13 `51dab65` / PR #14 `c622228` / PR #15 `9285b4b` / PR #16 `e81c15c`）；远端未复核 |
| 范围 | 阶段 6 首切片 ST6-S1（组织/部门编制、吏部 Agent 认证、理藩院账号池接入审批、户部额度策略治理：CORE-004 / CORE-006 / CORE-014，支撑 CORE-003）的契约、迁移、内核、动作键、路由、测试与工程复核边界 |
| 状态 | **ST6-S1 已通过 Grok 工程终审并在本地隔离分支提交；未推送、未合入 `main`、未开工程 PR、未产品验收；阶段 6 未关闭；阶段 2–5 亦未关闭** |
| 下一可续接 | ST7-S1（礼部知识记忆与可复用 Skill 经验沉淀账本：CORE-011）保持 `[待准入]` |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 5 S2 构建/发布/回滚检查点台账](stage5-s2-release-rollback-checkpoint.md)、[阶段 5 S1 Bug 自动闭环检查点台账](stage5-s1-bug-lifecycle-checkpoint.md)、[阶段 4 S2 本地多模块端到端检查点台账](stage4-s2-multimodule-e2e-checkpoint.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程终审替代产品刑部验收，也不预填阶段 6 完成。ST6-S1 的两份已准入 v0.2 契约、`migrations/012_org_governance_ledger.sql`、`control_plane/org_governance.py` 与 `tests/stage6_org_governance/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 阶段 6 S1 检查点总览

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 | 状态 |
|---|---|---|---|---|---|---|
| ST6-S1 | `feat/stage6-s1-org-governance-ledger` | `c808b46622d48f5677aec5033b98d715838fd4bf`（ST5-S2） | `b03bc7066ca9f89e50913aa603f70af0e37ce837` | CORE-004 / CORE-006 / CORE-014（主）；CORE-003（支撑） | Grok ST6-S1-08 第 2 轮通过（32/32 passed，33.33s） | 本地提交；未合入 `main` |

该切片改动 **22 files, +4203/−33**：未推送、未开工程 PR、未合入 `main`；工程终审不等于产品刑部验收。阶段 6 的工程链在本地完成“部门编制 → Agent 岗位认证 → 账号池接入审批 → 额度策略与消耗账本 → 调度前确定性评估”的控制面闭环，但阶段 6 尚未产品级关闭；组织/额度/账号策略的所有者裁决仍保留。

## 2. ST6-S1 详情

- 迁移：新增 `migrations/012_org_governance_ledger.sql`（173 行，SHA-256 `25c0b34fe46561b1a2b60cdac92a566672e9b112babb64b5ce5a70f2eaa2fc2f`）：`org_departments` / `org_agent_rosters` / `org_certification_events` / `account_pool_entries` / `quota_policies` / `quota_usage_ledger` 六表；`org_certification_events` 与 `quota_usage_ledger` 共 4 个 append-only 触发器；`quota_policies` 项目默认级/部门级 2 个 partial unique index；可变治理表 `version` CAS；`migrations/001`–`011` 零改动。
- 代码：新增 `control_plane/org_governance.py`（1320 行，SHA-256 `56f5d212e3e48eb6079d8212be33bd8811d42608b6ceab044327e00dd4f6e14c`），并修改 `api.py` / `models.py` / `schemas.py` / `service.py`：新增 13 个动作键（既有 74 → 87）、16 条路由、6 个 ORM 模型与 10 个请求模型。
- 契约：两份已准入 v0.2 冻结契约随分支提交——子 PRD（SHA-256 `e81fc7bec85c93b83e45e1fe79f3c2944b936df77cb049aadc2561dde478cc33`）与任务计划（SHA-256 `ed64cfe1efd406d6df89102d2fe6edba923b8fb0d252a6f563808db30e531047`）；`main` 尚无该文件。
- 断言同步：9 个既有测试文件共 **30 处修改 + 12 处新增 = 42 行迁移断言**，另 `tests/stage5_release_rollback/test_migrations.py` 函数名 1 行修改；`009` / `010` / `011` 字面量链完整保留，4 个动态读取迁移的文件未改。
- 测试：新增 `tests/stage6_org_governance/` 5 文件 **32 条用例**（`ORG-01~15`、`NEG-ORG-01/01B~10`、`MIG-ORG-01~03`、`REG-ORG-01`）；`test_org_governance.py` 826 行（SHA-256 `4a8626677de1702ef7b7df492e3eae681a80e83d0448a448721db576233fa5e4`）、`test_migrations.py` 63 行（SHA-256 `60918c1366dc9562675a31497c7ab9d7d994211880bfdafe79b243bef407d3bf`）。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok ST6-S1-08 R1 | 独立复跑 `tests/stage6_org_governance` **30/30 passed（29.92s）**，不通过；指出 3 项必改：`decide_account_entry` 未扫描 `decision_reason` 凭据、`certify_roster` 吊销理由未校验 ≥8 字符、`NEG-ORG-10` 未真实撞 `org_departments` 行 CAS |
| Grok ST6-S1-08 R2 | **通过**：独立复跑 `tests/stage6_org_governance` **32/32 passed（33.33s）**；确认 22 文件 SHA-256、基线 `c808b46`、`001`–`011` 零漂移、30+12 断言行差异、87 动作键、16 路由、双 CAS 与跨项目口径全部吻合 |
| 哈基米实测 | `tests/stage6_org_governance` **32/32 passed（11.45s）**；既有全量回归 **250/250 passed**，合计 **282/282 passed**；`ruff`、`stage1_checks`（9/9）、`verify_stage0`（153 份）、`unittest` 25/25（7.621s）、`git diff --check` 全部 EXIT=0（`[文档依据·未实测]`） |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、旧句扫描、行尾空白与 CRLF 检查；见 §7。
- 上述数字仅用于记录 ST6-S1 的工程复核范围；阶段 1–5 的既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **部门与编制**：`department_key` 覆盖内阁/军机处/吏部/户部/兵部/工部/刑部/理藩院/礼部九键；`org_departments` 项目内唯一，`max_active_agents` 为 `certified` 上限，`allowed_tiers_json` 仅指模型档位 `D1`–`D4`，与吏部能力等级 `T1`–`T4` 相互独立。
- **认证状态机**：`pending → certified → suspended → revoked`；`revoked` 终态不可逆；非法转换 `409 certification_transition_invalid`；`pending`/`suspended`/`revoked` 在评估中一律视为未认证。
- **双行 CAS（认证入岗）**：`pending`/`suspended → certified` 在核验 `COUNT(certified) < max_active_agents` 后，同一事务对 `org_departments` 行执行 `version` CAS，同时对 `org_agent_rosters` 行执行 `version` CAS；部门行 `rowcount != 1` → `409 stale_version` 并整笔回滚。并发认证仅 CAS roster 不足以互斥，必须由部门行 CAS 串行化。
- **吊销理由**：`outcome="revoke"` 的 `reason` 去空白后须 ≥8 字符，校验在幂等之后、状态写入之前；不满足 `422 validation_error`，不写 `org_certification_events`、不改 roster。
- **账号池与凭据**：`billing_mode` 明确 `subscription` / `api` 分账；`credential_ref` 仅接受 `vault://` 脱敏句柄；`account_key` / `provider` / `credential_ref` / `decision_reason` 全部经 `admission.SECRET_PATTERNS` 扫描，命中 `422 credential_material_detected`，审计只记字段名，不落库、不回显原文。
- **账号审批**：`pending → approved / rejected / revoked`；批准/驳回/吊销由 `supreme_governor` 独占，`403` 在幂等回放前判定；`approved → revoked` 允许吊销；`reject`/`revoke` 理由 ≥8 字符。
- **额度与评估**：`quota_policies` 支持项目默认级与部门级，解析优先部门级；`quota_usage_ledger` append-only、`units > 0`；`evaluate-dispatch` 只读、不消耗额度，仅写 `governance.evaluated` 审计；`quota_soft_limit_exceeded` 仅告警，`quota_hard_limit_exceeded` 阻断；`department_cap_exceeded` 在评估中**只进 `warnings`、不进 `reasons`**，不阻断已认证 roster。
- **跨项目口径**：路径级跨项目访问统一 `_member_or_404` → `404 not_found`（`supreme_governor` 除外）；本项成员在 `evaluate-dispatch` 请求体传入他项 `agent_roster_id` / `account_entry_id` 时返回 `200` + `allowed=false` + `agent_roster_missing` / `account_entry_missing`，不返回 404。
- **写端顺序**：`404（含跨项目非成员）→ 403（含 governor 独占在幂等回放前）→ 幂等回放 → 缺键 422 → 业务/凭据 422 → 业务 409`；写锁在鉴权之后，持锁后不调用 `_deny` / `_record_rejection`。
- **审计与业务表**：审计统一经既有 `_audit` 写真实表 `audit_events`；本切片对既有 Bug/构建/发布等业务表零写入，仅新增本切片六表。

## 5. 未验证项（诚实边界）

- 真实供应商账号/API/CLI/订阅登录态接入：未执行，`[需开发]` / `[待验证]`。
- 真实供应商额度探测、计费对账、账号池轮换与任何付费模型调用：未执行，`[需开发]` / `[待验证]`。
- 跨物理机并发、真实网络分区与多机部门行 CAS 互斥：只验证同机 SQLite WAL 与进程内 ASGI 传输，跨机行为 `[待验证]`。
- 真实组织架构落地、军机处全量规划、编制自治人事全链：未实现，`[需开发]`。
- **治理边界**：ST6-S1 仅本地隔离分支提交，未合入 `main`；Grok 工程终审不等同产品刑部独立验收；阶段 2、3、4、5、6 均未关闭；阶段 6 组织/额度/账号策略所有者裁决未完成。
- **下一可续接**：ST7-S1（礼部知识记忆与可复用 Skill 经验沉淀账本：CORE-011）保持 `[待准入]`。

## 6. 结论

- ST6-S1（`b03bc70`）已通过 Grok 独立工程终审并在隔离分支完成本地提交；`main` 尚未包含该工程提交。
- 覆盖矩阵中 CORE-004 / CORE-006 / CORE-014 仍记 `开发中`，CORE-003 仍记 `部分实现`，其余 CORE 状态均不变；本台账只更新工程证据列与缺口列。
- 阶段 6 工程链已本地闭环，但产品刑部验收、阶段 6 产品级关闭、阶段 2–5 关闭与阶段 6 组织/额度策略所有者裁决均未完成。

## 7. 本台账验证

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

- 验证范围：文档结构/相对链接/敏感模式扫描与空白/CRLF 检查。
- 本工作树实测：`python -B scripts/verify_stage0.py` 结果 `PASS`（`secret_scan` 扫描当前工作树文本、`relative_links` 全部可解析）；`git --no-optional-locks diff --check` EXIT=0；四份文档 CRLF=0、无行尾空白。文本计数随工作树不同而变化，故不写死为固定值。
- 未执行 pytest/ASGI；本台账不把回执转写为本会话实测。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 新增 ST6-S1 检查点、分支/Commit/CORE/回执、六表与双 CAS/凭据/跨项目/评估口径、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |
