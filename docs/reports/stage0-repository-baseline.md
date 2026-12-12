# 项目仓库与工程基线报告

| 项目 | 内容 |
|---|---|
| 报告版本 | v1.0 |
| 日期 | 2026-11-20 |
| 阶段 | 阶段 0（预研验证） |
| 编写 | 哦鲸鲸（日常开发 Bot） |
| 依据 | Master PRD V1.0（2026-11-20 批准）、V3.2 详细设计、仓库实际状态 |
| 状态 | 远端 `origin/main` 已获取；v2 已推送（head `1db01db...`）；PR #1 open，未合并 |

## 0. 结论摘要

1. 工作目录 `<redacted-repo-root>` 初始只有 `Plan/` 与 `.codeartsdoer/`，**不是 Git 仓库**，没有源码、README、CI 或工程脚本 `[实测]`。
2. 两份 DOCX 基线可读、未修改；`Plan/README.txt` 明确“未经人工批准请勿修改文件内容” `[实测]`。
3. `origin/main` 已由大肥龙规划师在共享工作区获取：`git fetch origin main` 退出码 0，SHA `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`；`git ls-tree` 显示远端仅 `README.md` `[实测]`。
4. 远端 `README.md` 只有 `# Imperial-loop`；本分支保留该标题并合并阶段 0 内容，未覆盖远端已有信息 `[实测]`。
5. 本分支 `chore/stage0-bootstrap-v2` 从 `origin/main` 创建；本地孤立历史 `chore/stage0-bootstrap` 未带入、未 rebase、未 cherry-pick `[实测]`。
6. 远端缺少 `Plan/`；为使五份交付与验证完整，本分支加入批准 Plan 基线（原文件复制，SHA-256 与第 2.3 节一致）`[实测]`。
7. 阶段 0 最小结构、五份交付物、模板、验证脚本与测试已加入；默认验证零写入 `[实测]`。
8. 本会话当时尝试推送 `chore/stage0-bootstrap-v2` 被沙箱拦截；后续（2026-11-20 15:14 记录）共享工作区推送成功，远端 head = `1db01db16ed6e400ed39469105ece80a7b75433e`，PR #1 open、未合并 `[实测]`。
9. 未修改 `origin/main`、未强推、未改写历史、未删除远端资产 `[实测]`。

## 1. 核对范围与方法

只读核对：

- 工作区目录、文件大小、Git 状态
- `Plan/` 两份 DOCX 的可读性与内容结构
- GitHub 仓库可见性与最新提交
- 本机 Git/凭据/网络条件
- 现有工具与运行时

写入范围仅限：

- 新增阶段 0 工程文件
- 新增本报告与其他交付物
- 新增验证脚本、测试与证据目录

不写入 `Plan/` 的 DOCX，不修改 `.codeartsdoer/` 运行数据。

## 2. 工作区初始状态

### 2.1 目录

```text
<redacted-repo-root>\
├─ Plan\
│  ├─ README.txt
│  ├─ 朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx   (67,506 bytes)
│  └─ 朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx  (92,810 bytes)
└─ .codeartsdoer\
   ├─ mem-exp-config.json
   └─ skills\
```

`[实测]` 初始文件清单；无 `.git`、无 `package.json`、无 `pyproject.toml`、无 CI。

### 2.2 Git 状态

```text
$ git status
fatal: not a git repository (or any of the parent directories): .git
```

`[实测]` 初始目录不是 Git 仓库。后续阶段 0 变更在本地初始化独立仓库与工作分支（提交 SHA 见交付说明，不在本报告中伪造）。

### 2.3 基线文档

两份 DOCX 均可通过 ZIP/XML 提取文本：Master PRD 约 16,397 字符，V3.2 约 53,388 字符 `[实测]`。仅读取，不改写。

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx` | 67,506 bytes | `4370f8c4c908906349ef523155b767b5dcf905113df9ff32c29e119d465918ed` |
| `朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx` | 92,810 bytes | `1c016a2d2a3b949da37d5670b9a303a52256bbea34d12356c955870a5b469e6b` |

Master PRD 的关键约束：

- V1.0 于 2026-11-20 批准，是当前需求基线；V3.2 是详细设计背景，不是“已实现”证明 `[文档依据·未实测]`
- 阶段 0 只做预研验证；阶段 2 才做最小端到端研发闭环 `[文档依据·未实测]`
- 中央账本是唯一逻辑事实源；聊天、GUI、Worker 不各自创造第二套状态 `[文档依据·未实测]`
- 旧租约/旧 TaskRevision 不得覆盖新结果；工程证据链必须可追溯 `[文档依据·未实测]`

## 3. 远端仓库核实

### 3.1 可见性

| 检查 | 命令 / 来源 | 结果 | 等级 |
|---|---|---|---|
| 仓库 API | `GET https://api.github.com/repos/hayden726020/Imperial-loop` | 本会话 HTTP 404 | `[实测]` |
| fetch origin main | 大肥龙规划师在共享工作区执行，EXIT 0 | 取得 `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3` | `[实测]` |
| 远端树 | `git ls-tree -r --name-only origin/main` | 仅 `README.md` | `[实测]` |
| 远端 README | `git show origin/main:README.md` | 仅 `# Imperial-loop` | `[实测]` |

