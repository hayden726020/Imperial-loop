# 阶段 7 S1 子 PRD：礼部知识记忆与可复用 Skill 经验沉淀账本

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.2（按 Grok 6 项硬性意见返工；待二次准入） |
| 状态 | 待准入 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE ID | CORE-011（主）；CORE-003 / CORE-015（工程支撑，复用既有权限与审计） |
| Task ID / TaskRevision | 待任务账本登记（本批仅契约，不建任务） |
| 当前人类主责 | 哈基米（代理总管，唯一指令口径） |
| 执行 Agent 身份 | 哦鲸鲸（日常开发，唯一开发负责人） |
| 基线 | 本地 `feat/stage6-s1-org-governance-ledger` `b03bc7066ca9f89e50913aa603f70af0e37ce837`（ST6-S1 本地提交，未合入 `main`）；分支 `feat/stage7-s1-knowledge-skill-ledger` |
| 创建 / 更新 | 2026-11-24 / 2026-11-24 |

本切片沿用阶段 1–6 的证据纪律：`[实测]` 附本机命令与输出；未执行项一律 `[待验证]`/`[需开发]`；不把契约文本表述为能力已实现。

> **本批边界**：只新增本子 PRD 与配套任务计划两份规划文档。不写代码、SQL 迁移、测试；不改任何既有文件与 `Plan/` DOCX；不跑 pytest；不提交、不推送。所有源码行号为基线 `b03bc70` 的只读核对结果。

> **v0.2 返工说明**：按 Grok 6 项硬性意见修订：① 动作键精确为 15 个（9 个 `knowledge.*` + 6 个 `skill.*`），87 + 15 = 102；② `GET /projects/{project_id}/skills/events` 必须在 `GET /projects/{project_id}/skills/{skill_id}` 之前注册，并加路由用例；③ `/submit` 与 `/review` 拆分 outcome 模型，`/submit` 仅 `submit`、`/review` 仅治理审批动作，不允许的 outcome 在幂等前 403；④ 追加新版本同事务写版本行、更新头表展示字段/`current_version_no` 并落 `pending`，不得留在 `approved`/`active`；⑤ 所有改头表请求携带 `expected_version`，CAS 比对头表 `version`，`rowcount != 1` → 409 整笔回滚；内容哈希按字段去空白 `\n` 连接 UTF-8 SHA-256（知识 `title\nsummary\nbody`、Skill `instruction`，不含 `change_reason`）；⑥ 凭据扫描补齐 `name` 与引用 `reason`，同项目不存在的 Task/Bug/Release/知识/Skill 统一 404。

## 1. 目标与真实问题

### 1.1 Master PRD 原文要点（只读提取，`Plan/` 未改）

- CORE-011「知识记忆与 Skill」：`四层上下文、标准交接包、S1-S3 验证/发布/继承`；`未验证候选不得冒充正式 Skill`。
- §5 礼部职责：`项目知识、工程规范、S1-S3 Skill 全生命周期`；`Skill 不能扩展工具底层权限`。
- §12 阶段 7「知识成长与继承」：`礼部 S1-S3 Skill 候选/验证/发布/继承、项目知识、Agent 档案`；退出条件 `正式与候选 Skill 区分，来源可追踪，失效可处理`。
- §8.2 功能域：`Agent 与知识（档案/编制/Skill/项目知识）`。
- §13.5 阶段退出门禁：指定场景通过、证据链完整、关键权限/版本/资源负向用例通过、已知阻塞项有责任人与后续阶段、覆盖报告已更新。

### 1.2 当前真实问题

- 控制面已有任务/Bug/发布/组织治理账本，但没有“项目知识条目”“可复用 Skill”“经验复用引用”的独立账本。
- 现有文档与聊天中的经验无法版本化、无法标记“候选/已批准/已废弃”，也无法追踪某次任务/Bug/发布复用了哪一版知识或 Skill。
- 没有防投毒准入：未经验证的内容可能与正式规则混用；自由文本也可能误带凭据。

### 1.3 期望结果

- `knowledge_entries → knowledge_entry_versions` 与 `skills → skill_versions → skill_review_events` 两组链路在本地控制面可审计、可幂等、可负向验证。
- `knowledge_skill_refs` 记录“任务/ Bug/发布/知识/Skill”对知识或 Skill 的只读复用引用，零写入既有业务表。
- 正式与候选严格区分；`supreme_governor` 独占审批/发布/废弃/吊销；未验证候选不得作为正式 Skill 被检索或引用。

## 2. 范围与非目标

