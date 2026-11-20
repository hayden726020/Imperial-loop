# 本地开发环境与执行器验证报告

| 项目 | 内容 |
|---|---|
| 报告版本 | v1.0 |
| 日期 | 2026-11-20 |
| 阶段 | 阶段 0（预研验证） |
| 机器 | Windows 11 家庭版 中文版，x64 |
| 结论 | 文档/脚本/Git 可做；执行器接入与容器隔离尚未就绪；中央/Worker 未实测 |

## 0. 结论摘要

1. 本机具备 Python 3.14、Node 24.15、npm 11.12、Java 17、Git 2.54、Android `adb`，可进行阶段 0 的脚本、文档与基础 Git 操作 `[实测]`。
2. **Docker 未安装**，因此“容器化隔离执行”在当前机器上不可用 `[实测]；[暂不可行]`。
3. Codex CLI 在 PowerShell 中复测：`codex-cli 0.169.0-alpha.11.1`，退出码 0；`codex exec`、`-m/--model`、`-s/--sandbox`、`-C/--cd`、`--json`、`--skip-git-repo-check` 等参数存在 `[实测]`。Git Bash 直接执行同一入口仍报 `Exec format error`，属于 shell 入口差异，不是 CLI 不可用 `[实测]`。
4. Claude CLI 在 PowerShell 中复测：`2.1.143 (Claude Code)`，退出码 0；`-p/--print`、`--output-format`、`--model`、`--permission-mode`、`--allowedTools`、`--max-budget-usd` 等参数存在 `[实测]`。此前 Git Bash 组合命令未返回，不能据此判定 CLI 不可用 `[实测]`。
5. `gh`、`opencode`、`dsh` CLI 不在 PATH；`emulator`、`gradle` 不在 PATH；WSL 有自定义发行版（名称已脱敏），但未验证其工具链 `[实测]；[待验证]`。
6. 共享工作区已由大肥龙规划师执行 `git fetch origin main`（EXIT 0），`origin/main` = `b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3`，远端仅 `README.md`；本会话直接 Git 网络命令当时被沙箱拦截，且无 `gh`/写凭据。后续（2026-11-20 15:14 记录）共享工作区推送 v2 成功，远端 head = `1db01db16ed6e400ed39469105ece80a7b75433e`，PR #1 open、未合并 `[实测]`。
7. 中央 Ubuntu 主机、五台 Worker、宿舍断电与恢复均未在本机实测；V3.2 中的硬件描述只能作为设计背景 `[文档依据·未实测]`。

## 1. 机器与系统

| 项目 | 值 | 等级 |
|---|---|---|
| OS | Microsoft Windows 11 家庭版 中文版 | `[实测]` |
| 架构 | x64 | `[实测]` |
| CPU | Intel Core 7 240H，10 核 / 16 逻辑处理器 | `[实测]` |
| RAM | 15.7 GB | `[实测]` |
| E: 可用空间 | 211 GB | `[实测]` |
| 工作目录 | `E:\Imperial-loop` | `[实测]` |

采集命令（PowerShell）：

```powershell
Get-CimInstance Win32_ComputerSystem
Get-CimInstance Win32_Processor
Get-CimInstance Win32_OperatingSystem
Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='E:'"
```

## 2. 运行时与工具链

| 工具 | 版本 / 路径 | 用途 | 等级 |
|---|---|---|---|
| Python（系统） | 3.14.0 | 脚本、测试 | `[实测]` |
| Python（DSH 内置） | 3.12.14 | DSH Office/运行时 | `[实测]` |
| Node（系统） | 24.15.0 | 脚本、后续 Worker | `[实测]` |
| Node（DSH 内置） | 24.21.0 | DSH 运行时 | `[实测]` |
| npm | 11.12.1 | 依赖管理 | `[实测]` |
| Java | OpenJDK 17.0.20.1 LTS（Microsoft build） | Android/Gradle 基础 | `[实测]` |
| Git | 2.54.0.windows.1 | 版本控制 | `[实测]` |
| Git Credential Manager | 2.7.3 | 凭据管理 | `[实测]` |
| adb | `<本机用户目录>\AppData\Local\Android\Sdk\platform-tools\adb` | Android 调试 | `[实测]` |
| WSL | 存在自定义发行版（名称已脱敏） | 可能的 Linux 执行环境 | `[实测]；[待验证]` |
| DSH 桌面 | 0.3.8 | GUI/Bot 运行 | `[实测]` |

未发现：

- `gh`：GitHub CLI 未安装 `[实测]`
- `docker`：未安装 `[实测]`
- `opencode`：不在 PATH `[实测]`
- `dsh` 独立 CLI：不在 PATH `[实测]`
- `emulator`：不在 PATH `[实测]`
- `gradle`：不在 PATH `[实测]`

## 3. 执行器验证

### 3.1 Codex CLI