结论：`origin/main` 已获取并核实为 `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`，远端树仅 `README.md` `[实测]`。本会话直接调用 GitHub API 仍返回 404，这只能说明未认证 API 不可用，不能推断仓库私有、删除或改名 `[实测]`。远端 README 已人工合并，原 `# Imperial-loop` 信息保留 `[实测]`。

### 3.2 本机 Git/认证条件

| 检查 | 结果 | 等级 |
|---|---|---|
| `git --version` | `git version 2.54.0.windows.1` | `[实测]` |
| `gh --version` | `gh: command not found` | `[实测]` |
| 全局 `user.name` / `user.email` | 均为空 | `[实测]` |
| 系统级 `credential.helper` | `manager` | `[实测]` |
| Git Credential Manager | `2.7.3+5fa711...` | `[实测]` |
| `cmdkey /list` 中 GitHub 目标 | 未发现 | `[实测]` |
| 环境变量 `GITHUB_TOKEN` / `GH_TOKEN` | 不存在 | `[实测]` |
| SSH 密钥 | `~/.ssh/id_ed25519` 存在 | `[实测]` |
| SSH 到 GitHub | `ssh -T git@github.com` → 连接被关闭，未获得认证成功信息 | `[实测]` |
| `git ls-remote` / `git fetch` 直连 | 本会话被执行环境拦截；大肥龙规划师已在共享工作区 fetch 成功 | `[实测]` |

结论：当前会话没有直接网络 Git 权限，但共享工作区已有 `origin/main`，本分支已安全从该引用创建。SSH 密钥存在不等于已在 GitHub 注册；未做公钥比对或登录测试 `[待验证]`。本会话当时推送被沙箱拦截；后续共享工作区推送成功（远端 head `1db01db...`），PR #1 open、未合并。

### 3.3 阻塞说明

已完成：

- 通过共享工作区 `git fetch origin main` 获取 `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`
- 读取 `origin/main` 树与 README，确认远端仅 `README.md`
- 从 `origin/main` 创建 `chore/stage0-bootstrap-v2`，合并 README，应用阶段 0 文件与 Plan 基线
- 共享工作区推送 v2 成功，远端 head `1db01db16ed6e400ed39469105ece80a7b75433e`
- 创建 PR #1（open、base `main`、未合并）

尚未完成：

- 读取远端 CI 配置与 Issue 等其他元数据

因此：

- 远端当前仅 README，未发现其他 Bot 的远端文件；后续远端变更仍需 fetch 后核对 `[待验证]`
- 本地孤立历史包含敏感环境文本，未带入 v2；**禁止** rebase/cherry-pick/推送该历史 `[文档依据·未实测]`

## 4. 本地工程基线

### 4.1 目录结构

```text
.
├─ Plan/                         # 只读 DOCX 基线
├─ docs/
│  ├─ reports/                   # 阶段 0 报告（含审查修正记录）
│  ├─ plans/                     # 阶段 2 测试与验收方案
│  ├─ standards/                 # Git 协作规范
│  └─ templates/                 # 子 PRD 模板
├─ scripts/verify_stage0.py      # 阶段 0 自检（默认零写入）
├─ tests/test_stage0_artifacts.py# 标准库 unittest（tempfile 隔离）
├─ evidence/stage0/              # 证据说明（不追踪动态 JSON）
├─ .github/pull_request_template.md
├─ AGENTS.md
├─ README.md
├─ .gitignore
└─ .gitattributes
```

### 4.2 五份交付物

| 编号 | 交付物 | 路径 |
|---|---|---|
| 1 | 项目仓库与工程基线报告 | `docs/reports/stage0-repository-baseline.md` |
| 2 | DS Bot/DSH 技术可行性验证报告 | `docs/reports/stage0-dsbot-dsh-feasibility.md` |
| 3 | 本地开发环境与执行器验证报告 | `docs/reports/stage0-local-environment.md` |
| 4 | 阶段 2 MVP 测试与验收方案 | `docs/plans/stage2-mvp-test-acceptance-plan.md` |
| 5 | 阶段 0 未解决问题与风险清单 | `docs/reports/stage0-open-issues-risks.md` |

审查退回项的处理记录另见 `docs/reports/stage0-review-followup.md`，不计入五份交付物。

### 4.3 工程约束落点