### 2.1 本次范围

1. 新增 `migrations/013_knowledge_skill_ledger.sql`（7 表、5 张 append-only 表共 10 个触发器、唯一约束、`version` CAS）。
2. 新增组织知识内核（建议 `control_plane/knowledge.py`）、模型、请求模型、动作键与 HTTP 端点。
3. 新增 `tests/stage7_knowledge_skill/`，覆盖 `KN` / `SK` / `NEG-KS` / `MIG-KS` / `REG-KS`。
4. 同步既有迁移断言 `12 → 13`（10 个文件；精确清单见 §6）。

### 2.2 明确非目标

- 不接外部向量数据库、付费 Embedding API、外部知识源同步；仅做 SQLite 确定性检索（关键字/前缀/状态过滤）。
- 不注入执行器提示词、不重写仓库代码、不发布 Skill。
- 不跨越五人固定团队做多租户扩围；首切片仅项目级知识/Skill，全局继承与跨项目共享 `[需开发]`。
- 不新增角色枚举（`ACTOR_TYPES` 仍 5 值）；不改既有 87 个动作键语义与既有路由。
- 不做真实 Skill 执行沙箱、工具权限扩展；`Skill 不能扩展工具底层权限` 作为硬约束写入契约。
- 不写 `Plan/`、`control_plane/web`、`.github/workflows/`。

### 2.3 受影响模块

| 模块 | 变更性质 |
|---|---|
| `migrations/013_knowledge_skill_ledger.sql` | 新增（唯一迁移） |
| `control_plane/knowledge.py`（建议新增） | 知识/Skill/引用内核 |
| `control_plane/models.py` / `schemas.py` / `service.py` / `api.py` | 新增模型/请求/动作键/端点 |
| `tests/stage7_knowledge_skill/` | 新增测试包 |
| `migrations/001`–`012`、既有测试（除 §6 断言行） | **零改动** |

## 3. 继承约束与真实源码核对

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限 | `service.py:61-66`：`SUPREME=supreme_governor`、`DEVELOPER`、`TESTER`、`AGENT=agent_service`、`WORKER=worker_service`；`ACTOR_TYPES` 仅 5 值 | 新增 15 个别名动作键，不新增角色枚举 |
| 动作键 | `ACTION_ROLES` 现有 **87** 键（`[实测]`：脚本按括号深度解析，首键 `project.create`、末键 `audit.read`） | 新增键不得与既有重名；87 + 15 = 102 |
| 路由 | `control_plane/api.py` 现有路由中 `knowledge` / `skill` 零命中（`[实测]`） | 新增 `/knowledge/...` 与 `/skills/...` 无冲突 |
| 项目隔离 | `project_memberships` 与 `_member_or_404`；ST6 已验证路径级非成员 404 | 全部读/写端点先 `_require → _member_or_404 → _authorize` |
| 审计 | 真实表 `audit_events`，统一经 `LedgerService._audit` | 知识/Skill 动作写 `audit_events`，领域事件写 append-only 领域表 |
| 幂等 | `_idempotent`：缺键 422、同键异体 409 | 全部写端点强制幂等键 |
| 凭据 | `admission.SECRET_PATTERNS` 已用于 ST6 自由文本扫描 | 标题/摘要/正文/指令/变更理由/审批理由全部扫描，命中 422 |
| CAS | ST6 部门/roster/账号/策略 `version` CAS | 知识头/Skill 头 `version` CAS，`rowcount != 1 → 409 stale_version` |
| 迁移纪律 | 动态断言 + 硬编码断言行 | 仅新增 013；§6 精确同步 |

### 3.1 现状核对（基线 `b03bc70` 只读实测）

- `control_plane/service.py:61-66`：`ACTOR_TYPES` 仅 `{supreme_governor, developer, tester, agent_service, worker_service}`。
- `control_plane/service.py:68` 起 `ACTION_ROLES` 共 **87** 键；阶段 6 已追加 `org.*`、`account.pool.*`、`quota.policy.*`、`governance.*` 13 键。
- `control_plane/service.py` 审计统一 `_audit`；真实表 `audit_events`（`001:109-120` + `002` 增 `project_id`）。
- `control_plane/api.py` 路由前缀 `/api/v1`；`knowledge` / `skill` 路径零命中。
- `migrations/012_org_governance_ledger.sql` 为当前最后迁移；`migrations/001`–`012` 文件 SHA 以基线为准。
- 动态读取迁移的 4 个文件（`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`）不得硬编码修改；其余 10 个受影响文件见 §6。

