# 阶段 7 S1 任务计划：礼部知识记忆与可复用 Skill 经验沉淀账本

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 计划版本 | v0.2（按 Grok 6 项硬性意见返工；待二次准入） |
| 日期 | 2026-11-24 |
| 关联子 PRD | [ST7-S1 子 PRD](stage7-s1-knowledge-skill-ledger-sub-prd.md) |
| CORE ID | CORE-011（主）；CORE-003 / CORE-015（工程支撑，复用既有权限与审计） |
| 基线 | 本地 `feat/stage6-s1-org-governance-ledger` `b03bc7066ca9f89e50913aa603f70af0e37ce837`（未合入 `main`）；分支 `feat/stage7-s1-knowledge-skill-ledger` |
| 当前人类主责 | 哈基米（代理总管） |
| 执行 Agent | 哦鲸鲸（日常开发） |
| 状态 | 仅 ST7-S1-01 完成；ST7-S1-02～08 待契约准入 |

> **v0.2 返工说明**：与子 PRD v0.2 同步：① 动作键 15 个（87 → 102），17 条路由；② `/skills/events` 静态路由先于 `/skills/{skill_id}` 注册并加用例；③ `/submit` 与 `/review` 拆分 outcome 模型，越权 outcome 幂等前 403；④ 追加版本同事务落 `pending`，不得留在 `approved`/`active`；⑤ 所有改头表请求 `expected_version` CAS 比对头表 `version`，精确内容哈希规则；⑥ 凭据扫描补 `name`/引用 `reason`，同项目不存在与跨项目统一 404。

## 1. 目标

在既有控制面上新增可独立验证的项目知识与可复用 Skill 账本：知识条目版本化与确定性检索、Skill 候选/验证/发布/继承生命周期、复用引用账本与 append-only 事件；正式与候选严格区分，审批由 `supreme_governor` 独占，全程零付费 Embedding、零外部向量库、零明文凭据。

## 2. 任务拆解

| 任务 | 范围 | 主要交付物 | 依赖 | 验收 |
|---|---|---|---|---|
| ST7-S1-01 | 契约起草（本批） | 本计划 + 子 PRD | 基线 `b03bc70` | `verify_stage0` + `diff --check` 通过；Grok 评审 |
| ST7-S1-02 | 迁移与模型 | `migrations/013_knowledge_skill_ledger.sql`；`models.py` 新增 7 模型；§4 断言同步 | 01 | MIG-KS-01/02/03 全绿；`001`–`012` 零改动 |
| ST7-S1-03 | 知识条目内核 | 知识创建/版本/状态机/CAS/内容哈希/审计 | 02 | KN-01/02/03；NEG-KS-05/06/12 |
| ST7-S1-04 | Skill 内核 | Skill 创建/版本/评审/发布/废弃/吊销状态机 | 02 | SK-01/02/03；NEG-KS-05/06 |
| ST7-S1-05 | 检索、引用与事件 | 确定性检索、引用账本、事件表、只读既有对象校验 | 03/04 | KN-04/SK-04/REF-01/02/EVT-01；NEG-KS-07/10/11 |
| ST7-S1-06 | 服务/schema/API 接线 | 10 请求模型、`service.py` 委托、`api.py` 17 端点、15 动作键 | 03–05 | PERM-01；NEG-KS-01~04/08/09/13；SK-05 |
| ST7-S1-07 | 测试套件 | `tests/stage7_knowledge_skill/` 5 文件 | 06 | KN/SK/NEG/MIG/REG 全绿 |
| ST7-S1-08 | 静态检查与复核准备 | 点名检查集、全量回归材料、Grok 只读证据 | 07 | REG-KS-01；既有 282 项零退化 |

## 3. 任务详情

### 3.1 ST7-S1-02 迁移与模型