| 要求 | 落点 | 状态 |
|---|---|---|
| 子 PRD 模板 | `docs/templates/sub-prd-template.md` | 已建立 `[实测]` |
| Agent 开发约束 | `AGENTS.md` | 已建立 `[实测]` |
| Git 协作规范 | `docs/standards/git-collaboration.md` | 已建立 `[实测]` |
| PR 模板 | `.github/pull_request_template.md` | 已建立 `[实测]` |
| 阶段 0 验证脚本 | `scripts/verify_stage0.py` | 已建立；默认零写入，显式 `--output-dir` 才输出证据 `[实测]` |
| 测试记录 | `evidence/stage0/README.md` | 说明生成方式；动态 JSON 不纳入追踪 `[实测]` |
| 审查运行证据 | `.runtime/stage0-review-evidence/`（本机、忽略） | 已归档原始快照；摘要见审查修正记录 `[实测]` |
| CI | 未建立 | `[需开发]` |

## 5. 资产保留与变更清单

### 5.1 保留

- `Plan/` 两份 DOCX：未修改、未覆盖、未改名；SHA-256 与第 2.3 节记录一致 `[实测]`
- `Plan/README.txt`：未修改 `[实测]`
- `.codeartsdoer/`：未修改 `[实测]`

### 5.2 新增

- 工程说明、Agent 约束、Git 规范、PR 模板、子 PRD 模板
- 五份阶段 0 交付物
- 审查修正记录、远端接入记录与证据说明
- 默认零写入的验证脚本与 tempfile 隔离测试
- 批准 Plan 基线（远端缺失，按原文件复制）

### 5.3 清理

- 核对 DOCX 时临时生成的 `Plan/master_prd.txt`、`Plan/v3_2_design.txt` 已删除，避免把派生文本混入基线目录；DOCX 原件未受影响 `[实测]`
- 已移除被追踪的动态 `evidence/stage0/latest.*` 与快照；验证脚本默认不再写证据，只在显式 `--output-dir` 时输出 `[实测]`
- 审查运行留下的 `latest.*` 覆盖版与两份未跟踪快照已辨明来源，原始文件归档到主工作区 `.runtime/stage0-review-evidence/`（本机、被忽略），未带入本分支；摘要见审查修正记录 `[实测]`

### 5.4 历史敏感信息

- 本地孤立分支 `chore/stage0-bootstrap` 的提交 `6955adb`、`5df5dcd`（**未带入本分支**）包含本机用户名路径、SSH 别名/内网地址等敏感信息；本分支文件已脱敏 `[实测]`。
- 该孤立历史包含 `Plan/` 原件与敏感环境文本，**绝不可推送**；不得擅自改写、删除或强推历史 `[文档依据·未实测]`。
- 本分支从 `origin/main` 创建，未 rebase、未 cherry-pick 孤立历史；后续也不得推送该历史 `[实测]`。

## 6. 验证记录

默认检查（零写入，不得改变工作区）：

```powershell
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

显式生成证据（输出目录被 `.gitignore` 忽略）：

```powershell
python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence
```

结果要求：

- 默认 `verify_stage0.py` 退出码 0，且 `git status --porcelain` 前后一致
- unittest 使用 `tempfile`，不在仓库写证据
- 显式输出目录包含 `latest.json`、`latest.md` 与带时间戳快照，内容已脱敏
- 任一检查失败，不得将本报告状态改为“完成”

## 7. 与阶段 2 的关系

本报告只证明：

- 本地有可审查的工程骨架、模板和自检
- `origin/main` 已获取为 `b345caf...`，v2 已从该提交创建并合并远端 README
- 阶段 0 文件与 Plan 基线已加入 v2，默认自检通过

本报告**不证明**：

- 已有中央任务账本、Worker、租约、Git Worktree、刑部验收或 GUI 中台
- 已满足阶段 2 任一门禁
- PR #1 已合并或已通过所有者最终验收
- 远端未来仍可能出现其他 Bot 的改动

## 8. v2 接入记录与后续

已完成：

1. 共享工作区获取 `origin/main` = `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`。
2. 从该提交创建 `chore/stage0-bootstrap-v2` 独立 worktree。
3. 人工合并远端 `README.md`，保留原 `# Imperial-loop` 标题与信息。
4. 应用已脱敏的阶段 0 文件；远端缺少 `Plan/`，按原基线复制批准 DOCX 与 README。
5. 运行默认验证与测试，确认工作区干净（结果见接入记录）。

最终状态（2026-11-20 15:14 记录）：

6. 共享工作区已推送 `chore/stage0-bootstrap-v2`，远端 head `1db01db...`；本会话当时 push 曾被沙箱拦截。
7. PR #1 已创建（open、base `main`、未合并），等待所有者审核；**不自行合并**。
8. 在 PR 中说明：远端 README 已合并、Plan 基线已加入、孤立历史未推送、历史敏感信息未带入。
9. **不要**把当前孤立提交 rebase/cherry-pick 到 `origin/main`，不要推送孤立历史。

## 9. 证据索引

- `evidence/stage0/README.md`：默认零写入与显式证据输出的说明
- `docs/reports/stage0-review-followup.md`：审查退回项处理与复测记录
- `.runtime/stage0-review-evidence/`（本机、忽略）：审查运行原始快照归档
- 本报告引用的命令输出来自当前会话的实际执行记录；被拒绝或超时的命令已标注，不补写结果。