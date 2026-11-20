# 阶段 0 证据目录

本目录只保留证据生成说明，不追踪动态 JSON。默认验证命令必须零写入。

## 默认检查

```powershell
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

- 默认自检只读工作树与本机工具，不写任何文件。
- 测试使用 `tempfile` 隔离，不在仓库生成快照。
- 两条命令后 `git status --porcelain` 应为空。

## 显式证据输出

需要可复查证据时，显式指定输出目录：

```powershell
python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence
```

输出目录会生成 `latest.json`、`latest.md` 与带时间戳快照；`.runtime/` 被 `.gitignore` 忽略，不污染追踪文件。输出中的本机用户名、用户目录、主机名、SSH 别名与内网地址会脱敏。

## 审查运行证据

审查复跑曾覆盖过旧的 `latest.*` 并生成未跟踪快照。原始文件已归档到 `.runtime/stage0-review-evidence/`（本机、忽略），处理摘要见 [审查修正记录](../../docs/reports/stage0-review-followup.md)。本目录不再保留会被默认命令覆盖的动态证据。

## 约定

- 证据只记录本机可观察事实；未执行或失败的项目应保留失败信息，不得篡改。
- 不写入密钥、Token、Cookie、密码、私钥、用户名路径、SSH 别名或内网地址。
- 环境快照只检查工具是否存在与版本，不执行模型调用，不产生费用。
- 动态证据不作为产品能力已实现的证明。