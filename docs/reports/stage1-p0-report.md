# 阶段 1 里程碑 1（P0）交付与验证记录

| 项目 | 内容 |
|---|---|
| 日期 | 2026-11-21 |
| 分支 | `feat/stage1-control-plane`（基点 `6e81364`） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 状态 | 实现完成，服务层与直接 handler 验证通过；HTTP 层受沙箱限制；未提交 Git |

## 1. 实现范围

- 新增 `migrations/002_ledger_v01.sql`；`001_initial.sql` 未修改。
- `ActorIdentity`（兼容 `AgentIdentity` 表）、`ProjectMembership`；Token 仅存 SHA-256。
- 五角色 RBAC、项目隔离、认证拒绝审计。
- 六维状态：execution/test/merge/build/release/acceptance；支持 `reopen`、`block`、`cancel`。
- 修复 Revision 并发写、任务字段同步、transition 幂等重放。
- 完整 API：认证/主体/项目/成员/任务/版本/事件/Attempt/Worker/审计。
- 结构化 401/403/404/409/422/500 错误处理。

## 2. TEST 结果

| 编号 | 测试函数 / 检查 | 结果 |
|---|---|---|
| TEST-01 | `test_test_01_task_creation_and_sqlite_persistence` + `stage1_checks` SQLite 查询 | 服务层 PASS；HTTP `[待验证]` |
| TEST-02 | `test_test_02_task_version_increment_and_history` + `stage1_checks` | 服务层 PASS；HTTP `[待验证]` |
| TEST-03 | `test_test_03_stale_and_concurrent_revision_protection` + 5 线程检查 | 服务层 PASS（1 成功/4 冲突）；HTTP `[待验证]` |
| TEST-04 | `test_test_04_idempotency` + `stage1_checks` | 服务层 PASS；HTTP `[待验证]` |
| TEST-05 | `test_test_05_authentication_rbac_and_project_isolation` + `stage1_checks` | 服务层 PASS；HTTP `[待验证]` |
| TEST-06 | `test_test_06_six_state_lifecycle_and_illegal_transitions` + `stage1_checks` | 服务层 PASS；HTTP `[待验证]` |
| TEST-07 | `test_test_07_restart_persists_task_revision_event_audit`（create_app 重建） | 服务层重启 PASS；真实 uvicorn `[待验证]` |
| TEST-08 | `test_test_08_event_and_audit_consistency` + `stage1_checks` | 服务层 PASS；HTTP `[待验证]` |
| TEST-09 | `test_test_09_errors_and_not_found` + `stage1_checks` | 服务层错误路径 PASS；真实 HTTP 500 `[待验证]` |

`scripts/stage1_checks.py` 实际输出：TEST-01—TEST-09 全部 PASS，`EXIT=0`。

## 3. 实际命令与结果

- `python scripts/stage1_checks.py` → 9 项 PASS，`EXIT=0`
- `python scripts/stage1_api_direct_checks.py` → `PASS FastAPI handler contract direct checks`，`EXIT=0`
- `python scripts/verify_stage0.py` → 10/10 PASS，`EXIT=0`
- `python -m unittest discover -s tests -v` → 25 tests OK，`EXIT=0`
- `python -m pytest tests/stage1 -v` → 被执行环境拒绝，未执行 `[待验证]`
- `python scripts/stage1_http_restart_check.py`（真实 uvicorn 子进程） → 被执行环境拒绝，未执行 `[待验证]`

## 4. 阻塞与未验证

- HTTP/ASGI/TestClient 与 uvicorn 子进程在当前沙箱被拒绝；HTTP 路由未实测。服务层和直接 handler 通过**不能**替代 HTTP 通过。
- Token 过期、轮换、撤销、限流、TLS、集中密钥管理未实现 `[需开发]`。
- GUI、Worker 守护进程、主租约/断电恢复、模型准入/额度未实现 `[需开发]`。
- SQLite 单写者并发上限、PostgreSQL、备份/RPO/RTO 未验证 `[待验证]`。
- 真实数据库异常 500 的 HTTP 验证未执行；服务层未引入会泄露堆栈的错误路径。
- 工作区存在其他 Bot 的未跟踪 `Plan/灵光一现.txt`；本批未读取、未修改、未暂存。

## 5. 未提交说明

按要求未提交 Git。等待独立审查通过后再提交。当前实现与测试文件均在工作树中；`git status --porcelain` 会包含本批改动与他人未跟踪文件，需要审查时按文件清单区分。