### 3.2 CORE 映射说明

- 主 CORE-011 直接来自 Master §4/§5/§12。
- 支撑 CORE-003（项目隔离/权限）与 CORE-015（安全审计/脱敏）为**工程依赖映射**，复用既有能力，不扩展其范围；不新增 CORE。
- Agent 档案（Master 阶段 7 提到）本切片只保留 `created_by`/`owner` 引用，不新建 Agent 档案表；完整档案 `[需开发]`。

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| SQLite 文本/JSON/触发器/partial index | `[实测]`：012 已使用同能力 | 013 沿用 |
| `audit_events` 与 `_audit` 可复用 | `[实测]`：基线源码 | 领域事件另表，审计仍走 `audit_events` |
| 既有 282 项回执 | `[文档依据·未实测]`：ST6 检查点 | 编码后全量复跑并如实记录 |
| 未配置知识/Skill 项目零新增拒绝 | 契约要求 | 知识检索返回空列表，不阻断既有流程 |
| 内容哈希服务端计算 | 契约要求 | 客户端不可提交/覆盖 `content_sha256` |

## 5. 功能设计

### 5.1 `migrations/013_knowledge_skill_ledger.sql`

**可变治理表（2）**：

`knowledge_entries`：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `knowledge_key` | 项目内唯一稳定键（2–64 字符） |
| `title` / `summary` / `body` | 当前头版本展示字段；正文受长度上限约束 |
| `category` | `project_knowledge` / `engineering_standard` / `lesson` / `skill_note` |
| `visibility_scope` | 首切片固定 `project` |
| `status` | `draft` / `pending` / `approved` / `deprecated` / `revoked` |
| `current_version_no` | 当前版本号，`>= 1` |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, knowledge_key)
CHECK (category IN ('project_knowledge','engineering_standard','lesson','skill_note'))
CHECK (visibility_scope = 'project')
CHECK (status IN ('draft','pending','approved','deprecated','revoked'))
CHECK (current_version_no >= 1 AND version >= 1)
```

`skills`：

| 列 | 说明 |
|---|---|
| `id` / `project_id` | 主键 / 项目外键 |
| `skill_key` | 项目内唯一稳定键（2–64 字符） |
| `name` / `summary` | 展示字段 |
| `status` | `draft` / `pending` / `approved` / `active` / `rejected` / `deprecated` / `revoked` |
| `current_version_no` | 当前版本号，`>= 1` |
| `created_by` / `created_at` / `updated_at` / `version` | 创建与 CAS |

```text
UNIQUE (project_id, skill_key)
CHECK (status IN ('draft','pending','approved','active','rejected','deprecated','revoked'))
CHECK (current_version_no >= 1 AND version >= 1)
```

**append-only 证据表（5，共 10 个触发器）**：

1. `knowledge_entry_versions`：`id/project_id/entry_id/version_no/title/summary/body/content_sha256/change_reason/created_by/created_at`；`UNIQUE(entry_id, version_no)`；`CHECK content_sha256` 64 位小写十六进制、`version_no >= 1`。
2. `skill_versions`：`id/project_id/skill_id/version_no/instruction/risk_level/content_sha256/change_reason/created_by/created_at`；`UNIQUE(skill_id, version_no)`；`CHECK risk_level IN ('low','medium','high')`、`content_sha256` 64 位小写。
3. `skill_review_events`：`id/project_id/skill_id/skill_version_no/from_status/to_status/reviewer_id/reason/created_at`；`CHECK from_status != to_status`，状态集合与 `skills` 一致。
4. `knowledge_skill_refs`：`id/project_id/source_type/source_id/source_version_no/ref_type/ref_id/used_by/reason/created_at`；`CHECK source_type IN ('knowledge','skill')`、`ref_type IN ('task','bug_case','release','knowledge','skill')`；`UNIQUE(project_id, source_type, source_id, source_version_no, ref_type, ref_id)`。
5. `knowledge_skill_events`：`id/project_id/entity_type/entity_id/event_type/from_status/to_status/actor_id/reason/created_at`；`CHECK entity_type IN ('knowledge','skill')`；`from_status != to_status`。

- 5 张 append-only 表各 2 个 `BEFORE UPDATE` / `BEFORE DELETE` 触发器，`RAISE(ABORT)`。
- **内容哈希（精确规则）**：各字段分别 `strip()` 后以单个 `\n` 连接，按 UTF-8 计算 SHA-256——知识为 `title\nsummary\nbody`，Skill 为 `instruction`；均不含 `change_reason`。服务端计算并落库；请求模型 `extra="forbid"`，客户端提交 `content_sha256` 即被拒绝（422）。
- **防重复引用**：同一来源同一版本对同一对象只允许一条引用，重复 → `409 reference_exists`。
- 可变表 2 张不加 append-only 触发器，靠 `version` CAS 与 `status` CHECK 约束。

### 5.2 知识条目生命周期

```text
draft --submit--> pending --approve--> approved --deprecate--> deprecated
  |                  |                    |                         |
  +------------------+--------------------+-----------------------> revoked（终态）
