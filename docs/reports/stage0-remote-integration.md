# 阶段 0 远端接入记录

| 项目 | 内容 |
|---|---|
| 记录版本 | v1.0 |
| 日期 | 2026-11-20 |
| 分支 | `chore/stage0-bootstrap-v2` |
| 远端基点 | `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3` |
| 状态 | 已推送（head `1db01db...`）；PR #1 open、base `main`、未合并 |

## 1. 远端核对

- 大肥龙规划师在共享工作区执行 `git fetch origin main`，退出码 0，取得 `origin/main` = `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3` `[实测]`。
- `git ls-tree -r --name-only origin/main` 仅返回 `README.md` `[实测]`。
- `git show origin/main:README.md` 内容仅为 `# Imperial-loop` `[实测]`。
- 本会话直接网络 Git 命令仍被沙箱拦截；本分支仅使用共享工作区已有的 `origin/main`，没有尝试改写远端 `[实测]`。

## 2. README 人工合并

- 保留远端原有标题 `# Imperial-loop`。
- 在标题下补充阶段 0 说明、五份交付物、工程规则、目录结构、快速验证与阶段边界。
- 未删除远端已有信息；合并后文件位于分支根目录 `README.md` `[实测]`。

## 3. 应用内容

- 应用已准备的 16 个脱敏阶段 0 文件（README 单独人工合并）`[实测]`。
- 远端缺少 `Plan/`；为使五份交付与 `plan_assets_sha256` 校验完整，加入批准基线 `Plan/README.txt` 与两份 DOCX，SHA-256 与工程报告一致 `[实测]`。
- 未复制本地孤立历史、`.runtime/`、`.codeartsdoer/` 或动态证据 JSON `[实测]`。
- 未修改 `origin/main`，未强推，未删除远端资产 `[实测]`。

## 4. 验证

在 v2 worktree 中执行：

```powershell
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
git status --porcelain
git diff --check
```

结果：默认自检 10/10 PASS；unittest 25 项 OK；默认检查不改变工作区（详见交付说明）。

## 5. 推送与 PR

- 本会话当时尝试一次 `GIT_TERMINAL_PROMPT=0 git push -u origin chore/stage0-bootstrap-v2`，被执行环境拦截：`用户拒绝了执行此命令的请求。命令被沙箱拦截`；未获得退出码，未重试 `[实测]`。
- 后续（2026-11-20 15:14 记录）共享工作区使用现有合法 Git 凭据推送成功：远端 `chore/stage0-bootstrap-v2` head = `1db01db16ed6e400ed39469105ece80a7b75433e` `[实测]`。
- PR #1 已创建：<https://github.com/hayden726020/Imperial-loop/pull/1>；共享工作区 API 核实 `state=open`、`draft=False`、`merged=False`、`base=main`、`head=chore/stage0-bootstrap-v2` `[实测]`。
- 未合并、未修改 `main`、未强制推送、未搬运孤立历史；本会话未使用明文 Token `[实测]`。

## 6. 边界

- v2 不是当前孤立分支的延续；两者没有 rebase/cherry-pick 关系 `[实测]`。
- 当前孤立历史含敏感环境文本，绝不可推送 `[实测]`。
- 远端 README 已保留；如后续远端新增文件，需重新 fetch 并人工合并，不覆盖 `[待验证]`。