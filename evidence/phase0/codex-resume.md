# Codex Session 轮转（resume）最小有界真实调用证据

- 日期：2026-11-27（本机本地时约 06:02，UTC 约 12:02）
- 通道：`codex-cli 0.171.0-alpha.13.2`，登录态 `Logged in using ChatGPT`（复用 [codex-live-call.md](./codex-live-call.md) 已核验的同一通道）
- 目的：验证 Codex CLI 的 Session 轮转/续跑（resume）能力，属 P0-PROBE 真实模型调用门禁；经所有者 2026-11-27 授权一次 resume 调用。

## 命令 `[实测]`

```
codex exec resume --last --json --skip-git-repo-check \
  -c model_reasoning_effort=low -c sandbox_mode=read-only \
  -o <redacted-tmp>/codex-resume-20261127-060217/last-message.txt \
  "Reply with exactly the word RESUME_OK and nothing else."
```

- 退出码：`0`
- 末条输出：`RESUME_OK`（精确符合约束）

## 真实用量（events.jsonl `turn.completed`）`[实测]`

| 字段 | 值 |
|---|---|
| input_tokens | 454421 |
| cached_input_tokens | 286976 |
| cache_write_input_tokens | 0 |
| output_tokens | 867 |
| reasoning_output_tokens | 9 |

- 未见 429 / quota / rate-limit。
- `thread.started` 的 `thread_id` = `01a21c92-6f37-70c0-a9e3-1fd938760b2a`：该线程为此前探针中一度挂起、未返回事件流的既有 session，`resume --last` 成功接管并续跑出结果，因此本次同时验证了「既有线程可被 resume 接管并完成回合」与「曾挂起线程亦可被接管」。input 454421 / cached 286976 仅支持「resume 时既有上下文被载入」的推断，不能证明此前对话的具体内容被保留。
- 模型切换警告 `[实测]`：当时事件流记录了本回合执行模型由 `gpt-6-astra` 切换至 `gpt-6-sol` 的警告。原始 events.jsonl 为本团队探针自有临时产物、未入库仓库但并未缺失（SHA-256 与字节数见下节），2026-11-27 已只读复核原始事件字节（UTF-16 编码 5 行，未访问私人 rollout）：`item_0` 错误项原文为 "This session was recorded with model gpt-6-astra but is resuming with gpt-6-sol. Consider switching back to gpt-6-astra as it may affect Codex performance."，同文件内 `thread_id` 与 `turn.completed` 用量事件与本节记录相互印证，与 Grok 独立复审所载事件描述一致。

## 证据文件（临时目录未入库，仅脱敏记录）

原始产物位于 `<redacted-tmp>/codex-resume-20261127-060217/`：

| 文件 | SHA-256 | 字节 |
|---|---|---|
| last-message.txt | `0ef96e0749edaa6618e8941b37f323a2c9384a0933c3bae040230d424d14c92d` | 9 |
| events.jsonl | `f8736cc640c14cb28809a43a07f0ff6415649e608570b3a722da1d14e426c980` | 1200 |

## 结论与限制

- `[实测]`（2026-11-27 收窄口径）：resume 入口可接管既有线程（含曾挂起线程）并完成一个回合，退出码 0、末条输出精确符合约束。`[实测]` 仅限此范围：CLI 接管与回合完成，不代表更完整的 Session 轮转能力。
- `[待验证]`：既有上下文的具体内容保留（input/cached 用量只支持「上下文被载入」推断，无法证明此前对话内容在续跑后仍被使用）；完整 Session 轮转能力（单机范围）仍待系统实测。
- `fork` 为未实测的可选 CLI 子命令：仅在 `codex exec --help` 帮助输出中确认存在、从未实际调用，不列为 Phase0 必检。
- 多设备会话连通/同步为独立验证项：单设备环境无第二台授权设备，所有者裁决暂不验证，不并入单机轮转门禁。
- 仍 `[待验证]`：预算硬上界强制生效、Codex 侧取消/进程树终止；本条为单样本，持续可用性不因单次成功而外推。