# 阶段 4 S1 任务计划：多模块 CI、刑部多层审查与合并分级

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage3-s3-worker-pool-queue` `1560f2aef88af019e2fd3a4a93565270d7561374`；分支 `feat/stage4-s1-multimodule-ci-merge-tier` |
| 关联子 PRD | [stage4-s1-multimodule-ci-merge-tier-sub-prd.md](stage4-s1-multimodule-ci-merge-tier-sub-prd.md) |
| 关联 CORE | CORE-007（主）；CORE-008 / 001 / 003 / 015（支撑） |
| 当前阶段 | ST4-S1-01 编码前契约（**本批只出两份文档**） |
| 治理口径 | 哈基米代理总管唯一指令口径；Grok 只读复核；工程 PR 在产品刑部验收前不合并 |

## 1. 目标与完成定义

**本阶段（ST4-S1-01）完成定义**：

- 两份文档落盘，覆盖 009 五表（含交付快照）、规则推导、CI 台账、多层审查、M1–M3 门禁与 M3 审批、动作键、18 行断言清单与零破坏；
- 未修改业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`diff --check`、行尾/CRLF 通过；
- Grok 契约准入评审通过后进入 S4-02。

**整切片完成定义（后续任务合计）**：

- 009 迁移落地，`001`–`008` 校验和不变；6 文件 18 行断言同步；
- 规则/快照/CI/层/审批五类账本可用；门禁汇总原因；M3 审批换 head 失效；防降级与 M3 防绕过生效；
- 未注册规则项目既有行为逐字不变；既有 169 项零退化；
- `tests/stage4_multimodule_ci` 全绿；`ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`diff --check` 全绿；
- Grok 独立工程复核通过；未合入 `main`、未产品刑部验收。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST4-S1-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST4-S1-02 ~ S4-07 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST4-S1-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/测试/迁移 |
| ST4-S1-02 | 009 迁移与断言同步 | `migrations/009_multimodule_ci_merge_tier.sql`（规则/快照/CI/层/审批五表）；5 个模型；6 文件 18 行断言 8→9 | 不改 `001`–`008`；不改动态计算文件；不改业务断言；不重建 004/006 |
| ST4-S1-03 | 规则/快照/CI/层/审批内核 | 规则 CRUD；`create_delivery` 同事务冻结快照；CI 台账（终态须新幂等键）；层结果 + `functional` 派生（快照非空时用同一扩展身份集，冲突 403 且 `acceptance_reviews`/`functional` 行整笔不落库）+ 当前 review 聚合；隔离并入交付提交人；M3 审批 | 不重建 004；不新增角色；路径段边界匹配；层唯一键 `(review_id, layer, reviewer_actor_id)` |
| ST4-S1-04 | 门禁与合并扩展 | `merge-gate-check` 统一原因码并登记 `REASON_MESSAGES`；`create_merge` 在 `evaluate_merge_gate` 后、`_idempotent` 前插入检查；effective tier 自动提升；effective=M3 强制 governor；兼容 006 CHECK | 既有 422/403/404/409 与 `m3_approval_ref` 形状校验位置逐字不变（唯一真实位置在 SHA/分支/`xingbu_review_ref` 之后、自合并之前，禁前移至 authorize 之前）；未注册项目零新增拒绝 |
| ST4-S1-05 | Schema/API | **10 个端点**、请求模型、动作键 | 全部写端 404→403→幂等→缺键 422→业务 409；锁在鉴权后 |
| ST4-S1-06 | 测试包 | `tests/stage4_multimodule_ci/`（conftest/helpers/用例） | `tempfile`；helper 不以 `test` 开头；默认确定性健康指标；无内网 IP |
| ST4-S1-07 | 全量自测与回执 | 命令、退出码、计数、未验证项 | 不报“应该通过”；失败先读错误 |
| ST4-S1-08 | 独立复核 | Grok 只读评审 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（S4-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/*.py
python -B -m ruff check --no-cache control_plane tests
python -B -m pytest -p no:cacheprovider tests/stage4_multimodule_ci -v
python -B -m pytest -p no:cacheprovider tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon tests/stage3_worker_fencing tests/stage3_worker_pool_queue -v
python -B -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker/test_worker_service.py tests/stage2 tests/stage2_admission -q
python -B scripts/stage1_checks.py
python -B scripts/verify_stage0.py
python -B -m unittest discover -s tests -q
git diff --check
```

契约阶段（本批）仅跑：

```text
python -B scripts/verify_stage0.py
git --no-optional-locks diff --check
```

说明：ASGI/`socketpair` 被执行环境拒绝时如实标“HTTP 未实测”。

## 4. 关键验收用例

### 4.1 迁移

| 编号 | 场景 | 断言 |
|---|---|---|
| MIG-01 | 全量迁移 | 9 份、`009_multimodule_ci_merge_tier`、`schema_version` 正确 |
| MIG-02 | 旧迁移不变 | `001`–`008` 文件 SHA-256 与 checksum 未变 |
| MIG-03 | 断言同步 | 6 文件 18 行 8→9 + 文件名 + schema；动态文件不动 |

### 4.2 模块规则

| 编号 | 场景 | 断言 |
|---|---|---|
| MM-01 | 规则 CRUD | 创建/查询/更新/删除；`UNIQUE(project_id,module_key)`；跨项目 403 |
| MM-02 | 路径推导 | `src/a/x.py` 命中 `src/a/`、不命中 `src/ab/`；CI/层并集；`min_tier` 取 max |
| MM-03 | 未注册项目 | 推导为空，既有 S2/S4/S5 行为与错误码逐字不变 |
| MM-04 | 快照冻结 | 规则改/删后已冻结 `delivery_module_snapshots` 不变；新 delivery 按新规则冻结；历史交付快照缺失按空 |

### 4.3 CI 台账

| 编号 | 场景 | 断言 |
|---|---|---|
| CI-01 | 登记/查询 | 绑定 delivery/head/check；幂等回放；`pending→passed` 一次且终态更新用**新 `Idempotency-Key`**；同 key 不同 body → 409 `idempotency_conflict` |
| CI-02 | 头绑定 | 非当前 head → 409 `head_sha_mismatch`；旧 head 记录不满足新 head |
| CI-03 | 终态不可改 | passed→failed → 409 `ci_check_final` |
| CI-04 | 门禁阻断 | 缺失 → `module_ci_missing`；失败 → `module_ci_failed`（`merge-gate-check`/`create_merge` 同名码） |

### 4.4 多层审查

| 编号 | 场景 | 断言 |
|---|---|---|
| LAYER-01 | functional 派生 | 创建 review 自动写 functional 结果；层端点重复提交 → 409 `layer_reserved`；快照非空时派生使用扩展身份集（6 身份 + `submitted_by`），冲突 → 403 `self_acceptance_forbidden` 且 `acceptance_reviews` 与 functional 行整笔不落库 |
| LAYER-02 | 多通过/聚合 | security/architecture/regression 均 passed（不同 actor）；当前 `review_id` 上 ≥1 passed 且 0 failed 才算过；同 review 任一 failed 不被他人 passed 抵消 |
| LAYER-03 | 独立性 | 开发侧身份 → 403 `self_acceptance_forbidden`；有快照时交付提交人并入隔离集 → 403 且不写层行；同人跨层 → 403 `layer_reviewer_conflict`；无快照项目保持原 6 身份 |
| LAYER-04 | 返工回归 | 层失败/新 head 后旧层结果不满足；全层（含 functional）需对新 head 重提 |
| LAYER-05 | 旧 review 不计 | 旧 `review_id` 的 passed/failed 均不计入当前门禁；无快照项目行为不变 |

### 4.5 合并分级与 M3

| 编号 | 场景 | 断言 |
|---|---|---|
| TIER-01 | 防降级 | 请求 M1 + 命中 M2 → effective M2（响应/审计 `requested/effective`） |
| TIER-02 | M3 阻断 | 命中 M3 无审批 → 409 `m3_approval_missing`；有效审批后通过 |
| TIER-03 | 换头失效 | 新 head 后旧 M3 审批 → 409 `m3_approval_stale` |
| TIER-04 | 防绕过/006 兼容 | effective=M3 时 `agent_service` 写 M1/M2 → 403 `m3_requires_governor`；M1/M2 带 `m3_approval_ref` 仍 422；有效审批写 `merge_level="M3"` + 自动 `m3_approval_ref` 满足 006 CHECK |
| MERGE-01 | 原因汇总 | `merge-gate-check` 返回 6 个统一原因码；`create_merge` 对应 409 用同名码且零 merge 记录 |

### 4.6 回归与负向

| 编号 | 场景 | 断言 |
|---|---|---|
| REG-01 | 既有 169 | 全绿（仅 6 文件 18 行断言 8→9） |
| REG-02 | 零破坏 | 未注册项目无新拒绝；既有错误码与响应形状不变 |
| NEG-01 | 角色/隔离 | 非 tester 层审查 403；developer M3 审批 403；跨项目 403/404 |
| NEG-02 | 幂等 | 同键同体回放；同键不同体 409；缺键 422（在 403 之后） |

## 5. 依赖、断言清单与阻塞

### 5.1 009 迁移受影响的既有断言（**6 文件 18 行**）

| 文件 | 行号（当前 8 版） |
|---|---|
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | 131（数量）、141（文件名列表）、143（schema_version） |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 843（列表）、845（数量）、846（schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 418（列表）、420（数量）、421（schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 429（数量）、430（schema） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 25（列表）、27（数量）、28（schema） |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 21（列表）、23（数量）、24（schema）、309（REG 数量） |

- 上述 6 文件同步 8→9、列表加 `009_multimodule_ci_merge_tier`、schema 名更新；`test_migrations.py`/`test_restart.py`/`test_worker_service.py`/`test_admission_dispatch.py`/`stage1_checks.py` 保持动态，绝不改回硬编码。

### 5.2 其他依赖

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| 004 append-only 不可重建 | `[实测]` | 若 ALTER 会破坏不可变契约 | 层结果独立新表 |
| 层唯一键 `(review_id, layer, reviewer_actor_id)` | `[实测]`：004 append-only | 键冲突致聚合错误 | 独立新表；门禁只认当前 `review_id` |
| 交付快照同事务冻结 | `[实测]`：cabinet 交付写入单事务 | 规则变更致降级/绕过 | `create_delivery` 同事务写 `delivery_module_snapshots` |
| 006 `CHECK` M3 必带 `m3_approval_ref` | `[实测]`：006 表 CHECK | effective=M3 写入被拒 | 自动取匹配审批 `approval_ref`，不改 006 |
| `create_merge` 既有顺序 | `[实测]` | 前置顺序变化破坏 169 | 新增检查插在 `evaluate_merge_gate` 之后、`_idempotent` 之前 |
| 未注册项目零破坏 | 契约要求 | 误触发新拒绝 | 推导为空即跳过；REG-02 守护 |
| 临时多模块 Git | `[实测]` | 路径推导用例不可复现 | `tempfile` + `git config --local` |
| Grok ST4-S1-01 准入 | 待评审 | 不得动工 | Grok 通过后 |

### 5.3 合并前门禁

- 工程代码 PR 在产品刑部验收前不合并；Grok/CI 不替代刑部；不推送、不开 PR，除非明确指令。

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`diff --check`、行尾/CRLF、`git status --short`；
- 编码阶段：命令输出、退出码、计数、DB 断言（脱敏）、`/health`；
- 不写用户名/主机名/绝对路径/令牌；临时目录 `tempfile`。

## 7. 明确不做

- 不写业务代码/测试/迁移（本批）；
- 不改 `001`–`008`、不重建 `acceptance_reviews`/`git_deliveries`/`merge_records`；
- 不新增角色/改 RBAC/`PROJECT_ROLE_CAP`；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不接真实 GitHub 远端 PR/Actions/分支保护、不做跨机断电/GUI/付费调用；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令、MIG/MM/CI/LAYER/TIER/MERGE/NEG/REG 用例、18 行断言清单与零破坏 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 返工：层键 `(review_id, layer, reviewer_actor_id)` 与当前 review 聚合、快照同事务冻结、M3 防绕过与 006 CHECK 兼容、交付提交人并入隔离、原因码统一与插入点、CI 终态新幂等键、端点 10 个；§4 用例同步新增 MM-04/LAYER-05/TIER-04 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：`functional` 派生并入扩展身份集（6 身份 + `submitted_by`）且冲突整笔不落库；§3 改「仅保留 004 列结构/触发器/无规则写入路径」；`create_merge` 第 1 步移除形状校验前置；§4/§5.2 插入点统一为 `evaluate_merge_gate` 后、`_idempotent` 前 | 待三次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST4-S1-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 S4-02 | — |
