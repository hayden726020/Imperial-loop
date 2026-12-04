# Codex 最小有界真实模型调用实测

- 日期：2026-11-27
- 结论标签：`[实测]`
- 通道：Codex CLI `codex-cli 0.171.0-alpha.13.2`；`codex login status` 报告 `Logged in using ChatGPT`（EXIT=0）
- 结论：真实模型调用成功，退出码 0，模型生成 `OK`，并取得真实 token 用量。

## 命令（脱敏）

```
codex exec --json -s read-only --skip-git-repo-check -c model_reasoning_effort=low -o <tmp>/last-message.txt 'Reply with exactly the word OK and nothing else.'
```

在隔离临时目录内运行；提示为 8 词硬约束，read-only 沙盒，未要求模型执行任何命令。

## 结果

- 退出码：`0`
- 模型末条输出：`OK`
- JSONL 事件 `turn.completed` 用量（真实计量）：
  `input_tokens=27063, cached_input_tokens=7168, cache_write_input_tokens=0, output_tokens=5, reasoning_output_tokens=0`
- 口径说明：`input_tokens` 含 Codex agent 系统/工具上下文（非仅 8 词提示）；`output_tokens=5` 为实际生成 `OK`；`reasoning_output_tokens=0` 符合 `model_reasoning_effort=low`。
- 429 / quota / rate-limit：未出现。

## 证据文件（临时目录，未入库）

- `last-message.txt` SHA-256 `565339bc4d33d72817b583024112eb7f5cdf3e5eef0252d6ec1b9c9a94e12bb3`
- `events.jsonl`（12 行，1902 B）SHA-256 `c0605bb177dce499152c9303c62a70401cad49e55fae66ff025aea6d042828f6`

## 边界

- 单次最小调用，证明当前 Codex ChatGPT 通道可发起真实调用并回报真实用量；不代表持续可用性、预算强制生效、Session 轮转或多设备连通。
- 本版本 CLI 无输出 token 上界配置键（`model_max_output_tokens` / `model.max_output_tokens` / `max_output_tokens` 均被 `--strict-config` 拒绝，官方 config-reference 无该键），强制输出 token 上界需另法实现。
- 预算强制上界、Session 轮转、多设备仍 `[待验证]`。