pending --revoke--> revoked
draft --revoke--> revoked
deprecated --revoke--> revoked
revoked --任何--> 409 knowledge_entry_revoked
```

- 创建：初始 `draft`，同时写 `knowledge_entry_versions` 第 1 版（`version_no=1`），头表 `current_version_no=1`。
- 追加新版本：仅允许头表 `approved`/`deprecated`；同一事务写 `knowledge_entry_versions` 新行、更新头表展示字段（title/summary/body）与 `current_version_no = current_version_no + 1`、`version = version + 1`，并强制 `status = 'pending'`；`draft`/`pending` 追加 → 409 `knowledge_status_invalid`，`revoked` 追加 → 409 `knowledge_entry_revoked`；整笔回滚时版本行与事件均不写。
- 状态变更：`submit` 仅 `{SUPREME, AGENT}` 且 `/submit` 只接受 `outcome=submit`；`/review` 只接受 `outcome=approve|deprecate|revoke`，仅 `SUPREME`。所有改头表请求必须携带 `expected_version`，CAS 比对头表 `version`；同一条 `UPDATE` 执行 `version = version + 1`（追加新版本时同时 `current_version_no = current_version_no + 1`），`rowcount != 1` → 409 `stale_version` 并整笔回滚。
- 不允许的 outcome 在 `_idempotent` 之前返回 403，不写库、不消费幂等键。
- 非法转换 → `409 knowledge_status_invalid`；`revoked` 终态。
- 每次转换写 `knowledge_skill_events` + `audit_events`（`knowledge.entry.transitioned`）。

### 5.3 Skill 生命周期与防投毒

```text
draft --submit--> pending --review--> approved --activate--> active
  |                  |                  |                      |
  |                  +--reject--> rejected --resubmit--> pending
  |                                     |
  +-------------------------------------+--> deprecated --> revoked
