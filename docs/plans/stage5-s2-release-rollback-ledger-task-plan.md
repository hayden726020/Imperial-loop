# 阶段 5 S2 任务计划：构建/发布/回滚控制面 R0–R3 与三端兼容追踪

## 0. 控制信息

| 字段 | 内容 |
|---|---|
| 版本 | v0.3（Grok 第 2 轮返工修订；待三次准入） |
| 日期 | 2026-11-24 |
| 基线 | 本地 `feat/stage5-s1-bug-lifecycle-ledger` `e523c34b8206ceb11a29f2a036e74f6938a923fc`（ST5-S1 本地提交，未合入 `main`）；分支 `feat/stage5-s2-release-rollback-ledger` |
| 关联子 PRD | [stage5-s2-release-rollback-ledger-sub-prd.md](stage5-s2-release-rollback-ledger-sub-prd.md) |
| 关联 CORE | CORE-010（主）；CORE-007 / CORE-009 / CORE-015（支撑） |
| 当前阶段 | ST5-S2-01 编码前契约（**本批只出两份文档**） |
| 治理口径 | 哈基米代理总管唯一指令口径；Grok 只读复核；工程 PR 在产品刑部验收前不合并 |

> **v0.2 返工说明**：① S4 迁移测试新增 1 行显式断言保留 `010_bug_lifecycle_ledger`（`stage5_bug_lifecycle` 的 010 检查继续成立）；总数改为 31 行（29 改 + 2 新增，另一新增为 daemon 433）；② 审计统一写 `audit_events`；③ 回滚同笔 CAS 同时更新 `active_build_id` 与 `active_deployment_id`（后者取目标构建在该环境 `ORDER BY deployed_at DESC, id DESC LIMIT 1`）；R3 403 在幂等回放前判定，审批 409 在 422 之后。

> **v0.3 返工说明**：S4 第 53 行改为 `test_mig03` 文件文本循环内的纯源码扫描 `assert "010_bug_lifecycle_ledger" in text, path`，与 009 断言同构；不改函数签名、不引入 `db_url`、不查询数据库版本表。daemon 433 仍保留查询版本表。总行数仍 31（29 改 + 2 新增）。

## 1. 目标与完成定义

**本阶段（ST5-S2-01）完成定义**：

- 两份文档覆盖 Master R0–R3 原文、011 六表与触发器、构建/签名/三端、R0–R3 审批与环境映射、受控回滚、12 端点、7 动作键、31 行既有迁移断言清单（29 改 + 2 新增）；
- 未修改业务代码、测试、迁移、`Plan/`、`control_plane/web`、`.github/workflows/`；
- 工作树仅含两份未跟踪文档；`verify_stage0`、`diff --check`、行尾/CRLF 通过；
- Grok 契约准入通过后进入 ST5-S2-02。

**整切片完成定义（后续任务合计）**：

- `migrations/011_release_rollback_ledger.sql` 六表（`release_builds`、`release_build_events`、`release_approvals`、`release_deployments`、`release_rollbacks`、`environment_active_releases`）与 append-only 触发器；
- R0–R3 发布、R3 审批/换头 stale、active 指针 CAS、受控回滚与再前滚可执行；
- 发布/回滚绝不写 Bug 表；12 端点不破坏既有路由；
- `tests/stage5_release_rollback/` 覆盖 REL/NEG-REL/MIG-REL/REG-REL；31 行断言同步（29 改 + 2 新增）；既有 230 项零退化；
- `ruff`/`stage1_checks`/`verify_stage0`/`unittest`/`diff --check` 全绿；Grok 复核通过。

### 1.1 当前项状态

| 任务 | 状态 |
|---|---|
| ST5-S2-01 编码前契约 | 本轮交付（待 Grok 准入） |
| ST5-S2-02 ~ S2-08 | 未开始（准入前不得动工） |

## 2. 任务分解

