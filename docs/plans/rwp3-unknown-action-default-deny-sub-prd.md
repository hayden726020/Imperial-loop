# RW-P3 未注册动作默认拒绝 · 子 PRD

## 0. 文档控制

| 字段 | 内容 |
|---|---|
| 子 PRD 版本 | v1.0 |
| 状态 | 已通过独立复审并随 [PR #29](https://github.com/hayden726020/Imperial-loop/pull/29) 合入 `main`，状态 `review_passed / merged / verified`；见 [历史缺陷修复最终收口报告](../reports/historical-defects-final-closure.md) |
| Master PRD 版本 | V1.0（2026-11-20 批准，本任务不修改） |
| CORE ID | CORE-001（权限与审计基线，支撑） |
| 项目 ID | Imperial-loop |
| Task ID / TaskRevision | 复审阻断项 RW-03 后续权限防御项（无独立 TaskRevision） |
| 当前人类主责 | 仓库所有者 |
| 执行 Agent 身份 | 开发 Agent（千巡） |
| 创建时间 / 更新时间 | 2026-11-25 / 2026-11-25 |

## 1. 目标与真实问题

- 用户问题：`LedgerService._authorize` 对 `ACTION_ROLES` 中不存在的动作键采取“放行”语义（`allowed is None` 时跳过角色检查），新增调用点若忘记注册动作会产生静默授权漏洞。
- 期望结果：未注册动作一律拒绝（403 + `auth.forbidden` 审计），现有已注册动作行为不变。
- 为什么现在做：集中独立复审第三优先级要求默认拒绝未注册动作并补负向测试。
- 不做的后果：后续开发遗漏注册即可绕过角色/项目角色检查。

## 2. 范围与非目标

### 2.1 本次范围

- `_authorize` 在 `ACTION_ROLES` 未命中时调用 `_deny(..., "action is not registered")`。
- 新增负向测试：未知动作键对 supreme/developer 均 403，写审计；已注册动作仍可授权。

### 2.2 明确非目标

- 不修改 `ACTION_ROLES` 的既有角色集合、不新增业务动作。
- 不改变 `_authorize_transition`（`TRANSITION_ROLES` 已默认拒绝）。
- 不修改 Master PRD、不新增迁移。

### 2.3 受影响模块 / 接口 / 数据

- `control_plane/service.py`：`_authorize`。
- `tests/stage1/`：新增默认拒绝测试。
- 无 API 路径、响应结构或数据库结构变化。

## 3. 继承约束

| 约束类别 | 继承内容 | 本任务如何满足 |
|---|---|---|
| 权限与项目隔离 | 执行点鉴权 | 未知动作在角色检查前直接拒绝 |
| 审计 | 拒绝写 `auth.forbidden` | 复用 `_deny` 审计 |
| 兼容性 | 既有 96 个使用中的动作键 | 逐一比对全部仍在 `ACTION_ROLES` 中 |

## 4. 依赖与假设

| 依赖 / 假设 | 当前证据等级 | 不成立时的处理 |
|---|---|---|
| 所有 `_authorize` 调用点动作键均已注册 | `[实测]` 脚本比对 96 个字面量，缺失 0 | 若发现缺失，补注册而非放宽默认拒绝 |
| 动态传入的动作键来自已注册字面量 | `[实测]` `_recover_idempotency` / `list_knowledge_entries` 调用点 | 同上 |

## 5. 功能与流程

### 5.1 正常路径

1. 已注册动作：沿用原有角色/项目成员/项目角色检查。
2. 未注册动作：立即 `403 forbidden`，审计 `auth.forbidden`，`reason="action is not registered"`、`attempted_action=<key>`。

### 5.2 失败与返工路径

- 未来新增调用点遗漏注册：测试或手工调用即 403，暴露而非静默放行。

## 6. 验收条件

- [ ] 未知动作键对 supreme、developer 均 403 并写审计。
- [ ] 已注册动作（如 `task.read`）对合法成员仍授权。
- [ ] 既有阶段 1–7 回归通过。

## 7. 验证回执（2026-11-25）

| 命令 | 结果 |
|---|---|
| `python -m pytest tests/stage1/test_authz_default_deny.py` | 3 passed |
| `python scripts/stage1_checks.py` | PASS TEST-01…TEST-09 |
| `python scripts/verify_stage0.py` | 结果: PASS |
| `python -m unittest discover -s tests` | 25 tests OK |
| `python -m pytest tests/stage1 tests/stage2* tests/stage3_*` | 135 passed |
| `python -m pytest tests/stage4_* tests/stage5_* tests/stage6_* tests/stage7_*` | 139 passed |

动作键比对：`control_plane/*.py` 中 96 个 `_authorize` 字面量键全部存在于 `ACTION_ROLES`（缺失 0）。
