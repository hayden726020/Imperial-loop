# 阶段 7 S1 礼部知识记忆与可复用 Skill 经验沉淀检查点台账

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 版本 | v0.1（ST7-S1 工程终审检查点；阶段 7 S1 纯文档 M1 同步） |
| 日期 | 2026-11-25 |
| 基线 | 本地 `main` `0a995964dcb6a7eb09ccc0a7090c017cb9bdd5b4`（PR #18，叠加 PR #5 `d6a9187` / PR #6 `7a089e1` / PR #7 `44e7475` / PR #9 `6bf0053` / PR #10 `ebbdb8c` / PR #11 `799703b` / PR #12 `8b49fb3` / PR #13 `51dab65` / PR #14 `c622228` / PR #15 `9285b4b` / PR #16 `e81c15c` / PR #17 `7d8331d` / PR #19 `3e2fa5c`）；远端未复核 |
| 范围 | 阶段 7 首切片 ST7-S1（礼部知识记忆与可复用 Skill 经验沉淀账本：CORE-011）的契约、迁移、内核、动作键、路由、测试与工程复核边界 |
| 状态 | **ST7-S1 已通过 Grok 工程终审并在本地隔离分支提交；未推送、未合入 `main`、未开工程 PR、未产品验收；阶段 7 未关闭；阶段 2–6 亦未关闭** |
| 下一可续接 | ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012）保持 `[待准入]` |
| 关联文档 | [总路线图](../plans/stage2-9-roadmap.md)、[覆盖矩阵](../standards/master-prd-coverage-matrix.md)、[阶段 6 S1 组织/部门编制检查点台账](stage6-s1-org-governance-checkpoint.md)、[阶段 5 S2 构建/发布/回滚检查点台账](stage5-s2-release-rollback-checkpoint.md)、[阶段 5 S1 Bug 自动闭环检查点台账](stage5-s1-bug-lifecycle-checkpoint.md)、[阶段 4 S2 本地多模块端到端检查点台账](stage4-s2-multimodule-e2e-checkpoint.md) |

本台账只记录当前事实与治理边界：不把本地隔离分支表述为已合入 `main`，不把 Grok 工程终审替代产品刑部验收，也不预填阶段 7 完成。ST7-S1 的两份已准入 v0.2 契约、`migrations/013_knowledge_skill_ledger.sql`、`control_plane/knowledge.py` 与 `tests/stage7_knowledge_skill/` 均位于该工程分支，尚未进入 `main`，故本台账仅以文本引用，不提供相对链接。

## 1. 阶段 7 S1 检查点总览

| 切片 | 分支 | 基线 | 精确 Commit | 关联 CORE | 工程复核 | 状态 |
|---|---|---|---|---|---|---|
| ST7-S1 | `feat/stage7-s1-knowledge-skill-ledger` | `b03bc7066ca9f89e50913aa603f70af0e37ce837`（ST6-S1） | `0a1b1995921059ebee57a9852abde9045f680f16` | CORE-011（主） | Grok ST7-S1-08 R1 通过（31/31 passed，70.22s） | 本地提交；未合入 `main` |

该切片改动 **23 files, +3855/−37**：未推送、未开工程 PR、未合入 `main`；工程终审不等于产品刑部验收。阶段 7 的工程链在本地完成“知识条目与可复用 Skill 版本化账本（草稿/待审/正式/弃用与 Skill 激活/吊销状态机、多版本追加降回 pending、CAS、引用、不可变事件与凭据过滤）”的控制面闭环，但阶段 7 尚未产品级关闭；知识/Skill 生态与模型进化的所有者裁决仍保留。

## 2. ST7-S1 详情

- 迁移：新增 `migrations/013_knowledge_skill_ledger.sql`（SHA-256 `60a78fff4cf19ed3a45157a557f0a9bb04e1627fc038219e132d3e7501429d8a`）：`knowledge_entries` / `knowledge_entry_versions` / `skills` / `skill_versions` / `skill_review_events` / `knowledge_skill_refs` / `knowledge_skill_events` 七表；共 10 个 append-only 触发器；`migrations/001`–`012` 零改动。
- 代码：新增 `control_plane/knowledge.py`（SHA-256 `74476b44ef7a460d5020c30d53877b34c70fd40aacf192be5b0daa6b7e0e0262`），并修改 `api.py` / `models.py` / `schemas.py` / `service.py`：`ACTOR_TYPES` 保持 5 值；新增 15 个动作键（既有 87 → 102）；新增 17 条路由（既有 125 → 142，其中 `/skills/events` 注册于 `/skills/{skill_id}` 之前、`/knowledge/search` 动作键为 `knowledge.search`）；审计统一经 `_audit` 写 `audit_events`。
- 契约：两份已准入 v0.2 冻结契约随分支提交——子 PRD（SHA-256 `13170f709df07bf261f3464156a8962121c799b6e463e31c8375b88761c5be8a`）与任务计划（SHA-256 `28565a4a3e28c58594b3a5456ca5f8eefeadaaeeecb3bd40844b7d818d53fdf7`）；`main` 尚无该文件。
- 断言同步：10 个既有测试文件共 **35 处修改 + 17 处新增 = 52 行迁移断言**，另 2 行函数名修改（diff 54 插入 / 36 删除），迁移计数由 12 同步为 13。
- 测试：新增 `tests/stage7_knowledge_skill/` 5 文件 **31 条用例**（`test_knowledge_skill.py` SHA-256 `a0e10fbacd75a2a9b0bed0b71fef1d08afd848aa11caa44b2a36b7d9d13003a2`、`test_migrations.py` SHA-256 `1c13dc3506e3363d6fc638a0075956dd866cbe0255b8b10008f790751880bfcf`、`helpers.py` SHA-256 `735402381e8bc46eaf8ec9a2ca827290cfb129ff1e866488e0433fcc46779a61`）。