- 可执行文件：`codex.EXE`（WindowsApps 安装包内）`[实测]`
- PowerShell 复测：

```text
codex-cli 0.169.0-alpha.11.1
CODEX_VERSION_EXIT=0
```

- `codex --help` 与 `codex exec --help` 实测存在：`exec`（非交互）、`review`（非交互）、`-m/--model`、`-s/--sandbox`、`-a/--ask-for-approval`、`-C/--cd`、`--json`、`--skip-git-repo-check`、`--ephemeral`、`-o/--output-last-message`、`--output-schema` `[实测]`。
- Git Bash 直接执行同一入口报 `Exec format error` `[实测]`。该现象说明 Git Bash 入口不兼容，不说明 CLI 不可用；后续自动化应使用 PowerShell 或原生入口。
- 尚未验证：认证状态、非交互任务真实执行、模型固定是否被服务端强制、额度读取、跨机使用许可 `[待验证]`。

### 3.2 Claude CLI

- 可执行文件：`claude.CMD`（npm 全局安装）`[实测]`
- PowerShell 复测：

```text
2.1.143 (Claude Code)
CLAUDE_VERSION_EXIT=0
```

- `claude --help` 实测存在：`-p/--print`（非交互）、`--output-format`、`--input-format`、`--model`、`--fallback-model`、`--permission-mode`、`--allowedTools`、`--max-budget-usd`、`--no-session-persistence`、`--dangerously-skip-permissions` `[实测]`。
- 尚未验证：认证状态、真实非交互任务、模型固定、额度读取、跨机使用许可 `[待验证]`。

### 3.3 其他执行器

- DSH 本身可作为 Bot 执行环境；当前会话可运行 shell 与文件工具 `[实测]`
- OpenCode 未安装/不在 PATH `[实测]`
- 没有证据表明任何执行器支持 D1–D4 强制准入、跨机租约或额度感知调度 `[需开发]`

### 3.4 服务商 × 套餐 × 执行器 × 许可矩阵（待验证）

参数存在不等于许可允许。以下矩阵只记录结构性待验证项，不能作为派单依据。

| 服务商 | 套餐 / 席位 | 执行器 | 非交互方式 | 模型固定 | 跨机/多人许可 | 额度可读 | 状态 |
|---|---|---|---|---|---|---|---|
| OpenAI | 待所有者登记 | Codex CLI | `exec` 参数存在 `[实测]` | `-m/--model` 参数存在 `[实测]`；服务端是否强制 `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` |
| Anthropic | 待所有者登记 | Claude Code | `-p/--print` 参数存在 `[实测]` | `--model` 参数存在 `[实测]`；固定行为 `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` |
| 其他授权 API | 待所有者登记 | 待定 | `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` |
| DSH 自带通道 | 待所有者登记 | DS-Bot / DSH | `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` | `[待验证]` |

矩阵使用规则：

- 每个“服务商 × 账号套餐 × 执行器 × 运行方式”组合必须单独验证，不能用参数存在推断许可。
- 跨机、多人、非交互、代理/代登、额度读取均需服务商条款与账号所有者确认。
- 额度未知时记录“未知/估算”，不得当作无限；不得为绕过许可共享凭据。

## 4. Git、凭据与网络

| 检查 | 结果 | 等级 |
|---|---|---|
| Git 用户身份 | 全局 `user.name` / `user.email` 为空 | `[实测]` |
| 系统凭据 helper | `manager` | `[实测]` |
| Windows 凭据中的 GitHub 目标 | 未发现 | `[实测]` |
| `GITHUB_TOKEN` / `GH_TOKEN` | 不存在 | `[实测]` |
| GitHub API 访问 | 本会话 API 404；共享工作区 `git fetch origin main` EXIT 0 | `[实测]` |
| GitHub SSH | 连接被关闭，未获得认证成功信息 | `[实测]` |
| 远端 fetch | 共享工作区已取得 `b345caf...`；远端仅 `README.md` | `[实测]` |
| 远端推送/PR | 本会话当时 push 被沙箱拦截；后续共享工作区推送 `1db01db...` 成功，PR #1 open、未合并 | `[实测]` |

补充：

- `~/.ssh/id_ed25519` 存在，但未验证是否已注册到 GitHub `[待验证]`
- 本机存在 SSH 配置与可能的远程主机条目；本报告不记录别名、地址或用户，未连接验证 `[待验证]`
- `git ls-remote` 直连命令被当前执行环境拒绝，未获得结果 `[待验证]`

## 5. Android / 构建条件

| 能力 | 状态 | 等级 |
|---|---|---|
| JDK 17 | 可用 | `[实测]` |
| Android `adb` | 可用 | `[实测]` |
| Android SDK 完整度 | 只确认 platform-tools；build-tools、platforms 未检查 | `[待验证]` |
| Android Emulator | 不在 PATH；未确认 AVD | `[待验证]` |
| Gradle | 不在 PATH；未确认 wrapper/缓存 | `[待验证]` |
| APK 构建 | 未执行 | `[待验证]` |

