# Git 协作规范

适用：Imperial-loop 阶段 0 及后续阶段。目标是把“代码提交、独立验收、受控合并”与“任务声称完成”分开，避免多人、多 Agent、多机器互相覆盖。

## 1. 基线

- 远端：`https://github.com/hayden726020/Imperial-loop`
- 默认分支：`main`，视为受保护分支
- 当前本地审查分支：`chore/stage0-bootstrap`（孤立根历史，**不可推送**）
- 远端接入分支：`chore/stage0-bootstrap-v2`（从 `origin/main` 创建，仅应用阶段 0 必要文件）
- 当前仓库可见性与认证状态见 [仓库基线报告](../reports/stage0-repository-baseline.md)；在获得合法写权限前，只允许本地提交，不得推送或创建 PR

## 2. 分支模型

| 分支 | 用途 | 合并目标 |
|---|---|---|
| `main` | 稳定基线，只接受经过审查的合并 | — |
| `chore/stage0-bootstrap` | 阶段 0 工程初始化 | 审查后合入 `main`（阶段 0 不自行合并） |
| `feat/<task-id>-<slug>` | 新功能或正式任务 | `main`（按 M 级审批） |
| `fix/<bug-id>-<slug>` | Bug 修复 | `main`（按 M 级审批） |
| `docs/<slug>` | 文档与模板 | `main`（M1） |
| `chore/<slug>` | 工具、CI、维护 | `main`（M1/M2） |

规则：

- 不直接向 `main` 提交；不在 `main` 上做实验性改动。
- 一任务一分支；分支名包含可追溯的 Task/Bug ID（有则必填）。
- 分支从最新 `main` 创建；开工前先同步，避免基于过期基线。
- 阶段 0 的验证只针对文档、脚本与模板，不代表阶段 2 的合并门槛已经满足。

## 3. 提交规范

格式：

```text
type(scope): summary

Body:
- 关联：CORE-xxx / Task ID / TaskRevision
- 变更：改了什么，为什么
- 验证：实际命令、退出码、关键结果
- 证据：报告或 evidence/ 路径
```

`type` 使用 `feat`、`fix`、`docs`、`test`、`chore`、`refactor`。`scope` 使用模块或目录名，如 `stage0`、`docs`、`scripts`。

要求：

- 一个提交只表达一个逻辑变更，便于独立审查和回滚。
- 提交前检查 `git diff --check` 与 `git status`；不提交生成物、缓存、密钥或本地临时文件。
- 不修改作者信息；不伪造他人签名。
- 不 amend 已推送的提交；需要修正时追加新提交。
- 提交信息中的“完成”必须与证据一致；未执行的能力写“未验证”。

## 4. PR 流程

1. 推送工作分支（仅在确认具备写权限时）。
2. 按 [PR 模板](../../.github/pull_request_template.md) 填写摘要、关联需求、变更、验证、证据、风险和回滚。
3. 请求独立审查；作者不得自批。阶段 2 起，工程变更还必须经过刑部独立验收。
4. 审查者以只读方式核对 diff、命令输出和证据；不以聊天自述代替。
5. 阶段 0 只创建 PR，不合并；合并由有权限的人在门禁满足后执行。

PR 必备内容：

- 关联 CORE/Task/Revision（阶段 0 可用“阶段 0 初始化”）
- 实际执行的验证命令与结果
- 未验证项与阻塞
- 对其他 Bot/成员改动的影响说明
- 是否触碰 `Plan/`、权限、密钥、发布或 `main`

## 5. 同步、冲突与历史

- 正常分支同步优先使用 `git fetch` + `git rebase origin/main`，保持线性历史；不得用合并提交掩盖未审查的并发改动。
- **例外**：当前 `chore/stage0-bootstrap` 是孤立根历史，包含 `Plan/` 原件和敏感环境文本，不能 rebase 到 `origin/main`，也不能推送；接入必须按第 7 节从 `origin/main` 新建分支。
- 冲突处理原则：先辨明双方意图，保留双方有效改动；不整文件覆盖，不删除他人新增内容。
- 禁止 `git push --force`、`git push --force-with-lease` 到 `main` 或其他共享分支。
- 禁止用本地新历史替换远端历史；若本地与远端无共同祖先，先取得远端历史并重新落盘，不得强行推送。
- 其他 Bot 的工作分支不得删除或重置；需要协调时先发消息说明影响。

## 6. 远端不可达时的处理

当认证、网络或仓库可见性导致无法 fetch/push 时：

1. 停止重复尝试，记录命令、报错和时间。
2. 在本地分支完成可离线交付的内容，提交独立 Commit。
3. 在交付说明与风险清单中明确“未推送、未创建 PR”及其原因。
4. 获得合法凭据后，先 `fetch` 远端 `main`，核对已有文件和提交；不要 rebase 当前孤立根提交。
5. 从 `origin/main` 新建接入分支，仅应用脱敏后的阶段 0 必要文件；禁止直接强推、禁止推送孤立历史。
6. 不把本地提交 SHA 冒充远端提交 SHA。

## 7. 孤立历史接入流程

当前本地历史不能直接推送。获得合法访问后：

```powershell
git fetch origin main
git rev-parse origin/main
git switch -c chore/stage0-bootstrap-v2 origin/main
```

然后只复制/应用阶段 0 必要文件（报告、模板、脚本、测试、README、AGENTS 等）。若远端已有 `Plan/` 原件，不重复添加、不改写。不要执行：

- `git rebase origin/main` 当前孤立根提交
- `git cherry-pick` 当前孤立历史
- `git push` 当前 `chore/stage0-bootstrap`
- 任何形式的 force push

接入分支通过默认零写入检查后，再创建 PR；阶段 0 不合并。

## 8. 与合并/发布分级的关系

- 阶段 0 的文档与脚本属于低风险变更，可参照 M1 审查，但**不因此获得**阶段 2 的自动合并授权。
- 阶段 2 起，M1/M2/M3 与 R0–R3 按 Master PRD 第 7 章执行；M3/R3 必须有有效治理审批。
- 任何阶段都不得用“CI 绿色”替代独立刑部验收、真实构建或真实复测。

## 9. 检查清单

提交前：

- [ ] 工作分支正确，未直接改 `main`
- [ ] `Plan/` 原件未被修改，SHA-256 与基线记录一致
- [ ] 没有密钥、Token、个人凭据、用户目录、SSH 别名或内网地址
- [ ] 已运行 `python scripts/verify_stage0.py`（默认零写入）
- [ ] 已运行 `python -m unittest discover -s tests -v`（tempfile 隔离）
- [ ] 必检命令后 `git status --porcelain` 为空
- [ ] 证据与未验证项已记录
- [ ] 未推送当前孤立历史、未合并、未修改权限
- [ ] 接入时从 `origin/main` 新建分支，不 rebase 孤立根提交