| 编号 | 任务 | 主要产出 | 禁止/边界 |
|---|---|---|---|
| ST5-S2-01 | 编码前契约 | 子 PRD + 本任务计划 | 不写代码/迁移/测试 |
| ST5-S2-02 | 011 迁移与模型 | 六表、索引、触发器、6 模型 | 001–010 零改动；不 ALTER 旧表 |
| ST5-S2-03 | 构建/验证/撤销内核 | release_builds/events、签名/三端校验、状态 CAS | `revoked` 终态；统一 verified+签名 verified |
| ST5-S2-04 | R0–R2 发布 | deployment append + active 指针 CAS + 审计 | 不写 Bug 表；幂等/并发 |
| ST5-S2-05 | R3 审批与发布 | release_approvals 绑定 build/hash/env；governor 独占 | 缺/换头 409；非 governor 403 |
| ST5-S2-06 | 受控回滚/再前滚 | release_rollbacks、目标构建曾发布、指针切换 | 同构建 409；不篡改旧部署 |
| ST5-S2-07 | API/测试/断言 | 12 端点、7 动作键、`tests/stage5_release_rollback/`、31 行断言（29 改 + 2 新增） | 写端 404→403→幂等→422→409；锁序 |
| ST5-S2-08 | 独立复核 | Grok 只读评审与复跑回执 | 由 Grok 执行，不由开发自证 |

## 3. 计划命令

编码阶段（ST5-S2-02 起）与交付前必跑：

