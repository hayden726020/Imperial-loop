# 阶段 0 审查修正记录

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 日期 | 2026-11-20 |
| 阶段 | 阶段 0（预研验证） |
| 触发 | 哈基米只读独立审查未通过，任务退回修正 |
| 处理人 | 哦鲸鲸（日常开发 Bot） |
| 结论 | 四项阻断已处理；v2 已从 `origin/main` 创建并本地验证；本会话当时未推送；后续共享工作区已推送 `1db01db...` 并创建 PR #1（open） |

## 1. 退回项与处理

| 编号 | 审查阻断项 | 处理 | 证据 |
|---|---|---|---|
| 1 | 验证脚本与 unittest 会覆写已追踪 `evidence/stage0/latest.*`、生成未跟踪快照；`5df5dcd` 的 `latest.json` 记录旧 HEAD 与脏状态 | 默认零写入；只有 `--output-dir` 显式输出；测试使用 `tempfile`；移除追踪的动态 JSON；增加“默认不改变工作区/不写证据”的断言 | `scripts/verify_stage0.py`、`tests/test_stage0_artifacts.py`、`evidence/stage0/README.md` `[实测]` |
| 2 | 报告含“实测+推断”等非标准复合标签；未认证 404 与沙箱拦截被推断为私有/删库；未记录 `main` SHA；孤立根提交不能直接 rebase | 标签统一为五类；404 只写“本会话 API 不可用”；记录 `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3` 并说明共享工作区已 fetch；接入改为从 `origin/main` 建 v2、仅应用必要文件 | 仓库基线报告第 3、8 节；风险清单 R-01/R-02 `[实测]` |
| 3 | Codex/Claude 版本与 help 未复测；DSH `runtime.json` 路径错误 | PowerShell 复测 Codex `0.169.0-alpha.11.1`、Claude `2.1.143`，均退出码 0；记录 `exec`/`-p --print` 等参数；补服务商×套餐×执行器许可矩阵；更正 runtime 路径为 `primary-runtime/runtime.json` | 本地环境报告第 3 节；DSH 报告第 2.1、9 节 `[实测]` |
| 4 | 文档含内网 IP、SSH 别名、用户名/本机路径；扫描范围不足；缺 DOCX SHA、相对链接与标签校验；阶段 2 方案缺 NEG-12/A-08/返工回归 | 当前文件脱敏；说明历史敏感信息不可推送；扫描扩展到脚本/测试/证据；加入 DOCX SHA、相对链接、五类标签校验；补充 NEG-12、A-08、B-03/B-04 完整回归 | 本记录第 4/5 节；验证脚本与测试 `[实测]` |

## 2. 审查运行证据辨明

- 审查复跑在 13:51 执行了旧版脚本，覆盖了工作树中的 `latest.json`/`latest.md`，并生成两份未跟踪快照；当时 HEAD 为 `5df5dcd`，结果为 PASS，但 `git status` 显示脏状态 `[实测]`。
- 这些是审查运行产生的动态证据，不是其他 Bot 的源代码改动。原始文件已归档到 `.runtime/stage0-review-evidence/`（本机、`.gitignore` 忽略），未回退任何他人改动 `[实测]`。
- 动态 JSON 不再纳入追踪；工作树只保留本说明与 [证据目录说明](../../evidence/stage0/README.md)。默认验证不会再生成未跟踪文件 `[实测]`。

## 3. 执行器复测

PowerShell 实测，不调用模型：

```text
codex-cli 0.169.0-alpha.11.1
CODEX_VERSION_EXIT=0

2.1.143 (Claude Code)
CLAUDE_VERSION_EXIT=0
```

- Codex `--help` / `exec --help` 存在：`exec`、`review`、`-m/--model`、`-s/--sandbox`、`-a/--ask-for-approval`、`-C/--cd`、`--json`、`--skip-git-repo-check`、`--ephemeral`、`-o/--output-last-message` `[实测]`。
- Claude `--help` 存在：`-p/--print`、`--output-format`、`--input-format`、`--model`、`--fallback-model`、`--permission-mode`、`--allowedTools`、`--max-budget-usd`、`--no-session-persistence` `[实测]`。
- 参数存在不等于许可允许；认证、真实非交互任务、模型固定、额度读取、跨机/多人许可仍未验证 `[待验证]`。

## 4. 脱敏与历史

