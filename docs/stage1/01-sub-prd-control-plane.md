# 阶段 1 子 PRD：中央控制面与持久化账本

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v0.1（第一批） |
| 状态 | 已准入 / 第一批实现中 |
| Master PRD 版本 | V1.0（2026-11-20 批准） |
| CORE | CORE-001、CORE-003、CORE-004、CORE-005、CORE-012、CORE-015 |
| 项目 ID | Imperial-loop 阶段 1 |
| Task ID / Revision | `feat/stage1-control-plane` 第一批；正式 Task 记录在中央账本中建立 |
| 主责 | 大肥龙规划师（任务主责）；哦鲸鲸（执行） |
| 执行身份 | 哦鲸鲸（日常开发 Bot） |
| 依据 | Master PRD V1.0 第 5/6/7/9/12/13 章；阶段 0 报告与阶段 2 验收方案 |

## 1. 目标与真实问题

阶段 1 的中央基础需要先把“任务事实”从聊天、GUI 和 Worker 中独立出来：项目、任务、任务修订、事件、执行尝试、身份、Worker、心跳与审计都必须持久化，并能在重启后读取。若没有这一层，阶段 2 的任何正常、返工或受阻闭环都会产生第二套状态或伪完成。

本批目标：

- 建立可迁移的 SQLite 账本与稳定 ID；
- 提供任务/修订/事件/Worker/Attempt 的最小 API；
- 用乐观版本与幂等键保护重复请求和旧版本写回；
- 用服务层测试证明 P1-A、P1-B、P1-D，并覆盖其余 P1 项；
- 证明重启后任务、事件与审计不丢失。

## 2. 范围与非目标

### 2.1 本批范围

- `Project`、`AgentIdentity`、`Task`、`TaskRevision`、`TaskEvent`、`ExecutionAttempt`、`Worker`、`WorkerHeartbeat`、`AuditEvent` 的最小模型；
- `migrations/001_initial.sql` 与幂等迁移回放；
- FastAPI JSON API 与 SQLAlchemy 服务层；
- 稳定 Task ID、Revision 乐观版本、状态前置；
- `Idempotency-Key` 创建/关键事件幂等；
- 执行/测试/合并/发布四类状态字段；
- P1-A…P1-J 的服务层行为检查与目标测试文件。

### 2.2 明确非目标

- 不实现完整阶段 2 的 CLI 执行、Git Worktree、PR/CI、刑部独立验收与自动合并；
- 不实现模型调度、账号池、额度读取或任何付费模型调用；
- 不实现 GUI 页面、WebSocket 推送、多人认证与项目隔离的最终方案；
- 不实现 Worker 守护进程、主租约抢占或断电接力；
- 不修改 `Plan/`、DSH 安装包或远端 `main`。

### 2.3 受影响模块 / 接口

- 新增 `control_plane/`、`migrations/`、`tests/stage1/`；
- 新增阶段 1 文档；
- 阶段 0 验证脚本与证据保持不变。

## 3. 继承约束

| 约束类别 | 继承内容 | 本批如何满足 |
|---|---|---|
| 账本唯一事实源 | 聊天/GUI/Worker 不得各自创造状态 | 状态、事件、审计只在 SQLite 事务中写入 |
| 持久化 | 正式任务/版本/证据可恢复 | 文件型 SQLite + migration + 重启检查 |
| 幂等 | 重复立案/关键事件不重复 | `Idempotency-Key` + 请求哈希 + 响应重放 |
| 版本保护 | 旧 Revision 不得覆盖新版本 | `expected_revision_no` + `UPDATE ... WHERE` 行数校验 |
| 状态语义 | 执行/测试/合并/发布分开 | 四个独立字段 + 生命周期状态机 |
| 权限 | 执行点鉴权、项目隔离 | 本批仅本地 loopback；认证/隔离 `[需开发]` |
| 安全 | 不记录密钥、不开放公网 | 默认 `127.0.0.1`；无模型密钥；审计留痕 |
| 证据 | 不把“已写”当“已实现” | 服务层检查通过；HTTP 测试受沙箱限制标 `[待验证]` |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| Python 3.14、FastAPI、SQLAlchemy、SQLite 可用 | `[实测]` | 锁定依赖或改用标准库 |
| FastAPI HTTP 测试可运行 | `[待验证]`；TestClient/ASGI 命令被沙箱拒绝 | 服务层测试已通过；有权限环境复跑 API 测试 |
| DSH 存在稳定外部扩展接口 | `[暂不可行]`；仅有 SDK/plugin 内部协议，无稳定外部 API | 使用 `HostAdapter`，中央独立运行 |
| 中央主机可长期运行 | `[待验证]` | 阶段 1 仅本机 loopback；部署前验证 |

## 5. 功能与流程

### 5.1 正常路径

