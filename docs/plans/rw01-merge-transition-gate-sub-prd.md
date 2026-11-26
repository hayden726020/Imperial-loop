# RW-01 旧合并转换门禁修复 · 子 PRD

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v1.1 |
| 状态 | 已通过独立复审并随 [PR #27](https://github.com/hayden726020/Imperial-loop/pull/27) 合入 `main`，状态 `review_passed / merged / verified`；见 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md) |
| Master PRD 版本 | V1.0（2026-11-20 批准，本任务不修改） |
| CORE ID | CORE-007（主）；CORE-001 / CORE-015（支撑） |
| 项目 ID | Imperial-loop |
| Task ID / TaskRevision | 复审阻断项 RW-01（无独立 TaskRevision，按复审指令执行） |
| 当前人类主责 | 仓库所有者 |
| 执行 Agent 身份 | 开发 Agent（千巡） |
| 创建时间 / 更新时间 | 2026-11-25 / 2026-11-25 |

## 1. 目标与真实问题

- 用户问题：`transition_task(transition="begin_merge"/"merge")` 可在没有任何 `merge_records` 证据时把任务推进到 `merged`，绕过 `create_merge` 的交付、CI、刑部验收、M3 审批与自合并检查。
- 期望结果：任何路径都不能在缺少当前 Revision 有效合并依据时把任务推进到 `merged`；`merge_records` 仍是唯一正式合并依据。
- 为什么现在做：集中独立复审将 RW-01 列为关键合并门禁阻断项。
- 不做的后果：账本可记录虚假合并，后续构建/发布/验收链路建立在无效事实上。

## 2. 范围与非目标

### 2.1 本次范围

- `begin_merge` 与 `merge` 转换要求当前 Revision 存在有效 `merge_records`，并复用既有合并门禁校验。
- 新增 `merge_record_required` / `merge_evidence_invalid` / `merge_evidence_tampered` 拒绝码与负向测试。
- 补齐阶段 1 生命周期测试与 `stage1_checks.py` 中旧的直连合并路径，使其通过正式合并记录完成。
- 保持 `create_merge` 合法流程、Git 集成、迁移与状态机状态集合不变。

### 2.2 明确非目标

- 不修改 Master PRD、不新增 CORE、不改变 M1–M3 业务分级规则。
- 不把 `create_merge` 扩展为真实 Git/GitHub 写操作。
- 不替代产品刑部独立验收。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/service.py`：`TASK_TRANSITIONS` 的 `begin_merge` / `merge` 执行路径。
- `control_plane/cabinet.py`：新增当前合并依据校验，复用 `merge_sha256`。
- `control_plane/xingbu.py`：合并门禁增加“不强制 test_passed 生命周期”的校验模式。
- `tests/stage1`、`tests/stage2_cabinet`、`scripts/stage1_checks.py`：回归与负向测试。
- 无数据库迁移变更。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权、跨项目拒绝 | `merge` 仍仅 supreme/developer；项目成员校验不变 |
| 账本与状态语义 | 唯一事实源、TaskRevision 当前性 | 只认当前 Revision 的 `merge_records`，Revision 变更后旧记录失效 |
| Git 与合并 | 基线 SHA、M1–M3 分级 | 复用 `create_merge` 的 delivery/review/SHA/M3 校验与冻结快照 |
| 独立验收 | 工部不得自批 | 复用 `_gate_self_violation` 与刑部 review 证据 |
| 模型与额度 | 不新增付费调用 | 无模型调用 |
| GUI / 视觉 | 无界面改动 | 无 |
| 安全与隐私 | 最小权限、审计 | 拒绝写 `auth`/`merge.*` 审计；不记录密钥 |
| 资源硬限 | 不突破资源上限 | 无资源行为变化 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 既有 `merge_records.merge_sha256` 覆盖全部业务字段 | `[实测]` 阅读 `control_plane/cabinet.py` | 若字段不全，先补哈希字段并加迁移说明 |
| 合法流程为 `create_merge` → `begin_merge` → `merge` | `[实测]` 阶段 2 MVP E2E、阶段 4/5 测试 | 若客户端先 `begin_merge`，在 `begin_merge` 即拒绝并保持 `test_passed` 可恢复 |

## 5. 功能与流程

### 5.1 正常路径

1. 任务经测试/刑部验收进入 `test_passed`。
2. `create_merge` 校验 delivery、CI、刑部 review、SHA、M1–M3 与自合并限制，写入 `merge_records`。
3. `begin_merge` 校验当前 Revision 的合并记录仍有效，进入 `merge_pending`。
4. `merge` 再次校验同一合并依据，写入 `merged` 并记录事件。

### 5.2 失败与返工路径

- 缺少记录：`409 merge_record_required`，任务保持原状态，零 `merged` 写入。
- 记录与当前 Revision/delivery/review 不一致或门禁原因仍存在：`409 merge_evidence_invalid`，返回原因码。
- `merge_sha256` 与记录字段不一致：`409 merge_evidence_tampered`。
- 越权：沿用 `403 forbidden`，写审计，零状态变更。

### 5.3 异常恢复路径

- Revision 变更后旧合并记录失效；需对新 Revision 重新交付、验收并调用 `create_merge`。
- `begin_merge` 被拒绝时任务仍在 `test_passed`，可补建记录后重试。

## 6. 验收条件

- [x] 负向：无记录时 `begin_merge`/`merge` 均拒绝，任务不进入 `merged`。`[实测]` `tests/stage2_cabinet/test_merge_transition_gate.py::test_gate01`
- [x] 负向：缺失 delivery、CI、刑部验收、M3 审批均无法形成合并记录。`[实测]` `test_gate02`/`test_gate03`/`test_gate04`/`test_gate05`
- [x] 负向：测试员/Agent/Worker 调用合并转换 403。`[实测]` `test_gate08`
- [x] 负向：旧 Revision 记录、篡改 `merge_sha256` 被拒绝。`[实测]` `test_gate06`/`test_gate07`
- [x] 正常：`create_merge` 合法流程与阶段 2/4/5 E2E 不受影响。`[实测]` `test_gate09` 及阶段 2–7 回归
- [x] 回归：`python scripts/stage1_checks.py`、`python scripts/verify_stage0.py`、`python -m unittest discover -s tests -q`、阶段 1–7 pytest 全绿。`[实测]` 见 §7
- [x] 未修改 Master PRD、未新增迁移、未删除/skip 既有测试。`[实测]` `git diff --stat`

## 7. 验证回执（2026-11-25）

| 命令 | 结果 |
|---|---|
| `python scripts/stage1_checks.py` | PASS TEST-01…TEST-09 |
| `python scripts/verify_stage0.py` | 结果: PASS |
| `python -m unittest discover -s tests` | 25 tests OK |
| `python -m pytest tests/stage1` | 13 passed |
| `python -m pytest tests/stage2_cabinet/test_merge_transition_gate.py` | 9 passed |
| `python -m pytest tests/stage2* tests/stage3_*`（除 worker 网络用例） | 151 passed |
| `python -m pytest tests/stage4_* tests/stage5_* tests/stage6_* tests/stage7_*` | 139 passed |

环境限制（非本次改动引入，基线 `main` 同样复现）：

- `tests/stage1_worker` 27 个用例在 httpx 解析 `[::1]` 端口时报 `InvalidURL`。
- `tests/stage1_gui_v02` 2 个 DOM 用例因未安装 Playwright 报错。