- 唯一新增 `migrations/013_knowledge_skill_ledger.sql`：`knowledge_entries`、`knowledge_entry_versions`、`skills`、`skill_versions`、`skill_review_events`、`knowledge_skill_refs`、`knowledge_skill_events` 七表；5 张 append-only 表各 2 个 `BEFORE UPDATE/DELETE` 触发器（共 10）；头表 `version` CAS 与唯一约束。
- `models.py` 新增 7 个 SQLAlchemy 模型，命名与列映射遵循 012 风格（`Mapped[...]` + `mapped_column`）。
- 同步 §4 迁移断言清单；新增 `tests/stage7_knowledge_skill/test_migrations.py`。
- 自检：`health["migrations"] == 13`、`schema_version == "013_knowledge_skill_ledger"`、`001`–`012` checksum 零变化。

### 3.2 ST7-S1-03 知识条目

- 创建：`knowledge_key` 项目内唯一；初始 `draft`；同事务写第 1 版；内容哈希服务端计算。
- 追加版本：仅允许 `approved`/`deprecated`；同一事务写版本行、更新头表展示字段与 `current_version_no + 1`、`version + 1`，并强制 `status = pending`；`draft`/`pending` → 409，`revoked` → 409；`expected_version` CAS 失败整笔回滚，版本行与事件均不写。
- 状态机：`draft → pending → approved → deprecated`；任何非 `revoked` 可 `revoke`；`revoked` 终态；`/submit` 仅 `submit`，`/review` 仅 `approve|deprecate|revoke`。
- 权限：创建/版本/提交 `{SUPREME, AGENT}`；审批/废弃/吊销 `{SUPREME}`；读全角色。
- 事件：`knowledge_skill_events` + `audit_events`（`knowledge.entry.transitioned`）。

### 3.3 ST7-S1-04 Skill

- 创建：`skill_key` 项目内唯一；初始 `draft`；第 1 版含 `instruction`、`risk_level`、内容哈希。
- 状态机：`draft → pending → approved → active`；`pending → rejected → pending` 返工；`approved/active → deprecated`；任何非 `revoked` 可 `revoke`；`revoked` 终态；`/submit` 仅 `submit`，`/review` 仅 `approve|reject|activate|deprecate|revoke`，越权 outcome 幂等前 403。
- 追加版本：仅允许 `approved`/`active`/`rejected`；同事务写版本行、更新头表展示字段与 `current_version_no + 1`、`version + 1`，强制 `status = pending`，不得留在 `approved`/`active`；`draft`/`pending` → 409，`revoked` → 409；CAS 失败整笔回滚。
- 发布（`activate`）仅 `SUPREME`；未验证候选不得出现在默认检索或被引用。
- 事件：`skill_review_events` + `knowledge_skill_events` + `audit_events`（`skill.transitioned`）。

### 3.4 ST7-S1-05 检索、引用与事件

- 检索：`LIKE` + `category/status` + 分页；默认仅正式状态；候选需显式 `status`。
- 引用：`source_type=skill` 必须 `active`；`source_type=knowledge` 必须 `approved/deprecated`；对 `tasks`/`bug_cases`/`release_builds` 以及知识/Skill 只读存在性校验，零写入；同一项目不存在与跨项目统一 404。
- 凭据扫描：标题、摘要、正文、指令、`name`、变更理由、审批理由、引用 `reason` 全部经 `SECRET_PATTERNS`；写入前、幂等检查后执行；命中 422，不落库不回显，审计只记字段名。
- 引用唯一键：`(project_id, source_type, source_id, source_version_no, ref_type, ref_id)`；重复 409。
- 事件列表按实体过滤、时间升序；append-only。

### 3.5 ST7-S1-06 接线

- `schemas.py`：10 个请求模型，全部 `extra="forbid"`；`/submit` 与 `/review` 模型分离，均含 `expected_version`。
- `service.py`：17 个委托方法（延后导入 `knowledge`）。
- `api.py`：17 条路由，前缀 `/api/v1`；`GET /skills/events` 必须先于 `GET /skills/{skill_id}` 注册；`Idempotency-Key` 由既有 Header 依赖读取。
- `ACTION_ROLES`：仅追加 15 个新键（87 → 102），不改既有键值；不新增 `ACTOR_TYPES`。
- 写端顺序：`_require → _member_or_404 → _authorize → 越权 outcome 403 → _idempotent → 凭据/业务 422 → expected_version CAS → 409`；持锁后不调用 `_deny`/`_record_rejection`。

