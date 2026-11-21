# 阶段 1 任务计划与 P1 验收映射

| 项目 | 内容 |
|---|---|
| 版本 | v0.1（第一批） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 分支 | `feat/stage1-control-plane` |
| 状态 | 第一批已实现；P1 后续批次待开发 |

## 1. 阶段 1 目标

按 Master PRD 第 12 章，阶段 1「中央基础」应具备：身份/项目、中央账本、Worker 注册、基础 GUI、任务状态。退出证据是“GUI 发任务可持久化；用户权限及状态读取可验”。

本首批先完成可独立验证的账本与服务契约；GUI 页面、认证/项目隔离、Worker 守护进程与调度留后续批次。

## 2. P1-A—P1-J 验收定义

| 编号 | 验收项 | 可验证条件 | 首批 |
|---|---|---|---|
| P1-A | 项目/身份/任务持久化 | 创建后可按 ID 读取；数据落 SQLite | 已实现/服务层通过 |
| P1-B | 稳定 Task ID 与幂等创建 | `TASK-<uuid7>`；同 key 返回同 Task | 已实现/服务层通过 |
| P1-C | Revision 乐观版本 | 旧 `expected_revision_no` 返回 409 | 已实现/服务层通过 |
| P1-D | 事件/审计/重启持久化 | 重启后任务与事件一致 | 已实现/重启检查通过 |
| P1-E | Worker 注册/心跳 | 同 key 只一条心跳；状态可读 | 已实现/服务层通过 |
| P1-F | ExecutionAttempt | 只允许当前 revision 与合法状态 | 已实现/服务层通过 |
| P1-G | 四类状态分离 | execution/test/merge/release 独立字段 | 已实现/服务层通过 |
| P1-H | API 错误契约 | 幂等/版本/状态错误码 | 已实现；HTTP `[待验证]` |
| P1-I | 只读中台 API | 任务/事件/审计/健康可查 | 已实现；HTTP `[待验证]` |
| P1-J | 迁移/健康/本地边界 | 迁移幂等；默认 loopback | 已实现/健康检查通过 |

## 3. 批次

### 批次 1（本批）

- DSH 只读接口探测与适配层契约；
- 子 PRD/架构/API 契约/任务计划；
- 模型、SQL 迁移、服务层、FastAPI 路由；
- 服务层 P1-A…J 检查与重启证据；
- 目标 pytest 文件（HTTP 层因沙箱暂不能运行）。

### 批次 2

- 认证、项目隔离与测试员受限；
- GUI 读取/写入任务（先只读，再受控写）；
- Worker 守护进程注册/心跳（真实设备）；
- 主租约与旧租约拒绝。

### 批次 3

- 队列/调度、离线排队与恢复；
- 备份/RPO/RTO、PostgreSQL 评估；
- GUI 任务中台与证据视图；
- 观测/审计查询与告警。

## 4. 测试与命令

本批实际运行：

```powershell
python scripts/stage1_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

目标 API 测试：

```powershell
python -m pytest tests/stage1 -v
```

本会话 TestClient/ASGI 命令被沙箱拒绝；pytest 文件保留，HTTP 层标 `[待验证]`，不得用服务层结果冒充 HTTP 通过。

## 5. 重大未决项

- DSH 是否有稳定外部扩展接口：当前结论 `[暂不可行]`，先用适配层；
- 认证/项目隔离/测试员权限：`[需开发]`；
- 基础 GUI 技术栈与页面范围：`[待验证]`；
- Worker 守护进程、租约与断电恢复：`[需开发]`；
- SQLite → PostgreSQL 时机与备份策略：`[待验证]`；
- CLI/API 许可与额度：`[待验证]`，未知不得当无限。

## 6. 退出标准

首批退出：服务层 P1-A…J 行为检查通过；重启证据通过；代码与文档提交；不声称 GUI/调度/认证完成。

阶段 1 总体退出：P1-A…J 全部有可复现证据（含 HTTP/GUI/真实 Worker 批次），并经独立审查；不得以首批服务层结果替代总体验收。