approved --deprecate--> deprecated
active --deprecate--> deprecated
任何非 revoked --revoke--> revoked（终态）
```

- **未验证候选**（`draft`/`pending`/`rejected`）不得出现在 `active` 检索、不得被引用为正式 Skill；读取/检索必须回显 `status`。
- `submit` `{SUPREME, AGENT}` 且 `/submit` 只接受 `outcome=submit`（`rejected --resubmit--> pending` 复用该值）；`/review` 只接受 `outcome=approve|reject|activate|deprecate|revoke`，仅 `SUPREME`；不允许的 outcome 在 `_idempotent` 之前返回 403，不写库、不消费幂等键。
- 追加新版本：仅允许头表 `approved`/`active`/`rejected`；同一事务写 `skill_versions` 新行、更新头表展示字段与 `current_version_no = current_version_no + 1`、`version = version + 1`，并强制 `status = 'pending'`，绝不得留在 `approved`/`active`；`draft`/`pending` 追加 → 409 `skill_status_invalid`，`revoked` 追加 → 409 `skill_revoked`；整笔回滚时版本行与事件均不写。
- 发布（`activate`）仅 `SUPREME`，要求 `expected_version` CAS 成功、当前版本 `risk_level` 已记录且内容哈希有效；不执行任何真实技能运行。
- 非法转换 → `409 skill_status_invalid`；`revoked` 终态。
- 每次转换写 `skill_review_events` + `knowledge_skill_events` + `audit_events`（`skill.transitioned`）。

### 5.4 检索与复用引用

- `GET /knowledge/search`：按 `q`（标题/摘要/正文 `LIKE`）、`category`、`status`、`limit/offset` 确定性检索；默认仅返回 `approved`/`deprecated` 的知识，`draft`/`pending` 需显式 `status` 且仅项目成员可见。
- `GET /skills`：默认仅 `approved`/`active`/`deprecated`；`active` 为正式可用，`draft`/`pending`/`rejected` 必须显式过滤。
- 引用：`POST /knowledge/references` 记录 `source_type/source_id/source_version_no/ref_type/ref_id`；`source_type=skill` 时来源必须为 `active`（否则 `409 skill_not_active`）；`source_type=knowledge` 时来源必须为 `approved`/`deprecated`（否则 `409 knowledge_not_approved`）。
- 引用对既有 `tasks`/`bug_cases`/`release_builds` 以及知识/Skill 仅只读存在性校验，**零写入**；同一项目内对象不存在与跨项目引用一律 `404 not_found`。
- 凭据扫描：标题、摘要、正文、指令、`name`、变更理由、审批理由、引用 `reason` 全部经 `admission.SECRET_PATTERNS`；在写入前、幂等检查后执行，命中 `422 credential_material_detected`，不落库、不回显，审计只记字段名。
- 引用账本 append-only；列表按 `created_at` 升序分页。

### 5.5 API 端点与动作键

| # | 方法/路径 | 动作键 | 幂等 |
|---|---|---|---|
| 1 | `POST /projects/{project_id}/knowledge/entries` | `knowledge.entry.create` | 必须 |
| 2 | `GET /projects/{project_id}/knowledge/entries` | `knowledge.entry.read` | 否 |
| 3 | `GET /projects/{project_id}/knowledge/entries/{entry_id}` | `knowledge.entry.read` | 否 |
| 4 | `POST /projects/{project_id}/knowledge/entries/{entry_id}/versions` | `knowledge.entry.version.create` | 必须 |
| 5 | `POST /projects/{project_id}/knowledge/entries/{entry_id}/submit` | `knowledge.entry.submit` | 必须 |
| 6 | `POST /projects/{project_id}/knowledge/entries/{entry_id}/review` | `knowledge.entry.review` | 必须 |
| 7 | `GET /projects/{project_id}/knowledge/search` | `knowledge.search` | 否 |
| 8 | `POST /projects/{project_id}/knowledge/references` | `knowledge.ref.record` | 必须 |
| 9 | `GET /projects/{project_id}/knowledge/references` | `knowledge.ref.read` | 否 |
| 10 | `GET /projects/{project_id}/knowledge/events` | `knowledge.events.read` | 否 |
| 11 | `POST /projects/{project_id}/skills` | `skill.create` | 必须 |
| 12 | `GET /projects/{project_id}/skills` | `skill.read` | 否 |
| 13 | `GET /projects/{project_id}/skills/events` | `skill.events.read` | 否 |
| 14 | `GET /projects/{project_id}/skills/{skill_id}` | `skill.read` | 否 |
| 15 | `POST /projects/{project_id}/skills/{skill_id}/versions` | `skill.version.create` | 必须 |
| 16 | `POST /projects/{project_id}/skills/{skill_id}/submit` | `skill.submit` | 必须 |
| 17 | `POST /projects/{project_id}/skills/{skill_id}/review` | `skill.review` | 必须 |

- **注册顺序硬约束**：静态路径 `GET /projects/{project_id}/skills/events` 必须先于参数路径 `GET /projects/{project_id}/skills/{skill_id}` 注册，否则会被 `{skill_id}` 吞掉；路由用例 SK-05 验证静态路径返回事件列表而非 `404`。
- 17 条路由中 `knowledge.entry.read` 与 `skill.read` 各对应 2 条路径（列表与单条），故动作键数为 15。

动作键权限：

```text
knowledge.entry.create      {SUPREME, AGENT}
knowledge.entry.read        {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
knowledge.entry.version.create {SUPREME, AGENT}
knowledge.entry.submit      {SUPREME, AGENT}
knowledge.entry.review      {SUPREME}
knowledge.search            {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
knowledge.ref.record        {SUPREME, DEVELOPER, TESTER, AGENT}
knowledge.ref.read          {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
knowledge.events.read       {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
skill.create                {SUPREME, AGENT}
skill.read                  {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
skill.version.create        {SUPREME, AGENT}
skill.submit                {SUPREME, AGENT}
skill.review                {SUPREME}
skill.events.read           {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
```

- 共 **15** 个新动作键，87 + 15 = 102；不新增 `ACTOR_TYPES`。
- 写端顺序：`404（项目/子资源/跨项目非成员）→ 403（含 governor 独占在幂等前）→ 幂等回放（缺键 422）→ 凭据/业务 422 → 业务 409`；写锁在鉴权之后，持锁后不调用 `_deny`/`_record_rejection`。
- 读端点同样先 `_member_or_404`，跨项目非成员 `404 not_found`（`supreme_governor` 除外）。

### 5.6 请求模型

全部 `model_config = ConfigDict(extra="forbid")`：

- `KnowledgeEntryCreate`：`knowledge_key`（2–64）、`title`（1–200）、`summary`（<=2000）、`body`（<=20000）、`category`（四类）。
- `KnowledgeEntryVersionCreate`：`title`/`summary`/`body`、`change_reason`（>=8）、`expected_version`（>=1）。
- `KnowledgeSubmit`：`outcome` 固定 `submit`、`expected_version`（>=1）。
- `KnowledgeReview`：`outcome`（`approve|deprecate|revoke`）、`reason`（`revoke` 必填且 >=8）、`expected_version`（>=1）。
- `KnowledgeSearchQuery`：`q?`、`category?`、`status?`、`limit`（1–100）、`offset`（>=0）。
- `KnowledgeRefCreate`：`source_type`、`source_id`、`source_version_no`、`ref_type`、`ref_id`、`reason?`。
- `SkillCreate`：`skill_key`、`name`（1–200）、`summary`（<=2000）、`instruction`（<=20000）、`risk_level`（low/medium/high）。
- `SkillVersionCreate`：`instruction`、`risk_level`、`change_reason`（>=8）、`expected_version`（>=1）。
- `SkillSubmit`：`outcome` 固定 `submit`、`expected_version`（>=1）。
- `SkillReview`：`outcome`（`approve|reject|activate|deprecate|revoke`）、`reason`（`reject|revoke` 必填且 >=8）、`expected_version`（>=1）。

- **模型拆分硬约束**：`/submit` 与 `/review` 不得共用含审批动作的 outcome 枚举；`/submit` 仅 `submit`，`/review` 不接受 `submit`；所有改头表请求（`version create`、`submit`、`review`）必须包含 `expected_version`。

### 5.7 新增错误码

| 错误码 | HTTP | 场景 |
|---|---|---|
| `knowledge_key_exists` | 409 | 项目内知识键重复 |
| `skill_key_exists` | 409 | 项目内 Skill 键重复 |
| `knowledge_status_invalid` | 409 | 知识非法状态转换 |
| `knowledge_entry_revoked` | 409 | 已吊销知识再操作 |
| `skill_status_invalid` | 409 | Skill 非法状态转换 |
| `skill_revoked` | 409 | 已吊销 Skill 再操作 |
| `skill_not_active` | 409 | 引用非 active Skill |
| `knowledge_not_approved` | 409 | 引用未批准知识 |
| `reference_exists` | 409 | 同来源同版本同对象重复引用 |
| `credential_material_detected` | 422 | 自由文本命中凭据模式 |
| `validation_error` | 422 | 缺幂等键以外的请求体/理由长度非法 |
| `stale_version` | 409 | 头表 CAS 失败 |
| `idempotency_conflict` / `idempotency_key_required` | 409 / 422 | 既有语义 |
| `not_found` / `forbidden` | 404 / 403 | 既有语义 |

## 6. 既有迁移断言逐行清单（基线 `b03bc70`，`12 → 13`）

**同步口径**：完整列表保留 `001`–`012` 并在末尾追加 `013_knowledge_skill_ledger`；`migrations == 13`；`schema_version == "013_knowledge_skill_ledger"`；`009`/`010`/`011`/`012` 字面量全部保留。行号以基线为准；插入新行后同文件后续行号顺延。

| 文件 | 修改 | 新增 |
|---|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | :11 `== 12`→13；:12 schema→013；:14 `stems[-1]`→013；:52 `"== 12"`→13 | :54 后 `assert "012_org_governance_ledger" in text, path` |
| `tests/stage5_release_rollback/test_migrations.py` | :10 `== 12`→13；:11 schema→013；:39 `[:11]`→`[:12]`；:40 `len(files) == 11`→12；:62 `"== 12"`→13；:70 `"== 12"`→13；:47 函数名→`track_013_and_keep_009_010_011_012`（另 1 行） | :44 后 013 checksums；:59 后 013 in text；:67 后 stage4 013 |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | :10 `== 12`→13；:11 schema→013；:35 `[:11]`→`[:12]`；:36 `len(files) == 11`→12；:39 集合追加 013；:60 `"== 12"`→13；:66 `"== 12"`→13 | :58 后 012 in text；:59 后 013 in text；:65 后 stage4 012；:65 后 stage4 013 |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | :27 `== 12`→13；:28 schema→013；:313 `== 12`→13 | :25 后 013 |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | :31 `== 12`→13；:32 schema→013 | :29 后 013 |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | :430 `== 12`→13；:431 schema→013 | :434 后 012 version 查询 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | :131 `== 12`→13；:147 schema→013 | :145 后 013 |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | :424 `== 12`→13；:425 schema→013 | :422 后 013 |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | :849 `== 12`→13；:850 schema→013 | :847 后 013 |
| `tests/stage6_org_governance/test_migrations.py` | :25 `== 12`→13；:26 schema→013；:38 `[:11]`→`[:12]`；:39 `len(files) == 11`→12；:63 `"== 12"`→13；:45 函数名→`track_013`（另 1 行） | targets 追加 `tests/stage6_org_governance/test_migrations.py` 自身；:42 后 013 checksums；:62 后 013 in text |

**统计口径**：10 个文件 **35 处修改 + 17 处新增 = 52 行迁移断言**，另 2 行函数名修改（release、stage6）。逐文件相加：修改 4+6+7+3+2+2+2+2+2+5 = 35；新增 1+3+4+1+1+1+1+1+1+3 = 17。

**保留字面量**：`009_multimodule_ci_merge_tier`、`010_bug_lifecycle_ledger`、`011_release_rollback_ledger`、`012_org_governance_ledger` 全部保留。

**动态读取、不得修改的 4 个文件**：`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`。

**关键连锁**：`stage5_release_rollback/test_migrations.py`、`stage5_bug_lifecycle/test_bug_migrations.py` 与 `stage6_org_governance/test_migrations.py` 会反向断言其他文件文本含 `== 12` 与 `012_org_governance_ledger`；全部改为 `== 13` 后，这些断言本身必须同步改为 `== 13`，并新增 013 字面量断言，否则自检失败。

## 7. 验收标准

### 7.1 正常链路

- [ ] KN-01：创建知识条目（`draft`）与第 1 版，`current_version_no=1`，内容哈希服务端计算。
- [ ] KN-02：从 `approved`/`deprecated` 追加第 2 版，`expected_version` CAS 成功，版本表追加，头表展示字段与 `current_version_no` 递增且 `status=pending`，旧版本不可改删；`pending` 不进入默认检索、不可引用。
- [ ] KN-03：`draft → pending → approved`；`approved → deprecated`；事件与审计齐全。
- [ ] KN-04：知识检索按标题/摘要/正文、分类、状态过滤；默认不返回未批准候选。
- [ ] SK-01：创建 Skill（`draft`）与第 1 版，`risk_level` 合法。
- [ ] SK-02：`draft → pending → approved → active` 全链；`active` 才可被引用。
- [ ] SK-03：`pending → rejected → pending` 返工；非法转换 409。
- [ ] SK-04：Skill 检索默认仅返回 `approved/active/deprecated`，候选需显式过滤。
- [ ] SK-05：`GET /skills/events` 注册在 `GET /skills/{skill_id}` 之前，事件路径不被参数路由吞掉。
- [ ] SK-06：从 `approved`/`active`/`rejected` 追加 Skill 版本，落 `pending`，绝不留在 `approved`/`active`；默认检索不含新正文。
- [ ] REF-01：记录知识/Skill 对 Task/Bug/Release 的引用，零写入既有业务表。
- [ ] REF-02：同来源同版本同对象重复引用 409；列表按时间升序。
- [ ] EVT-01：知识与 Skill 事件表 append-only，按实体过滤。
- [ ] PERM-01：governor 独占审批/发布/废弃/吊销；agent 可创建/提交；其余只读。

### 7.2 负向与迁移

- [ ] NEG-KS-01：跨项目知识/Skill/引用/事件路径 → 404 `not_found`（governor 除外）。
- [ ] NEG-KS-02：developer/tester/worker 执行创建/审批/发布 → 403。
- [ ] NEG-KS-03：403 在幂等回放之前判定。
- [ ] NEG-KS-04：缺幂等键 422；同键异体 409。
- [ ] NEG-KS-05：知识/Skill 键重复 409。
- [ ] NEG-KS-06：非法状态转换 409；`revoked` 再操作 409。
- [ ] NEG-KS-07：引用非 `active` Skill → 409 `skill_not_active`；引用未批准知识 → 409 `knowledge_not_approved`。
- [ ] NEG-KS-08：标题/摘要/正文/指令/`name`/变更理由/审批理由/引用 `reason` 含凭据模式 → 422 `credential_material_detected`，不落库、不回显。
- [ ] NEG-KS-09：头表 `expected_version` CAS（比对头表 `version`）失败 → 409 `stale_version`，版本行与事件均不写；内容版本表 UPDATE/DELETE 触发 ABORT。
- [ ] NEG-KS-10：未验证候选不得出现在默认检索；显式 `status` 过滤仍回显候选状态。
- [ ] NEG-KS-11：引用同一项目内不存在的 Task/Bug/Release/知识/Skill，或跨项目引用 → 404 `not_found`；零写入既有表。
- [ ] NEG-KS-12：`revoke`/`reject` 理由 <8 字符 → 422，事件表与头表未变。
- [ ] NEG-KS-13：`/submit` 传入 `approve`/`activate`/`deprecate`/`revoke`，或 `/review` 传入 `submit` → 403 `forbidden`，在幂等前判定，不写库、不消费幂等键。
- [ ] MIG-KS-01：013 在临时 SQLite 应用；7 表与 10 个触发器存在；`migrations=13`、schema 013。
- [ ] MIG-KS-02：`001`–`012` 文件 SHA 与 checksum 零变化。
- [ ] MIG-KS-03：§6 的 35 改 + 17 新增 + 2 函数名全部同步；4 个动态文件未改。
- [ ] REG-KS-01：既有 282 项零退化。

## 8. 风险与未决

| 风险 / 未决 | 影响 | 责任方 | 处理 |
|---|---|---|---|
| 知识/Skill 候选与正式混用 | 未验证内容被当正式规则 | 哦鲸鲸 | 默认检索仅正式状态；显式 status 才可见候选；NEG-KS-10 覆盖 |
| 自由文本误带凭据 | 安全合规事故 | 哦鲸鲸 | 标题/摘要/正文/指令/`name`/变更理由/审批理由/引用 `reason` 全部 `SECRET_PATTERNS` 扫描，命中 422 且不落库 |
| 版本表被篡改 | 知识/Skill 来源不可信 | 哦鲸鲸 | 5 张 append-only 表 10 触发器 + 服务端内容哈希；追加版本强制落 `pending` |
| 头表并发更新 | 版本号错乱 | 哦鲸鲸 | `expected_version` 比对头表 `version` CAS，失败整笔回滚，NEG-KS-09 覆盖 |
| 引用账本写入既有业务表 | 破坏既有账本 | 哦鲸鲸 | 只读存在性校验，零写入；同项目不存在与跨项目统一 404 |
| 迁移断言连锁遗漏 | 既有回归失败 | 哦鲸鲸 | §6 逐行清单，编码后全量回执 |
| 全局知识/向量检索 | 首切片不覆盖 | 所有者/规划 | `[需开发]`，不冒充已实现 |

## 9. 交付记录

| 项目 | 内容 |
|---|---|
| 代码 / 文档 / 构建 | 本批仅两份文档（ST7-S1-01）；代码/迁移/测试 ST7-S1-02 起 |
| 测试与结果 | 本批未跑 pytest；仅 `verify_stage0` / `diff --check` |
| 合并 / SHA | 无（未提交、未推送） |
| 未完成项 | 013 迁移、内核、17 端点、测试套件、Grok 复核与产品刑部验收 |
| 阻塞原因 | 待 ST7-S1-01 契约准入 |

## 10. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：Master 阶段 7 / CORE-011 原文、013 七表与 10 触发器、知识与 Skill 版本化状态机、引用账本、动作键/17 端点、迁移断言 35 改 + 17 新增清单与诚实边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 6 项硬性意见返工：① 动作键 15 个（87 → 102）；② `/skills/events` 静态路由先于 `{skill_id}` 注册；③ `/submit` 与 `/review` 拆分 outcome 模型，越权 outcome 幂等前 403；④ 追加版本同事务落 `pending`，不得留在 `approved`/`active`；⑤ 所有改头表请求 `expected_version` CAS 比对 `version`，精确内容哈希规则；⑥ 凭据扫描补 `name`/引用 `reason`，同项目不存在与跨项目统一 404 | 待二次准入；不改变现有实现 |

## 11. 准入检查（编码前）

- [x] 能追溯到 CORE-011 与阶段 7 退出条件
- [x] Master PRD 版本正确（V1.0，2026-11-20）
- [x] 权限、项目隔离、账本不可变、凭据零明文已确认
- [x] 非目标明确（不做向量库/付费 Embedding/自动注入/自动改写/多租户）
- [x] 正常、失败、越权、跨项目、迁移兼容均有可执行验收
- [ ] Grok 对契约与 §6 行号复核确认

## 12. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 v0.2 二次评审 | — |
| 治理批准（如需要） | 所有者 | Skill 发布/废弃责任与全局知识边界保留 | — |