### 3.6 ST7-S1-07 测试与 ST7-S1-08 复核

- 新增 `tests/stage7_knowledge_skill/`：`__init__.py`、`conftest.py`、`helpers.py`（不以 `test*` 命名）、`test_knowledge_skill.py`、`test_migrations.py`。
- 夹具复用 `tests.stage1.test_ledger.setup_team` 与 `tests.stage4_multimodule_ci.helpers.post/patch`；临时 SQLite 用 `tempfile`，不写仓库。
- 覆盖 §5 全部 KN/SK/REF/EVT/PERM/NEG-KS/MIG-KS/REG-KS。
- 静态检查：`python -B -m py_compile`（全部改动/新增 `.py`）、`python -B -m ruff check --no-cache`（`control_plane`、新套件、§4 所列既有测试）、`python -B scripts/stage1_checks.py`、`python -B scripts/verify_stage0.py`、`python -B -m unittest discover -s tests -q`、`git --no-optional-locks diff --check`。
- 全量 pytest 由哈基米侧统一执行；本方不擅自加跑。

## 4. 迁移断言精确清单（基线 `b03bc70`，`12 → 13`）

> 与子 PRD §6 同一口径；行号以基线为准，插入后顺延。

| 文件 | 修改行 | 新增行 |
|---|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | :11 `==13`、:12 schema 013、:14 `stems[-1]` 013、:52 `"==13"` | :54 后 012 in text |
| `tests/stage5_release_rollback/test_migrations.py` | :10 `==13`、:11 schema 013、:39 `[:12]`、:40 `==12`、:62 `"==13"`、:70 `"==13"`、:47 函数名 | :44 后 013 checksums、:59 后 013 in text、:67 后 stage4 013 |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | :10 `==13`、:11 schema 013、:35 `[:12]`、:36 `==12`、:39 集合追加 013、:60 `"==13"`、:66 `"==13"` | :58 后 012 in text、:59 后 013 in text、:65 后 stage4 012、:65 后 stage4 013 |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | :27 `==13`、:28 schema 013、:313 `==13` | :25 后 013 |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | :31 `==13`、:32 schema 013 | :29 后 013 |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | :430 `==13`、:431 schema 013 | :434 后 012 version 查询 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | :131 `==13`、:147 schema 013 | :145 后 013 |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | :424 `==13`、:425 schema 013 | :422 后 013 |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | :849 `==13`、:850 schema 013 | :847 后 013 |
| `tests/stage6_org_governance/test_migrations.py` | :25 `==13`、:26 schema 013、:38 `[:12]`、:39 `==12`、:63 `"==13"`、:45 函数名 | targets 追加自身；:42 后 013 checksums；:62 后 013 in text |

**合计**：35 行修改 + 17 行新增（52 行断言行）+ 2 行函数名。

**保留字面量**：`009_multimodule_ci_merge_tier`、`010_bug_lifecycle_ledger`、`011_release_rollback_ledger`、`012_org_governance_ledger` 全部保留。

**动态文件（不改）**：`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`。

**连锁自检**：release/bug/stage6 三个 `test_migrations` 会反向断言其他文件含 `== 12` 与 012 字面量；改为 13 后必须同步这些断言并新增 013 断言。

## 5. 测试设计

