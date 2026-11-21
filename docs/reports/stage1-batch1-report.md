# 阶段 1 第一批交付报告：架构验证与持久化账本

| 项目 | 内容 |
|---|---|
| 日期 | 2026-11-20 |
| 分支 | `feat/stage1-control-plane`（基点 `7c068887ea726de072d1c8f59e6330a2d625be09`） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 状态 | 第一批实现与本地验证完成；HTTP 层测试受沙箱限制；未合并、未推送 |

## 1. 本批交付

- 阶段 1 子 PRD、架构、API 契约、任务计划；
- DSH v0.3.8 扩展接口只读探测与适配层契约；
- SQLite 迁移与九类账本模型；
- FastAPI 路由与服务层；
- P1-A…P1-J 服务层行为检查与重启持久化；
- 目标 pytest 文件（HTTP 层待有权限环境复跑）。

## 2. 实现内容

| 能力 | 实现 | CORE |
|---|---|---|
| 项目/身份/任务 | `projects`、`agent_identities`、`tasks` | CORE-001/003/004 |
| 任务修订 | 不可变 `task_revisions` + 当前版本指针 | CORE-001 |
| 事件/审计 | `task_events`、`audit_events` | CORE-001/015 |
| Worker | `workers`、`worker_heartbeats` | CORE-005 |
| 执行记录 | `execution_attempts` | CORE-001/005 |
| 幂等 | `idempotency_keys` + `Idempotency-Key` | CORE-001 |
| 状态区分 | lifecycle/execution/test/merge/release 五字段 | CORE-001/012 |
| 只读中台 API | 任务/事件/审计/健康 | CORE-012 |
| DSH 适配 | `HostAdapter` / `LocalOnlyAdapter` | CORE-006/012 |

## 3. P1 结果

| 编号 | 结果 | 证据 |
|---|---|---|
| P1-A | PASS（服务层） | `scripts/stage1_checks.py` |
| P1-B | PASS（稳定 Task ID/幂等） | 同上 |
| P1-C | PASS（旧 Revision 409） | 同上 |
| P1-D | PASS（重启任务/事件一致） | 同上重启段 |
| P1-E | PASS（Worker/心跳幂等） | 同上 |
| P1-F | PASS（Attempt 状态前置） | 同上 |
| P1-G | PASS（执行/测试/合并/发布区分） | 同上 |
| P1-H | 服务层 PASS；HTTP `[待验证]` | 同上；pytest 未执行 |
| P1-I | 服务层 PASS；HTTP `[待验证]` | 同上 |
| P1-J | PASS（迁移幂等/健康） | 同上 |

## 4. 实际命令与结果

- `python scripts/stage1_checks.py` → `PASS P1-A/B/C/D/E/F/G/H/I/J service checks`，`PASS P1-D restart persistence`，`EXIT=0`
- `python scripts/verify_stage0.py` → 10/10 PASS，`EXIT=0`（31 份文本敏感扫描通过）
- `python -m unittest discover -s tests -v` → `Ran 25 tests ... OK`，`EXIT=0`
- `python -m pytest tests/stage1 -v` / `-q` → 被执行环境拒绝，未执行（`[待验证]`）
- `python scripts/stage1_api_checks.py` → 被执行环境拒绝，未执行（`[待验证]`）

## 5. DSH 接口结论

- DSH 0.3.8 包内有 `dsh-plugin-manager`、`dsh-sdk-protocol`、`dsh-hook-protocol`；
- 未发现可直接从外部注入任务/账本事件的稳定扩展入口；
- 插件管理会修改 profile/pnpm/Host，不作为中央 API；
- SDK 协议预发布、无兼容承诺；本批不将其作为依赖；
- 中央服务独立运行，使用 `HostAdapter`，不修改 DSH 安装包。

详见 `docs/stage1/05-dsh-interface-probe.md`。

## 6. 文件清单

- `control_plane/`：`api.py`、`db.py`、`models.py`、`schemas.py`、`service.py`、`__main__.py`、`adapters/`
- `migrations/001_initial.sql`
- `tests/stage1/`：`conftest.py`、`asgi_client.py`、`test_ledger.py`、`test_restart.py`、`run_checks.py`
- `scripts/stage1_checks.py`、`scripts/stage1_api_checks.py`
- `docs/stage1/` 五份设计/计划/探测文档
- `requirements-control-plane.txt`

## 7. 未验证/阻塞

- HTTP 路由层未实测：TestClient 与 ASGI 命令被沙箱拒绝；服务层通过不等于 HTTP 通过 `[待验证]`。
- 认证、项目隔离、测试员权限未实现 `[需开发]`。
- GUI 页面、Worker 守护进程、主租约/断电接力、模型准入/额度未实现 `[需开发]`。
- SQLite 单写者并发上限、PostgreSQL 迁移与备份/RPO/RTO 未验证 `[待验证]`。
- 本批无付费模型调用；DSH 安装包未修改。
- 工作区存在其他 Bot 的未跟踪 `Plan/` 文件；本批未读取、未纳入提交、未修改。

## 8. 下一步

复审本批后进入批次 2：认证/项目隔离、真实 Worker 守护进程与只读 GUI 读取；不得把第一批服务层结果当作阶段 1 总体验收。