1. 创建 Project 与 AgentIdentity；
2. 创建 Task，生成 `TASK-<uuid7>` 与 Revision 1；
3. 通过 `Idempotency-Key` 重放同一创建请求，返回同一 Task；
4. 提交新 Revision 时带 `expected_revision_no`；
5. 通过状态机推进执行、测试、合并、发布；
6. 写 TaskEvent 与 AuditEvent；
7. 重启服务后读取任务与事件。

### 5.2 失败与返工路径

- 同 key 不同 payload：409 `idempotency_conflict`；
- 旧 revision_no：409 `revision_conflict`；
- 旧 task version 或错误前置状态：409 `version_conflict` / `invalid_transition`；
- 未提供幂等键的写请求：422 `idempotency_key_required`；
- Attempt 状态越级：409 `invalid_attempt_transition`；
- 不存在的对象：404 `not_found`。

### 5.3 异常恢复路径

- 事务失败：SQLite 回滚，不留下半条任务/事件；
- 进程重启：迁移幂等，任务/事件/审计从文件恢复；
- 网络不可用：不影响账本本地运行；DSH/Worker 连接留待适配层。

## 6. 验收标准（P1-A—P1-J）

| 编号 | 验收项 | 完成条件 | 本批状态 |
|---|---|---|---|
| P1-A | 项目/身份/任务持久化读取 | 创建后可按 ID 读取 | `[实测]`（服务层） |
| P1-B | 稳定 Task ID 与幂等创建 | 同 key 返回同 Task；ID 为 uuid7 | `[实测]`（服务层） |
| P1-C | Revision 乐观版本保护 | 旧 expected_revision_no 返回冲突 | `[实测]`（服务层） |
| P1-D | 事件/审计与重启持久化 | 重启后任务与事件一致 | `[实测]`（重启检查） |
| P1-E | Worker 注册/心跳幂等 | 同 key 只产生一条心跳 | `[实测]`（服务层） |
| P1-F | ExecutionAttempt 状态前置 | 只允许合法 Attempt 转换 | `[实测]`（服务层） |
| P1-G | 执行/测试/合并/发布区分 | 四个字段独立更新 | `[实测]`（服务层） |
| P1-H | API 错误/幂等/版本契约 | 409/422 错误码可读 | `[实测]`（服务层）；HTTP `[待验证]` |
| P1-I | 中台只读 API | 任务/事件/审计/健康可查询 | `[实测]`（服务层）；HTTP `[待验证]` |
| P1-J | 迁移回放/健康/本地边界 | 迁移幂等；默认 loopback | `[实测]`（迁移/健康） |

> HTTP 路由代码已实现；由于本会话 TestClient/ASGI 被执行环境拒绝，HTTP 层测试标 `[待验证]`，不以服务层结果冒充 HTTP 已通过。

### 6.1 工程证据标准

```text
Task ID → TaskRevision → TaskEvent/AuditEvent → ExecutionAttempt
```

- 证据路径：`tests/stage1/`、`scripts/stage1_checks.py`、本报告。
- 服务层检查：`python scripts/stage1_checks.py`。
- API 目标测试：`python -m pytest tests/stage1 -v`（本会话被沙箱拒绝，待有权限环境复跑）。

## 7. 风险与未决事项

| 风险 / 未决 | 影响 | 责任方 | 处理阶段 |
|---|---|---|---|
| DSH 无稳定外部扩展 API | 不能把中央状态直接注入 DSH | 阶段 1 架构 | 适配层 / 阶段 2 |
| 认证与项目隔离未实现 | 本批 API 只能 loopback | 阶段 1 后续 | P1 第二批 |
| SQLite 单写者与并发能力 | 多 Worker 高并发需迁移 | 阶段 2 前 | 评估 PostgreSQL |
| HTTP 测试受沙箱限制 | 路由层未实测 | 有权限环境 | 复审时 |
| 备份/RPO/RTO 未定义 | 持久化不等于可恢复 | 治理者 | 阶段 1 后续 |
| GUI 技术栈未定 | 只读 API 先行 | 阶段 1 后续 | GUI 批次 |

## 8. 交付记录

- 代码：`control_plane/`、`migrations/001_initial.sql`
- 测试：`tests/stage1/`、`scripts/stage1_checks.py`
- 结果：见 `docs/reports/stage1-batch1-report.md`
- 未完成：认证/项目隔离、完整 GUI、Worker 守护进程、模型准入、备份策略

## 9. 准入检查

- [x] 能追溯到 CORE-001/003/004/005/012/015
- [x] Master PRD 版本正确
- [x] 权限/资源边界已写明；本批不开放公网
- [x] 非目标明确，不提前完整阶段 2
- [x] 正常、失败、恢复路径有可执行检查
- [x] 工程证据链可采集
- [x] 与生效 Master PRD 无硬冲突；未决项已列出