| 编号 | 场景 | 断言要点 |
|---|---|---|
| KN-01 | 知识创建 | 初始 draft、第 1 版、内容哈希、键唯一 |
| KN-02 | 知识新版本 | 从 approved/deprecated 追加；CAS 递增；`status=pending`；旧版本不可改删 |
| KN-03 | 知识状态机 | draft→pending→approved→deprecated；事件/审计 |
| KN-04 | 知识检索 | 标题/摘要/正文、分类、状态、分页；默认仅正式 |
| SK-01 | Skill 创建 | 初始 draft、第 1 版、risk_level、哈希 |
| SK-02 | Skill 发布链 | draft→pending→approved→active |
| SK-03 | Skill 返工 | pending→rejected→pending；非法转换 409 |
| SK-04 | Skill 检索 | 默认仅 approved/active/deprecated |
| SK-05 | 路由顺序 | `/skills/events` 不被 `/skills/{skill_id}` 吞掉 |
| SK-06 | Skill 追加版本 | 从 approved/active/rejected 追加后落 pending，默认检索不含新正文 |
| REF-01 | 引用记录 | 知识/Skill 对 Task/Bug/Release，零写业务表 |
| REF-02 | 引用唯一 | 重复 409；列表升序 |
| EVT-01 | 事件账本 | append-only、按实体过滤 |
| PERM-01 | 权限 | governor 独占审批/发布/废弃/吊销；agent 创建/提交 |
| NEG-KS-01 | 跨项目路径 | 404 not_found |
| NEG-KS-02 | 越权 | developer/tester/worker 写 → 403 |
| NEG-KS-03 | 403 顺序 | 同键回放仍先 403 |
| NEG-KS-04 | 幂等 | 缺键 422；同键异体 409 |
| NEG-KS-05 | 键重复 | knowledge_key / skill_key 409 |
| NEG-KS-06 | 状态机 | 非法转换/终态 409 |
| NEG-KS-07 | 引用状态 | skill_not_active / knowledge_not_approved |
| NEG-KS-08 | 凭据 | 标题/摘要/正文/指令/name/理由/引用 reason → 422，不落库不回显 |
| NEG-KS-09 | CAS/append-only | stale_version；版本行与事件不写；触发器 ABORT |
| NEG-KS-10 | 候选隔离 | 默认检索不含候选；显式 status 回显 |
| NEG-KS-11 | 引用不存在 | 同项目不存在或跨项目 → 404；零写既有表 |
| NEG-KS-12 | 理由长度 | revoke/reject <8 → 422，表未变 |
| NEG-KS-13 | outcome 越权 | submit 传审批动作或 review 传 submit → 403，幂等前判定 |
| MIG-KS-01 | 013 结构 | 7 表/10 触发器；migrations=13；schema 013 |
| MIG-KS-02 | 既有迁移不变 | 001–012 checksum 零变化 |
| MIG-KS-03 | 断言同步 | 35 改 + 17 新增 + 2 函数名；4 动态文件未改 |
| REG-KS-01 | 零退化 | 既有 282 项全绿（哈基米侧全量） |

## 6. 证据与命令

编码阶段（ST7-S1-02 起）逐步记录：

```text
python -B -m py_compile <全部改动/新增 .py>
python -B -m ruff check --no-cache control_plane tests/stage7_knowledge_skill
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git --no-optional-locks diff --check
```

- 每步回报退出码、关键输出与 `git status --short`。
- pytest 全量由哈基米侧统一执行；本方只在被点名时运行指定套件。
- 证据标签：转写回执 `[文档依据·未实测]`；向量检索/外部知识源/真实 Skill 执行 `[需开发]`/`[待验证]`。

## 7. 依赖顺序与风险

- 顺序：01 → 02 →（03、04 可并行）→ 05 → 06 → 07 → 08。
- 风险：候选与正式混用、越权 outcome、静态路由遮蔽、追加版本污染、自由文本凭据、版本表篡改、头表并发、引用写既有表、迁移断言连锁遗漏。缓解见子 PRD §8。
- 准入前置：Grok 对子 PRD 与 §4 清单复核通过后才可进入 ST7-S1-02。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：ST7-S1-01～08 拆解、013 七表/10 触发器、知识/Skill 状态机、引用账本、动作键/17 端点、迁移断言 35 改 + 17 新增清单、测试设计 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 6 项硬性意见返工：① 15 动作键（87 → 102）；② `/skills/events` 先于 `{skill_id}` 注册；③ submit/review 拆分 outcome，越权 403；④ 追加版本落 pending；⑤ expected_version CAS + 精确内容哈希；⑥ 凭据补 name/引用 reason、同项目不存在 404 | 待二次准入；不改变现有实现 |
