# Phase 0 执行器探针

基线为 `c121297d654e46410a8cf1edc229e01101989414`。Windows 上已发现 OpenCode 2.4.1，版本和帮助命令退出 0。用同一安装的二进制启动独立临时项目，采用独立配置、缓存、数据、状态、日志及 SQLite 路径。子进程环境仅保留必要系统变量。

- **实测 · 隔离目录和模型目录**。六项 `opencode debug paths <selector>`（db、config、data、cache、state、log）退出 0，所列路径均在本次临时目录内。`opencode models --standalone` 退出 0，目录包含完整模型名 `opencode/hy4-flash-free`。
- **文档依据 · 许可和费用边界**。OpenCode 将该准确模型 ID 列为限期免费的 OpenCode 模型。使用 OpenCode 客户端，在无账户凭据的临时运行环境中显式选中它。只提交合成提示。[官方定价与模型列表](https://opencode.ai/docs/console/models/)
- **实测 · 真调用受阻**。于 2026-11-27T01:36:30.198339+00:00 发起一个有 35 秒进程超时的 CLI 请求。运行参数为 `opencode run --standalone --archived --format json --agent probe --title "Phase 0 synthetic probe" --model opencode/hy4-flash-free#bounded-probe "Return exactly P0-OK. Do not use tools."`。配置设为每输入一步、禁止工具和其他提供方、关闭自动压缩及标题生成，模型变体请求 `max_tokens=64`。进程 4.253 秒退出 1。记录到一个 `step_start` 和一个 `error`，错误为 `provider.free-limit`，HTTP 429，免费额度用尽。用量未知。调用不重试。
- **待验证**。成功生成、实际原生用量、可强制 Token 上界、底层重试次数、Session 恢复及轮转、真实进程树取消和授权外访问拒绝。无模型的测试夹具与日志属于独立预检。多设备基础连接仍待验证。Gemma 本地路由状态探针退出 1，报告缺少运行时和模型。

临时证据位于 `<redacted-tmp>/imperial-p0-opencode-ycvwmwk3/`。`generation.stdout` SHA-256 为 `c3c6bf94302d348821589a8621e00435e0004a1b789f3c630faf57ae3b7254f0`。凭据未参与探针。

用户报告 OpenCode 恢复后，于 2026-11-27T01:40:29.886562+00:00 在原独立环境按原命令复测一次。进程 3.799 秒退出 1，仍返回 `provider.free-limit` 与 HTTP 429。一条 Session 启动事件可见，未得到模型响应或用量。原始回执 `owner-confirmed-retry.stdout` SHA-256 为 `afc282427ce9c374af5caf116c26d58acd71e86ef1773cf1c7bbb0821e8568fc`，配置 SHA-256 为 `0dcfb3ee241e88ea201658a6755342566aa8f023672475643c0b0e9e160179c8`。该结果仅覆盖无账户凭据的隔离运行环境。

## 免费模型切换复测

经用户确认尝试其他模型，在同一无账户凭据的隔离环境中新增 3 个模型项目。每个模型运行一次，使用相同的工具拒绝和单步配置。三次均返回 `provider.free-limit`（HTTP 429），没有模型输出和用量。结论覆盖这条隔离调用路径及本次实测模型。各模型的原始 JSONL 与配置保存在独立的临时子目录，汇总索引为 `alternate-models-summary.json`。

| 模型 | 发起时间（UTC） | 退出码 | stdout SHA-256 |
| --- | --- | --- | --- |
| `opencode/deepseek-v4.1-flash-free` | 2026-11-27T01:43:04.821379+00:00 | 1 | `a467aecc35145a43445c2b6919a8ecb793e11d3b8afd4fb4bc96bbb8bb8f66c8` |
| `opencode/mimo-v2.6-flash-free` | 2026-11-27T01:43:08.965128+00:00 | 1 | `56d95daa688213e56f395f0200288334b6fb12e8e50809fcda269ee5b1088f3c` |
| `opencode/nemotron-3.5-lightning-free` | 2026-11-27T01:43:12.923130+00:00 | 1 | `4409c7157712d1a56ee18061eb47de15cbf33986fcc72d28f666574d223a15e2` |

## DS Bot 已接入通道

- **[实测]** DS Bot 定向向千巡发送一条合成提示，触发其原生 OpenCode ACP 回合，收到预期标记 `IMPERIAL-P0-V41-OK`，回执未见错误或中断。团队配置与回执均指向 `opencode/deepseek-v4.1-flash-free`。来源为 DS Bot 派单 `imperial-v31-P0-PROBE-dsbot-connected-deepseek-v41-minimal-20261126` 及千巡回执。未发起额外模型或 CLI 调用。
- **[待验证]** 此回合未观测执行器版本、Token 用量、请求时间或底层调用次数。已接入的 ACP 通道验证了单次请求与响应。独立 CLI 环境仍保留上节的 429 结果。项目隔离与副作用拒绝、可强制的预算上界、Session 创建与恢复轮转、取消及进程树终止、并发及多设备连通仍待实测。此样本未绑定已提交候选 SHA。

## 原生 ACP 空会话生命周期

- **[实测]** 千巡以 `python -B <redacted-tmp>/opencode/p0_acp_probe.py` 驱动 OpenCode 2.4.1 的 ACP stdio 入口。2026-11-27T02:19:03.850192Z 至 02:19:15.393219Z，协议 1，换行分隔 JSON。两次 `session/new` 返回不同 ID，重启后在同一临时数据目录以 `session/load` 载入首个空会话，无需回退到 `session/resume`。脚本的请求路径未发送 `session/prompt`。保存的两项 ACP 进程退出码均为 1，脚本主动终止进程后取得该码。外层命令的退出码未保留。
- **[实测]** `debug paths` 所列路径落在临时目录。总管另外查阅该案例的日志，确认存在指向宿主家目录的 watcher 记录，涉及 `<redacted-home>/.opencode`、`<redacted-home>/.claude/skills`、`<redacted-home>/.agents/skills`。日志只提供目录监听证据，具体文件读取情况未验证。此样本保留为生命周期观察，隔离门禁仍未通过。暂停复跑该配置。
- **[待验证]** 千巡在现役宿主实例观测到回环监听，本次探针进程与端口的归属没有可核对的记录。OpenCode 文档描述 ACP 使用 stdio 和私有服务。需针对实际探针实例观测进程树与监听情况，并确认有可强制的宿主目录隔离边界，再恢复完整实测。含内容的恢复、轮转、取消与进程树终止、真实用量、预算强制、并发和多设备仍待验证。[OpenCode ACP 传输说明](https://opencode.ai/docs/cli/acp#transport)

脱敏临时路径为 `<redacted-tmp>/opencode/p0-acp-qy8pqfbr/`。总管复算 SHA-256，`report.json` 为 `c249c84086f14ad6184ad00eb48e9eeafef63627b65abd320afcdec0db871138`，`p0_acp_probe.py` 为 `aa0f363f7e56e8196082ac8ec0a3ee920fb56f7e3da969caaace35c4d4eec481`，隔离数据库为 `97e8d54f8a7255106f66cf1b213c4a4d7b558d21310b1c2bfedc3d0d526dddda`。

## 宿主隔离入口复核

- **[实测]** `wsl.exe --list --verbose` 退出 0。宿主仅登记一个已停止的 WSL 2 发行版，未确认其项目归属、挂载边界或执行器许可。该发行版保持停止。命令入口检查未找到 `WindowsSandbox.exe`、`docker.exe`、`podman.exe` 或 Hyper-V 管理命令。命令发现结果仅覆盖当前环境的可解析入口。
- **[实测]** `codex sandbox -c 'windows.sandbox="unelevated"' -P ':read-only' -C <probe-work> -- powershell.exe -NoProfile -NonInteractive -EncodedCommand <probe>`。父进程在全新临时目录创建两个合成标记，分别位于工作目录内及其同级边界外。首次使用 .NET 文件读取时，子 shell 的受限语言模式阻止调用，内侧正对照未通过，探针退出 2。改用 `Get-Content -LiteralPath` 后，实测输出 `inside-read=True, outside-read=True`，探针退出 3。该配置无法强制拒绝工作目录外读取，不能用作 OpenCode 复跑边界。两个合成文件及空临时目录已清理，未运行模型、OpenCode 或网络请求。[Codex Windows 沙盒配置](https://developers.openai.com/zh-Hans/docs/config-file/config-basic)
- **[待验证]** AppContainer 是有独立强制访问控制的候选入口。先在无网络且仅含合成数据的任务临时目录验证真实受限令牌、范围内正对照、范围外读写与目录枚举拒绝，再决定是否进入离线 ACP 验证。未取得强制边界证据前，原 OpenCode ACP 宿主配置仍暂停复跑。[Microsoft AppContainer 隔离说明](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation)

## Win32 AppContainer 合成数据预检

- **[实测]** 千巡于 `2026-11-27T05:50:08.578Z` 至 `05:50:08.917Z`，在 Windows 11 build 26200 运行常规 Win32 AppContainer 预检。`csc /nologo /target:exe /out:<case>\child.exe <case>\child.cs`、对应 `host.exe` 编译及 `<case>\host.exe` 最终均退出 0。前三次调试因探针的令牌 SID 提取不完整退出 2，修正后 16/16 断言成立。测试使用临时 AppContainer 配置及专用 SID，ACL 改动仅限新建临时内侧目录。父进程通过子进程句柄核对 AppContainer 令牌与预期 SID 一致。
- **[实测]** 内侧合成文件读取、写入与目录枚举均成功。同级边界外的合成文件读取、写入与目录枚举均由系统以 `0x80070005` 拒绝，文件 SHA-256 不变，未生成越界写入产物。探针子进程退出 0，临时配置删除返回 `0x00000000`。报告记录配置目录、注册表项和合成文件目录均已回收。总管已复算 `report.json`（2858 B）SHA-256 为 `9905c8341b3a2664e18d313a0b37065b8d7f5a1b76821461dd2c12d4f9318a99`，核对所有断言及 4 份临时证据哈希。脱敏证据位置 `<redacted-tmp>/opencode/p0-appcontainer-5e16cc13/`。
- **[待验证]** 此结果覆盖常规 AppContainer 下的合成文件边界。OpenCode 兼容性、网络出口、实际监听归属、内容恢复、取消、预算强制和多设备仍待实测。后续离线 ACP 预检仅使用临时可执行文件副本、合成会话和独立数据目录。旧 ACP 配置仍暂停。

## AppContainer × OpenCode ACP 离线预检

- **[实测]** 千巡以 AppContainer 强制访问控制包络运行 OpenCode 2.4.1 临时副本并驱动 ACP stdio。源与副本 SHA-256 一致（`f3da11bf51ace25b86f52e20368d415451d200d6b48101d9f4e5d721b1d2020e`，278,383,496 B），脱敏安装路径未改。隔离正负对照 9/9 通过：子令牌 `is_appcontainer=true`、SID 与所建 profile 一致；内侧读/写/枚举 ok；同级未授权目录三项均 `0x80070005` 拒绝；外侧标记哈希不变；`debug paths` 8/8 落在授权 `run\` 内。
- **[实测]** 受阻：ACP `initialize` 成功（协议 1、agentInfo OpenCode 2.4.1、loadSession=true），但 `session/new` 连续两次 `-32603 Internal error / ClientError`，4 次独立运行同一错误，延迟 3 s 重试仍失败。根因：OpenCode `ConfigDiscovery.discover` 向上遍历案例根祖先，在首个未授权祖先抛 `EPERM`，`/api/model|agent|plugin|command` 全部 500；在 `run\proj` 放 `.git` 试图止步无效。进程树 `achost→opencode ACP→opencode serve`（监听 `127.0.0.1` 随机端口）；容器内环回 `connect/bind` 成功，非阻塞点。
- **[待验证]** session/load、list、重启生命周期、LPAC 变体、真实模型调用、取消与进程树终止、预算强制、多设备均未执行。候选续接：①关闭/限定配置发现的开关（只读核）；②迁移案例根到 `ALL APPLICATION PACKAGES` 已可读公共目录（先只读核可写性与既有 ACL）；③对既有祖先授予专用 SID RX（改既有 ACL，按 V3.1 §17 需所有者裁决）；④改用不做祖先遍历的执行器边界。
- 脱敏证据 `<redacted-tmp>/opencode/p0-acp-ac-05455cdd/`：`EVIDENCE.md` `58df0230…5c7f1ea0`、`report.json` `e7300c07…1daf66180`、`meta.json` `c743939f…5da49c76`、`gen1.json` `ec939528…83bf223`、`cleanup.json` `1c9179df…441749e`、`evidence-opencode-log-gen1.txt` `8eea2035…394e253b`、`achost.cs` `4cbee801…0fe79cd`、`acp_ac_driver.py` `b516f8b3…d31a0156`。回收完成：profile 删除 `0x00000000`，无 `ih.p0.acpacp.*` 残留，两工作树状态 16/14 项未变，未提交、未推送。

## 配置发现开关与公共目录只读核

- **[实测]** 本机 `opencode.exe` 二进制字符串含 `OPENCODE_CONFIG_PROJECT_DISABLE`、`OPENCODE_DISABLE_PROJECT_CONFIG`、`OPENCODE_CONFIG_DIR`、`ConfigDiscovery.discover`；`--help` / `debug --help` / `acp --help` 无对应 CLI 标志。A/B（各次 EXIT=0）：未设变量时祖先 `<case>\opencode.json` 被列为 `document` 且列出宿主 `.opencode`；设 `OPENCODE_CONFIG_PROJECT_DISABLE=1` 或 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 时二者都消失，只剩隔离 XDG 配置目录；设 `0` / `false` 等效未设。两变量等效，`1` 生效。
- **[实测]** 当前进程 `ELEVATED=False`（普通用户组，无 `S-1-15-*` 包 SID）。`C:\ProgramData` 的 `BUILTIN\Users` 有 `(OI)(CI)(RX)` 与 `(CI)(WD,AD,WEA,WA)`；公共用户目录 `C:\Users\<redacted-public>` 为 INTERACTIVE/SERVICE/BATCH 授权；`C:\ProgramData`、公共用户目录及全链祖先（`C:\`、`C:\Users`）均无 `S-1-15-2-1`（ALL APPLICATION PACKAGES），`C:\` 上的 `S-1-15-3-…` 是 capability SID。故把案例根移到这两处不能解除受限令牌的 EPERM。官方文档未取到（web_search 连续 cancelled）。
- **[实测]** 候选③通过：千巡于自建案例 `<redacted-tmp>/opencode/p0-acp-ac3-a8a339ef` 设 `OPENCODE_CONFIG_PROJECT_DISABLE=1` 复跑。`initialize` 成功（协议 1、OpenCode 2.4.1、loadSession=true）；两次 `session/new` 均成功返回不同 sessionId，此前同签名的 `-32603 ClientError` / `ConfigDiscovery.discover` EPERM 消失；同一隔离数据目录重启后 `session/load` 成功、`session/list` 返回两个会话；未发送 `session/prompt`。隔离正负对照 9/9、容器内 `debug paths` 8/8 通过，两代进程树均仅本案例实例（`achost → opencode acp → opencode serve --stdio` 监听环回随机端口），残留进程 0。驱动 `EXIT=4` 仅因沿用旧断言 `no_listener=false`（`serve --stdio` 本就会监听环回），其余 31 项断言全 true；首次 `EXIT=2` 为驱动脚本含旧脱敏占位符致 setup，改真实安装路径后重跑成功，失败案例 profile 已先行清理。
- **[实测]** 非阻塞限制：两代服务端日志均无 `ConfigDiscovery.discover`、`PermissionDenied(<案例根>)`、`/api/* 500`、`ClientError`；仅剩启动期一条非致命 `failed to watch directory path=C:\ProgramData error=EPERM`，属 watcher 订阅失败，非配置发现读祖先、非会话阻塞点。
- 关键 SHA-256（案例内）：`report.json` `07ceab51bd9bc3962cac37a592ee101bd650eb84c4f20523b6cb37b0cbcb93da`、`meta.json` `267d18093073761a377acb178b1da75388ca07cefb5b5c99fcae715cbe57717d`、`gen1.json` `eddfc1f2c563a379b385a5c86efa7efa1db1347bcd184b3ce9c47d22520f8fff`、`gen2.json` `eae9a9b6a0dce1af73971af8303c0a92f9d4469048a1d4aa4fcdc6ecffe4435e`。源/副本二进制仍 `f3da11bf51ace25b86f52e20368d415451d200d6b48101d9f4e5d721b1d2020e`。回收：profile 删除 `0x00000000`、无 `ih.p0.acpacp.*` 残留、`run\` 已清、残留进程 0、迁移工作树 `git status --short` 14 项未变、未提交/推送。
- **结论**：在不改既有 ACL 前提下完成 AppContainer 内离线 ACP 会话生命周期闭环。`OPENCODE_CONFIG_PROJECT_DISABLE=1` 建议列为后续执行器隔离正式配置项；watcher 对 `C:\ProgramData` 的 EPERM 记为非阻塞限制。

## P0-PROBE 三项离线实测（哦鲸鲸接手复跑）

千巡因模型错误中断后，用户决定改由哦鲸鲸接手。哦鲸鲸复用千巡已实测的 AppContainer 启动器 `achost.exe`、驱动 `p0_extra_driver.py` 与 ctl 工具，自建 4 个全新案例独立复跑取证。源二进制经 DS Bot bridge 脚本线索定位为 `E:\Tools\OpenCode\opencode.exe`（278,383,496 B，SHA-256 `f3da11bf51ace25b86f52e20368d415451d200d6b48101d9f4e5d721b1d2020e`），与前序一致。全程无 `session/prompt`、无模型请求、无网络调用，仅对自建临时 `run\` 授 ACL。

- **[实测]** 取消与进程树终止：案例 `p0-cancel-resume-jjing`。`initialize` + `session/new` 成功后，ACP `session/cancel` 作为请求返回 `-32601 "Method not found: session/cancel"`（OpenCode 2.4.1 不支持该 RPC 方法）；`$/cancelRequest` 通知发送后无错误响应。进程树 5 PID（achost→opencode acp→serve 全链），`taskkill /PID <pid> /T /F` exit 0（1233ms），杀后 achost 不存活、残留 0。9 断言全 true，EXIT=0。**边界结论：2.4.1 无原生 ACP cancel 方法，取消语义依赖 `$/cancelRequest` 通知 + 外层 `taskkill /T /F` 进程树终止。**
- **[实测]** 预算配置上界：案例 `p0-budget-resume-jjing`。容器内 `run/xdg/config/opencode/opencode.json` 设 `agent.build.maxOutputTokens=128`、`thinkingBudget=64`；容器内 `opencode debug config --standalone` exit 0 且完整解析（budget_parsed_in_container=true）；`session/new` 的 `configOptions.currentValue` 正确反映 model。但预算字段未出现在 ACP 会话初始化（configOptions 仅 mode/model，budget_visible_in_acp_session_init=false）。**[待验证]** 强制生效需真实模型调用才能闭环，本轮无模型请求，标记 `[待验证]`，不以配置透传顶替。残留 0，7 断言全 true，EXIT=0。
- **[实测]** 双案例并发隔离：案例 `p0-multiA/B-resume-jjing`（并发启动）。双 profile 独立，双方 opencode 进程各自 `is_appcontainer=true` 且 SID 各自匹配；`run\` 交叉读取双向 `UnauthorizedAccessException`（A 读 B denied、B 读 A denied）；进程树不相交（treeA 5 PID vs treeB 5 PID，disjoint=true）；双会话 ID 独立，并发互不干扰，双 achost exit 0。残留 0、双 cleanup `0x00000000`，9 断言全 true，EXIT=0。
- **产物 SHA-256（按硬边界删除前实测，原始 JSON 已删，仅留哈希与回执）**：`cancel-report.json` `cde48f36092f36fbdf17ce4f505f3a27c7f319d87ecc870dee22f413d4ae41a8`、`budget-report.json` `3907d01f9e9e0add5dffa37717adad1ef35053931cb39abcdd5dc0ea8aa4c323`、`multi-report.json` `d0fc498d554a2ec093f1c704a636f2daeddd603edb8d5be801ffbbc23978b09b`。
- **[实测]** 清理：4 个 profile 删除均 `0x00000000`，注册表 AppContainer Storage 无 `ih.p0.*` 键残留（含千巡遗留 profile）；`run\` 目录与 exe 副本均不存在；4 个自建案例目录已删除。终态无探针进程（系统仅存 DS Bot 试用环境常驻 `serve --service` 与 pty daemon，创建于 09:37Z，早于本轮 09:45Z，未触碰）。千巡遗留案例目录原样保留。`git status --short` 前后均 14 项一致，HEAD 保持 `c121297d654e46410a8cf1edc229e01101989414`。

**未验证/边界汇总**：① 预算上界强制生效需真实模型调用；② OpenCode 2.4.1 无原生 ACP cancel 方法，取消依赖进程树终止；③ 真实生成、原生用量、Session 恢复轮转、多设备连通仍为既有 `[待验证]` 口径。

## 真实模型调用执行条件复核（2026-11-27）

对上述 `[待验证]` 项按局部熔断原则重新核查"实际执行条件"，不虚假关闭，也不因 P0-GIT 裁决而停滞：

- `[实测]` 本机 `codex login status` 返回 `Logged in using ChatGPT`（存在已登录 ChatGPT 账户；`~/.codex/auth.json` 存在但凭据值未读取、不打印）。`.codex`、`.claude` 配置目录均存在。
- `[实测]` 本机 OpenCode 无已保存账户凭据：`~/.local/share/opencode`、`~/.config/opencode`、`~/.opencode`、Roaming/Local 五处 `auth.json` 均 absent，`~/.local/share/opencode/settings.json` 顶层仅 `security` 键；与先前免费模型 `provider.free-limit`（HTTP 429）及"无账户凭据"结论一致。`opencode auth list` 曾因现役 managed service 占用端口 28894 而无法在宿主服务下读取，`--standalone` 复跑亦未就绪，未取得已连接集成清单。
- `[待验证]` 已登录的 Codex（ChatGPT 账户）是否为可承受"必要真实技术验证"的合法订阅额度通道。下一步由开发 Bot 以最小有界真实调用实测：不新增支出、不发付费模型、记录模型/用量（实际·估算·未知）/退出码/预算上界是否被强制，结果另行落盘并经 Grok 独立复审。

## Codex（ChatGPT 登录态）最小有界真实调用验证（2026-11-27）

按用户授权边界（已有合法订阅额度可做必要最小技术验证；不新增支出、不绑付费、不读凭据），改用本机已登录 Codex 通道复测，替代 OpenCode 免费额度 429 死路。全程未读取 `~/.codex/auth.json`，未打印任何凭据。

- **[实测]** 通道与版本复核（均 EXIT=0）：`codex login status` 返回 `Logged in using ChatGPT`；`codex --version` 返回 `codex-cli 0.171.0-alpha.13.2`；`codex exec --help` 确认 `--json`/`-o`/`-c key=value`/`resume`/`fork` 存在，且无任何 max-output-token 类旗标；`codex exec resume [SESSION_ID|--last] [PROMPT]` 语法确认。每条 Codex 命令均伴随非阻塞警告 `WARNING: proceeding, even though we could not create PATH aliases: 拒绝访问。 (os error 5)`。
- **[实测]** 输出 token 上界配置键探测：三次 `-c` 覆盖均在 `--strict-config` 校验阶段被拒、未发起任何真实模型调用（三次事件流均 0 行，557/629/742 ms，EXIT=1）：`model_max_output_tokens`（`unknown configuration field`）、`model.max_output_tokens`（`invalid type: map, expected a string in 'model'`）、`max_output_tokens`（`unknown configuration field`）。`--strict-config` 同时证明既有用户 `config.toml` 本身通过严格校验（错误仅指向 override 键）。键名无效时进程在调用前退出，天然零额度消耗。
- **[文档依据·未实测]** 官方 config-reference 全键表（developers.openai.com/codex/config-reference，2026-11-27 抓取并全文检索）不存在任何"最大输出 token"配置键（仅 OAuth `token_url`、命令 pattern `token` 等无关项）。**结论：该版本 CLI 不存在可显式强制输出 token 上界的配置面**，"预算上界是否被强制"在本通道记为 `[受限/不适用]`；有界手段改为：合成提示硬约束（"Return exactly P0-OK. Do not use tools."）+ `-c model_reasoning_effort=low` + `-s read-only` 沙盒 + `--strict-config`。补充：官方 config-schema.json 的 curl 下载动作被用户拒绝，未完成 schema 级二次核对。
- **[受阻]** 真实调用两次均未返回，未重试规避：
  - 第一次（约 2026-11-27T10:26Z）：`codex exec --json --strict-config -s read-only --skip-git-repo-check -C <redacted-tmp>/tmp.39mgOykdga -c model_reasoning_effort=low -o <redacted-tmp>/tmp.39mgOykdga/last-message.txt "Return exactly P0-OK. Do not use tools."`。约 2 分钟后被外部中断；据目录列表观察，事件流 0 字节、无 last-message 文件（mtime 10:26–10:28Z）；stderr 内容与耗时未取得（读取动作被用户拒绝）。
  - 第二次（约 2026-11-27T10:37Z 起，经用户授权重跑一次）：同命令（`-C`/`-o` 指向新临时目录）后台运行超过 13 分钟，输出文件全程为空、无退出码，约 10:51Z 主动终止。该次临时目录名未回执，事件流未核（临时目录读取被用户拒绝）。
  - 判定：未收到模型输出（无 `P0-OK`）、token 用量未知（未收到任何事件）、退出码未取得、是否触发 rate-limit/额度/付费错误未知（`[待验证]`）。请求已发出，可能消耗少量订阅额度，用量口径无法记录。根因无法定位（诊断读取被拒），初步指向本机 Codex CLI 0.171.0-alpha.13.2 在该调用形态下长时间无响应，与既有 OpenCode 通道"真实生成失败"结论并列存档。
- **[实测]** 被拒动作（3 项，按准则不重试、不绕过）：① curl 下载官方 config-schema.json；② 读取第一次调用残留 stderr；③ 列取/截读第二次调用临时目录。
- **[待验证]** Session resume/轮转（`codex exec resume`）：语法已确认，前置真实调用未成功故未实测。多设备连通：需第二设备，真受阻，不硬测。真实调用能否成功、原生用量、预算强制、Codex 侧取消与进程树终止均待后续验证。
- **[实测]** 后续补做的最小有界真实调用已成功，本节「两次未返回」为其前序首次尝试、已被取代：`codex exec --json -s read-only --skip-git-repo-check -c model_reasoning_effort=low` exit 0、模型返回 `OK`、`turn.completed` 真实用量 input 27063/cached 7168/output 5/reasoning 0、无 429/rate-limit；完整证据与文件 SHA 见 [codex-live-call.md](./codex-live-call.md)。

## P0-PROBE 收尾补记：轮转/预算/多设备（2026-11-27，约 11:50Z）

承接三项收尾调度（Session 轮转、预算结论定格、多设备阻断留据），基于新现实（通道已由 `codex-live-call.md` 实测成功）逐项落盘：

- **[实测]** 轮转前置数据均已具备：① 通道可用性已由成功调用实证（见上节与 [codex-live-call.md](./codex-live-call.md)）；② 已定位本团队自有探针 session `01a21c92-6f37-70c0-a9e3-1fd938760b2a`——第二次挂起调用虽未返回事件流，仍在 `~/.codex/sessions/2026/11/27/` 落盘 rollout 文件（`rollout-…T04-34-48-…`，本地时区命名），只读核验 meta 仅限归属字段（`type=session_meta`、`session_id`、`cwd`），未展开账户标识符、未读对话内容。同目录另有 `codex-live-call-*` cwd 的 session（对应成功调用），非挂起探针，未触碰。
- **[待验证]** Session resume 轮转实测未执行（约 11:40Z）：拟执行 `codex exec resume 01a21c92-6f37-70c0-a9e3-1fd938760b2a --json --strict-config -c sandbox_mode="read-only" -c approval_policy="never" -c model_reasoning_effort=low -o <redacted-tmp>/last-message.txt "Return exactly P0-RESUME-OK. Do not use tools."`，因运行时审批策略禁用导致自动拒绝，未发起调用。按准则不重试、不换工具绕过（本日累计自动拒绝动作第 4 项）。最小解除条件：所有者授权一次 resume 调用；届时优先验证已正常完成的 `codex-live-call-*` session（真实调用成功样本），再议对挂起探针 session 的处置。轮转能力保持 `[待验证]`——语法已实测确认、前置 session 已定位、通道已证明可用，仅缺执行授权；不得表述为已实测。
- **[暂不可行]** Codex CLI 0.171.0-alpha.13.2 通道的输出 token 上界配置（范围仅限此项，不覆盖 P0-PROBE 其他项；结论定格，无需重跑）：该版本无可强制"最大输出 token 上界"的配置键——三轮 `--strict-config` 实测拒绝（`model_max_output_tokens` / `model.max_output_tokens` / `max_output_tokens`）+ 官方 config-reference 全键表检索（`[文档依据·未实测]`）双重确认；官方 config-schema.json 因下载动作被自动拒绝、未完成 schema 级二次核对（该未核实限制保留）。如需硬上界需另法实现（外层超时/进程级终止，属 `[需开发]`）。
- **[待验证]** 多设备连通：本机为单设备环境、无第二台授权设备，属依赖不满足——单机范围无法验证多设备会话同步（session 跨设备共享、轮转、接管等能力）。按 V3.1 局部熔断原则挂起留据，不发起任何虚假验证。解除条件：提供第二台授权设备。
- 未验证项汇总：Session resume/fork 实测（缺授权）、多设备连通（缺第二台授权设备）、预算上界强制生效（OpenCode 通道缺可用账户未做真实模型调用；Codex 通道需另法实现并验证，必要时属 `[需开发]` 外层超时/进程级终止）、持续可用性与取消/进程树终止（Codex 侧）、挂起根因（诊断读取被运行时审批策略自动拒绝）。