阶段 2 若选择 Android 作为真实项目，必须先补做 SDK、Gradle、模拟器/真机与构建耗时验证；阶段 0 不把“Java 可用”误写成“APK 可构建”。

## 6. 容器与隔离

- Docker 未安装，容器化执行不可用 `[实测]；[暂不可行]`
- WSL 有发行版，但未验证 Docker、文件系统隔离、资源限制 `[待验证]`
- 当前 DSH 文件策略为 `danger-full-access`，不适合直接作为多用户 Worker 的隔离边界 `[实测]`
- 阶段 2 的隔离至少需要：项目工作区、Git Worktree/分支、工具权限、环境版本、资源预算、日志；当前均未建立 `[需开发]`

## 7. 中央控制面与 Worker

| 对象 | 现状 | 等级 |
|---|---|---|
| 中央 Ubuntu 主机 | V3.2 描述为 R5 5600 / 16 GB / RX 6900 XT；本机未连接验证 | `[文档依据·未实测]` |
| 中央服务 | 未部署数据库、队列、账本、调度、通知 | `[需开发]` |
| Worker 守护程序 | 未开发 | `[需开发]` |
| Worker 注册/心跳/租约 | 未实现 | `[需开发]` |
| 五台成员机 | 未登记、未测资源与在线率 | `[待验证]` |
| 宿舍夜间断电 | 未做排空/恢复实验 | `[待验证]` |

本机存在 SSH 配置与可能的远程主机条目，但在未获得明确授权和验证前，不连接、不假设其为中央控制面 `[待验证]`。

## 8. 可执行矩阵（阶段 0）

| 任务 | 当前是否可做 | 说明 |
|---|---|---|
| 写文档、模板、报告 | 是 | 已实际完成 `[实测]` |
| 运行 Python 自检/单测 | 是 | 已实际执行 `[实测]` |
| 本地 Git 初始化/提交 | 是 | 需本地临时身份，不改全局配置 `[实测]` |
| 拉取 GitHub 仓库 | 是（共享工作区） | 大肥龙规划师已 fetch `origin/main`，`b345caf...` `[实测]` |
| 推送 GitHub 仓库 | 是（后续共享工作区完成） | 本会话当时被拦截；共享工作区推送 `1db01db...`，PR #1 open、未合并 `[实测]` |
| Codex CLI 版本/help | 是 | PowerShell 实测 0.169.0-alpha.11.1，非交互参数存在 `[实测]` |
| Codex 非交互任务/许可 | 待验证 | 认证、模型固定、额度、跨机许可未验证 `[待验证]` |
| Claude CLI 版本/help | 是 | PowerShell 实测 2.1.143，`--print` 等参数存在 `[实测]` |
| Claude 非交互任务/许可 | 待验证 | 认证、模型固定、额度、跨机许可未验证 `[待验证]` |
| 容器隔离执行 | 否 | Docker 缺失 `[暂不可行]` |
| Android 构建/模拟器 | 待验证 | SDK/Gradle/AVD 未确认 `[待验证]` |
| 多机 Worker 调度 | 否 | 未开发 `[需开发]` |
| 断电恢复实验 | 否 | 未开发/未验证 `[需开发]；[待验证]` |

## 9. 建议补齐顺序（后续阶段）

1. 确认 GitHub 访问方式与仓库可见性；不把凭据写入仓库。
2. 在 Codex CLI 已确认 `exec`/`-m` 参数的基础上，验证认证、真实非交互任务、模型固定、额度与跨机许可。
3. 在 Claude CLI 已确认 `-p/--print`/`--model` 参数的基础上，验证认证、真实非交互任务、模型固定、额度与跨机许可。
4. 安装/验证容器运行时，或明确采用 Windows 原生隔离方案与边界。
5. 确认 Android SDK、Gradle、模拟器/真机与一次真实构建耗时。
6. 连接并登记中央 Ubuntu 主机与至少一台 Worker，做只读心跳实验。
7. 做一次“Worker 离线→任务排队→恢复”的受控实验，记录证据。
8. 对所有执行器记录“服务商 × 套餐 × 执行器 × 运行方式”的许可矩阵；未知额度标“未知”。

## 10. 证据索引

- 环境快照：`python scripts/verify_stage0.py --output-dir .runtime/stage0-evidence` 的 `environment` 字段（显式输出，默认不写）
- 硬件：本次会话实际 PowerShell 输出（CPU/RAM/OS/磁盘）
- 工具路径：`command -v` 实际输出（报告已脱敏）
- DSH 版本：`E:\Autoloop\trial\app\resources\primary-runtime\runtime.json`
- Git/凭据：`git config`、`cmdkey /list`、环境变量检查
- GitHub：公共 API 返回 404 与 SSH 连接关闭的实际输出