## 3. 工程复核回执

以下为 Grok 与哈基米回报的复跑回执，由本台账转写；**本纯文档会话未重新执行这些 pytest 命令**，统一标 `[文档依据·未实测]`，不作为本机当前实测。

| 复跑方 | 结果 |
|---|---|
| Grok ST7-S1-08 R1 | **通过**（工程终审，非刑部产品验收，非合入 `main` 许可）：独立复跑 `tests/stage7_knowledge_skill` **31/31 passed（70.22s）**，EXIT=0；核验 23 份文件 SHA-256、`migrations/001`–`012` diff=0 与全部 v0.2 语义对齐 |
| 哈基米实测 | `tests/stage7_knowledge_skill` **31/31 passed（55.01s）**；阶段 1–6 既有回归 **233/233 passed**（阶段 4–6 `102/102` `310.77s` + 阶段 1–3 `131/131` `320.50s`，合计 **264/264**）；`ruff`、`stage1_checks`（9/9）、`verify_stage0`（文本扫描，未命中敏感模式）、`unittest` 25/25（15.579s）、`git diff --check` 全部 EXIT=0（`[文档依据·未实测]`） |

- 本台账新增/更新的验证：`python -B scripts/verify_stage0.py`、`git --no-optional-locks diff --check`、行尾空白与 CRLF 检查；见 §7。
- 上述数字仅用于记录 ST7-S1 的工程复核范围；阶段 1–6 的既有数字保持原样，不因本台账合并或重写。

## 4. 口径备注（实现事实）

- **提审与评审隔离**：`/submit` 仅收 `outcome="submit"`（含 Skill `rejected → pending`），`/review` 禁收 `submit`；非法 outcome 在 `_idempotent` 之前返回 403，不写库、不消费幂等键。
- **追加版本与并发 CAS 回滚**：追加新版本同事务把 status 降回 `pending`（不进默认检索、不可被引用），并用 `expected_version` 对头表 `version` 做 CAS（`rowcount != 1` 返回 409 `stale_version` 回滚）。
- **服务端内容哈希**：`strip()` 后以单个 `\n` 拼接的 UTF-8 SHA-256（知识 `title\nsummary\nbody`，Skill `instruction`，不含 `change_reason`），所有请求模型 `extra="forbid"`。
- **敏感模式防泄漏**：`name`、引用 `reason`、标题/摘要/正文/指令/变更理由/审批理由全部走 `SECRET_PATTERNS` 扫描，命中返回 422 `credential_material_detected`，审计只记字段名；同项目不存在与跨项目统一返回 404 `not_found`，引用路径对既有业务表零写入。
- **审计与业务表**：审计统一经既有 `_audit` 写真实表 `audit_events`；本切片对既有任务/Bug/构建/发布等业务表零写入，仅新增本切片七表。

## 5. 未验证项（诚实边界）

- 真实 LLM 模型自动化提取知识与 Skill 生成：未执行，`[需开发]` / `[待验证]`。
- 四层上下文运行时注入与自动压缩引擎：未执行，`[需开发]` / `[待验证]`。
- S1–S3 阶段成长生态与生产环境 Skill 效果评估/自动淘汰机制：未执行，`[需开发]` / `[待验证]`。
- **治理边界**：ST7-S1 仅本地隔离分支提交，未合入 `main`；Grok 工程终审不等同产品刑部独立验收；阶段 2、3、4、5、6、7 均未关闭。
- **下一可续接**：ST8-S1（可观测性/脱敏诊断导出、内阁群聊账本与中台总览聚合后端：CORE-013 / CORE-015，支撑 CORE-012）保持 `[待准入]`。

## 6. 结论

- ST7-S1（`0a1b199`）已通过 Grok 独立工程终审并在隔离分支完成本地提交；`main` 尚未包含该工程提交。
- 覆盖矩阵中 CORE-011 状态列保持 `未开始`，仅更新工程证据列与缺口说明。
- 阶段 7 工程控制面已闭环，但产品刑部验收、阶段 7 产品级关闭、阶段 2–6 关闭均未完成。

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
| v0.1 | 2026-11-25 | 千问大小姐 | 新增 ST7-S1 检查点、分支/Commit/CORE/回执、七表与提审/评审隔离/CAS/哈希/凭据口径、未验证项与治理边界 | 纯文档 M1 同步；不改变工程状态 |