- 当前工作树文档、脚本输出与证据说明已移除本机用户名路径、SSH 别名与内网地址；脚本对环境输出做运行时脱敏 `[实测]`。
- 原提交 `6955adb`、`5df5dcd` 的历史对象仍含上述敏感文本；**孤立历史绝不可推送**，不擅自改写或删除历史 `[实测]`。
- 接入远端时必须从 `origin/main` 新建 `chore/stage0-bootstrap-v2`，仅应用脱敏后的阶段 0 文件；不 rebase/cherry-pick 当前孤立历史 `[需开发]`。
- 详细步骤见 [Git 协作规范](../standards/git-collaboration.md) 第 7 节与 [仓库基线报告](stage0-repository-baseline.md) 第 8 节。

## 5. 阶段 2 方案补充

- `NEG-12`：Worker 超过 CPU/RAM/磁盘/并发硬限时拒绝启动或排队，资源不超售 `[文档依据·未实测]`。
- `A-08`：群聊中仅内阁以 AI 身份对外正式发言；下级 Agent 事件只在中台/账本呈现 `[文档依据·未实测]`。
- `B-03`/`B-04`：返工修复后执行受影响模块与既有回归集，刑部新实例复验同样执行完整回归，不能只复跑失败用例 `[文档依据·未实测]`。

## 6. 验证记录

本次修正实际执行：

```powershell
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence
git status --porcelain
```

修正期间结果：

- 默认自检 10/10 PASS，退出码 0；默认运行未生成或修改 `evidence/stage0` 文件 `[实测]`。
- 第二轮 unittest 17 项全部通过；第三轮扩展后 25 项通过，退出码 0；测试使用 `tempfile`，不写仓库证据 `[实测]`。
- 显式输出到 `.runtime/stage0-evidence` 成功，结果 PASS；输出中的用户目录、用户名、主机名、SSH 别名与内网地址已脱敏 `[实测]`。

上述命令在提交前运行；提交后会再次运行并确认 `git status --porcelain` 为空，最终结果见交付说明。若任一项失败，本记录不得标记为完成。

## 7. 剩余风险

- 共享工作区已 `git fetch origin main`（EXIT 0），`origin/main` = `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`；远端仅 `README.md`；v2 已从该提交创建 `[实测]`。
- DSH 插件/消息/会话 API、中央主机、Worker、断电恢复、订阅许可与额度仍未验证 `[待验证]`。
- 历史敏感信息只存在于未推送的孤立 `chore/stage0-bootstrap` 分支，**不在 v2** `[实测]`。
- v2 本地提交 `7bcaf8e...`；本会话当时 push 被沙箱拦截。后续（2026-11-20 15:14 记录）共享工作区推送成功，远端 head `1db01db...`，PR #1 open、未合并 `[实测]`。

## 8. 审查入口

- [项目仓库与工程基线报告](stage0-repository-baseline.md)
- [DS Bot / DSH 技术可行性验证报告](stage0-dsbot-dsh-feasibility.md)
- [本地开发环境与执行器验证报告](stage0-local-environment.md)
- [阶段 2 MVP 测试与验收方案](../plans/stage2-mvp-test-acceptance-plan.md)
- [阶段 0 未解决问题与风险清单](stage0-open-issues-risks.md)
- [Git 协作规范](../standards/git-collaboration.md)
- [PR 模板](../../.github/pull_request_template.md)

## 9. 第三轮复审补充（2026-11-20）

- 恢复并完善 `SECRET_PATTERNS`：GitHub PAT（`ghp_`、`github_pat_`）、`gh[opsur]_`、AWS `AKIA`、`sk-`、Slack `xox`、私钥头/块、Bearer 凭据；`redact` 同步移除，测试用片段构造模拟样例，不写入真实凭据 `[实测]`。
- 统一脚本与单测扫描范围：`.github`、根目录文本配置（`.gitignore`、`.gitattributes` 及常见配置）、`Plan/README.txt`、`docs/`、`scripts/`、`tests/`、`evidence/`；测试直接复用 `text_files_for_scan` `[实测]`。
- 新增行为级负向测试：临时 fixture 中的断链、非法标签、DOCX 篡改、模拟 token/私钥头必须使对应检查失败；默认验证与测试仍零写入 `[实测]`。
- 修正 `docs/standards/git-collaboration.md` 第 74 行错引节号，改为“第 7 节”；环境报告中的 WSL 发行版名已脱敏 `[实测]`。
- 第三轮最终验证：默认自检 10/10 PASS（EXIT 0）；unittest 25 项 OK（EXIT 0）；模拟凭据逐个触发扫描失败；默认验证与负向 fixture 均零写入 `[实测]`。