```text
python -B -m py_compile control_plane/release.py control_plane/models.py control_plane/schemas.py control_plane/service.py control_plane/api.py tests/stage5_release_rollback/*.py
python -B -m ruff check --no-cache control_plane tests/stage5_release_rollback
python -B -m pytest -p no:cacheprovider tests/stage5_release_rollback -v
python -B -m pytest -p no:cacheprovider tests/stage5_bug_lifecycle tests/stage4_multimodule_ci tests/stage2_xingbu tests/stage2_cabinet tests/stage2_mvp_e2e -v
python -B -m pytest -p no:cacheprovider tests/stage3_worker_daemon tests/stage3_worker_fencing tests/stage3_worker_pool_queue -q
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

说明：ASGI/临时 SQLite 被执行环境拒绝时如实标“未实测”；本批未跑 pytest。

## 4. 关键验收用例

### 4.1 构建与发布

| 编号 | 场景 | 断言 |
|---|---|---|
| REL-01 | 构建登记 | 项目内 `version_tag` 唯一；40/64 位校验；merge_record 同项目；三端 JSON 三键结构 |
| REL-02 | 验证/撤销 | `created→verified` 需签名 verified；`failed` 路径；`revoke` 终态；事件/审计 |
| REL-03 | R0 dev | verified+签名 verified 才可发布；active 指针写入；previous_build_id 正确 |
| REL-04 | R1 staging | 发布成功；**Bug 表行数与 version 零变化**；active release 查询可核对 build/version/artifact |
| REL-05 | R2 preprod | 发布成功；再次发布时 previous_build_id 为旧构建 |
| REL-06 | R3 production | governor 审批 + governor 执行；成功后 `active_build_id` 与 `active_deployment_id` 均指向该 deployment |
| REL-07 | R3 审批门禁 | 无审批 `missing`；换 build/hash/env `stale`；非 governor 403（鉴权阶段，在幂等回放前） |
| REL-08 | 回滚/再前滚 | 目标构建曾在该环境发布；同构建 `rollback_same_build`；回滚同笔 CAS 同时切换 `active_build_id` 与 `active_deployment_id`（目标构建最近 deployment）；再前滚成功 |
| REL-09 | 三端追踪 | 查询返回 web/desktop/mobile 状态；仅账本声明，不声称真机构建 |
| REL-10 | Bug 分离 | 部署/回滚前后 `bug_cases`/`bug_retest_records` 行数与 version 完全一致 |

### 4.2 负向与迁移

| 编号 | 场景 | 断言 |
|---|---|---|
| NEG-REL-01 | 角色/治理 | developer/tester/worker 写 release → 403；agent 执行 R3 → 403（鉴权阶段，在幂等回放前） |
| NEG-REL-02 | 非 verified/已撤销 | `created/failed/revoked` 构建发布或回滚 → 409；revoked 不可逆 |
| NEG-REL-03 | 幂等 | 同键异体 409 `idempotency_conflict`；缺键 422 |
| NEG-REL-04 | 跨项目 | build/deployment/active release 跨项目 → 404；越权 403 |
| NEG-REL-05 | 触发器/并发 | append-only UPDATE/DELETE 触发 ABORT；指针 CAS `stale_version` |
| MIG-REL-01 | 011 应用 | 临时 SQLite：6 表/触发器；`migrations=11`、schema 011 |
| MIG-REL-02 | 旧迁移零变 | `001`–`010` 文件 SHA 与 checksum 零变化 |
| MIG-REL-03 | 断言行同步 | 31 行（29 改 + 2 新增）按“保留 009/010 追加 011”同步后全绿；动态文件未改 |
| REG-REL-01 | 零退化 | 既有 230 项回执保持；不重写历史数字 |

## 5. 迁移断言清单与依赖

### 5.1 既有硬编码断言（基线 `e523c34` 实测）

**同步口径（31 行：29 行修改 + 2 行新增）**：完整列表保留 `001`–`010` 并在末尾追加 `011_release_rollback_ledger`；迁移数与 schema 改 11/011；009/010 字面量不得丢失；S4 新第 53 行必须是 `test_mig03` 文本循环内的 `assert "010_bug_lifecycle_ledger" in text, path`，不查库、不改签名。

| 文件 | 行号与改法 |
|---|---|
| `tests/stage4_multimodule_ci/test_multimodule_ci.py` | 11（`==11`）、12（011 schema）、14（`stems[-1]` 011）、51（保留 009）、52（`== 11`）、**新增 53**（`test_mig03` 文本循环内 `assert "010_bug_lifecycle_ledger" in text, path`；纯源码扫描，不改签名、不引入 `db_url`） |
| `tests/stage5_bug_lifecycle/test_bug_migrations.py` | 10（`==11`）、11（011 schema）、35（`[:10]`）、36（`len==10`）、39（checksums 含 010/011）、55（`== 11`）、60（`== 11`）；53/59 保留 010 |
| `tests/stage3_worker_pool_queue/test_worker_pool_queue.py` | 23（010 后追加 011）、25（`==11`）、26（011 schema）、311（`==11`） |
| `tests/stage3_worker_fencing/test_fencing_concurrency.py` | 27（010 后追加 011）、29（`==11`）、30（011 schema） |
| `tests/stage3_worker_daemon/test_daemon_fencing.py` | 430（`==11`）、431（011 schema）、**新增 433**（查询 `schema_migrations.version` 断言 010 仍在）；432 保留 009 |
| `tests/stage2_xingbu/test_xingbu_acceptance.py` | 131（`==11`）、143（010 后追加 011）、145（011 schema） |
| `tests/stage2_mvp_e2e/test_stage2_mvp_abc.py` | 420（010 后追加 011）、422（`==11`）、423（011 schema） |
| `tests/stage2_cabinet/test_git_merge_cabinet.py` | 845（010 后追加 011）、847（`==11`）、848（011 schema） |

**动态读取、不得硬编码**：`tests/stage1/test_migrations.py`、`tests/stage1/test_restart.py`、`tests/stage2_admission/test_admission_dispatch.py`、`tests/stage1_worker/test_worker_service.py`。

### 5.2 只读核对结论

| 事实 | 证据 |
|---|---|
| 角色仅 5 个真实枚举 | `service.py:61-66`；`ACTOR_TYPES` 不允许新增 |
| `merge_records` 可关联 | `006`：`project_id/task_id/merge_sha/merged_by`，append-only |
| Bug 表结构 | `010`：`bug_cases` 可变、`bug_reports`/`bug_retest_records` append-only |
| 既有迁移断言现状 | §5.1 的 31 行（29 改 + 2 新增）；动态文件不硬编码 |
| 既有 230 项回执 | `[文档依据·未实测]`：ST5-S1 检查点台账 |

### 5.3 安全清单（写死）

- 不新增角色枚举、不改 `ACTOR_TYPES`/`PROJECT_ROLE_VALUES`；R3 仅 `supreme_governor`。
- 构建/发布/回滚写端顺序 404 → 403（含 R3 非 governor 的 `r3_requires_governor`，在幂等回放前）→ 幂等回放 → 缺键 422 → 业务 409（含 R3 审批 missing/stale）；锁在鉴权后；持锁后禁 `_deny`/`_record_rejection`。
- 审计统一经既有 `_audit` 写真实表 `audit_events`（构建创建/验证/失败/撤销、R3 审批、发布、回滚）。
- 发布与回滚同笔 CAS 同时更新 `environment_active_releases.active_build_id` 与 `active_deployment_id`；回滚的 deployment 取目标构建在该环境 `ORDER BY deployed_at DESC, id DESC LIMIT 1`，禁只改 build 列。
- 发布/回滚不写 `bug_cases`/`bug_reports`/`bug_retest_records`；active release 只读查询供复测核对。
- `release_build_events`/`release_approvals`/`release_deployments`/`release_rollbacks` append-only；指针/CAS 冲突整笔回滚。
- 不 ALTER `001`–`010`；不重建既有账本；不接真实 CI/KMS/服务器/Android/通知/付费。
- 测试全程 `tempfile`；无内网 IP/宿主写入；helper 不以 `test` 开头；无 `__pycache__`/`.pytest_cache`。

### 5.4 阻塞

| 依赖 | 现状 | 阻塞后果 | 解除 |
|---|---|---|---|
| Grok ST5-S2-01 准入 | 待评审 | 不得动工 | Grok 通过后 |
| 011 设计 | 契约待准入 | 无法建表 | 准入后 ST5-S2-02 |
| 真实构建/签名/部署环境 | 不存在 | 不能宣称真实产物 | 标 `[需开发]`；只做账本 |
| 既有 230 项回执 | `[文档依据·未实测]` | 不能宣称零退化 | 编码后全量复跑 |

## 6. 证据与归档

- 契约阶段：两份文档 SHA-256、`verify_stage0`、`diff --check`、行尾/CRLF、`git status --short`；
- 编码阶段：命令、退出码、用例计数、011 应用结果、active 指针变更、R3 审批记录、回滚前后 Bug 表计数、DB 断言（脱敏）；
- 不写用户名/主机名/绝对路径/令牌；临时目录 `tempfile`。

## 7. 明确不做

- 不写业务代码/测试/迁移（本批）；
- 不做真实 CI/CD 构建、KMS 签名、服务器部署、Android 真机/Gradle/AVD、通知/Webhook、付费调用；
- 不新增角色枚举、不改既有路由/动作键语义、不重建既有账本；
- 不改 `TaskRevision.content_hash`、`Plan/`、`control_plane/web`、`.github/workflows/`、DS Bot；
- 不提交、不推送、不合并不开 PR。

## 8. 变更记录

| 版本 | 时间 | 修改人 | 变更 | 影响 |
|---|---|---|---|---|
| v0.1 | 2026-11-24 | 哦鲸鲸 | 初稿：任务分解、命令、REL/NEG-REL/MIG-REL/REG-REL 用例、迁移断言清单、角色/源码核对、安全清单与边界 | 待准入；不改变现有实现 |
| v0.2 | 2026-11-24 | 哦鲸鲸 | 按 Grok 3 项返工：S4 测试新增 010 断言（31 行：29 改+2 新增）；审计统一 audit_events；回滚双指针 CAS（active_deployment_id 取目标构建最近 deployment）；R3 403 在幂等前判定 | 待二次准入；不改变现有实现 |
| v0.3 | 2026-11-24 | 哦鲸鲸 | 按 Grok 第 2 轮返工：S4 第 53 行改为纯源码扫描 `assert "010_bug_lifecycle_ledger" in text, path`，不改签名/不引入 db_url；daemon 433 保留查 schema_migrations；总数仍 31 | 待三次准入；不改变现有实现 |

## 9. 批准与交接

| 角色 | 姓名 / Agent | 结论 | 时间 |
|---|---|---|---|
| 任务主责 | 哈基米（代理总管） | 待填 | — |
| 独立审查 | Grok | 待 ST5-S2-01 准入评审 | — |
| 开发执行 | 哦鲸鲸 | 待准入后开始 ST5-S2-02 | — |
