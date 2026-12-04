# Phase 0 执行器能力矩阵（收口标准③交付物）

- 产出：2026-11-29，哦鲸鲸（日常开发 Bot）
- 基线：`c121297d654e46410a8cf1edc229e01101989414`（`.runtime/worktrees/v22-migration`，分支 `v2.2-migration`）
- 性质：对既有真实运行记录的**只读汇总**。本文档落盘过程未新增任何探针、未调用模型/网络/resume、未写 ACL、未重跑容器。
- 对应收口标准：Phase 0 新收口标准③「目标 CLI/API 探针（调用、Token 可观测性、取消/进程树现状、Session 现状）已有真实运行记录并写入能力矩阵（区分已验证与限制，不要求开发完成）」。
- 标签口径：仅使用 `[实测]` / `[待验证]` / `[需开发]` / `[暂不可行]` / `[文档依据·未实测]` 五种。`[实测]` 仅指带来源的既有独立证据；引用审查者回执或总管台账的条目保持原标签不升级；不得把 `[待验证]`/`[需开发]`/`[暂不可行]` 写成 `[实测]`。

## 证据来源清单

| 来源 | 说明 |
| --- | --- |
| `./executor-probe.md` | Phase 0 执行器探针主记录（OpenCode/ACP/AppContainer/取消/预算/多设备/Codex 前置） |
| `./codex-live-call.md` | Codex 最小有界真实模型调用实测（真实用量） |
| `./codex-resume.md` | Codex Session 轮转（resume）最小有界真实调用证据 |
| `./sqlite-restore.json` | P0-SQLITE-RESTORE 备份恢复演练报告（收口标准④相关，附录 A） |
| `./git-protection.md` | 私有 Git 外部保护核验与隔离口径（附录 B） |
| `docs/progress/PROJECT_STATE.md`（`../../docs/progress/PROJECT_STATE.md`） | 总管台账：Claude Code 2.1.332 版本入口探针（:38）、预算核证增量（:57-63）、git 修复任务三轮审查收敛与收口标准核对（:84-106） |
| `<redacted-tmp>\whale-gitinit-fix-99c89922\` | git init 修复任务冻结隔离根（`gitinit_fix_hashes.txt` SHA-256 `da3431d62b66696cffc1b814fad73fea2b5254116fe9eb453d975567da02f826`，9874 项），经 grok 三轮独立审查终审 PASS（`imperial-p0-git-realfix-20261129`） |

---

## 维度 1：目标 CLI/API 可调用性

| 目标 | 能力现状 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- |
| OpenCode 2.4.1 | Windows 上已发现，版本与帮助命令退出 0 | `[实测]` | executor-probe.md 开篇（基线 `c121297d…`） |
| OpenCode 2.4.1 | 六项 `opencode debug paths`（db/config/data/cache/state/log）退出 0，路径全落临时目录；`opencode models --standalone` 退出 0 含完整模型名 | `[实测]` | executor-probe.md「隔离目录和模型目录」 |
| OpenCode 2.4.1 | 真实模型 CLI 调用：主探针（2026-11-27T01:36:30Z）、用户报告恢复后复测（01:40:29Z）与 3 个备用模型（01:43Z）共 5 次全部退出 1、`provider.free-limit` HTTP 429，无模型输出与用量 | `[实测]` | executor-probe.md「真调用受阻」「免费模型切换复测」 |
| OpenCode 2.4.1 | 成功生成（真实模型响应） | `[待验证]` | executor-probe.md「真调用受阻」`[待验证]` 段；通道无凭据、免费额度 429 死路 |
| OpenCode 2.4.1 | 本机无已保存账户凭据：五处 `auth.json` 均 absent | `[实测]` | executor-probe.md「真实模型调用执行条件复核」（2026-11-27） |
| Codex CLI 0.171.0-alpha.13.2 | `codex login status` = `Logged in using ChatGPT`、`codex --version`、`codex exec --help`（`--json`/`-o`/`-c`/`resume`/`fork` 确认存在）退出 0 | `[实测]` | executor-probe.md「通道与版本复核」（均 EXIT=0） |
| Codex CLI 0.171.0-alpha.13.2 | 最小有界真实调用成功：退出 0、模型末条输出 `OK` | `[实测]` | codex-live-call.md（2026-11-27，单次） |
| Codex CLI 0.171.0-alpha.13.2 | 持续可用性（多调用稳定成功） | `[待验证]` | codex-live-call.md「边界」：单次最小调用，不外推 |
| Claude Code 2.1.332 | `claude --version` 与 `claude --help` 退出 0，版本与帮助入口可调用；帮助显示 Session 恢复、结构化输出及隔离选项 | `[实测]` | PROJECT_STATE.md:38（总管本地确定性探针记录） |
| Claude Code 2.1.332 | 实际调用、账号/费用授权、用量、限制生效、跨设备能力 | `[待验证]` | PROJECT_STATE.md:38 明文「仍待实测」 |
| ACP 通道（DS Bot→千巡） | DS Bot 定向发送合成提示，触发千巡原生 OpenCode ACP 回合，收到预期标记 `IMPERIAL-P0-V41-OK`，回执无错误中断 | `[实测]` | executor-probe.md「DS Bot 已接入通道」（派单 `imperial-v31-P0-PROBE-dsbot-connected-deepseek-v41-minimal-20261126`） |
| ACP 通道（DS Bot→千巡） | 该回合的执行器版本、Token 用量、请求时间、底层调用次数 | `[待验证]` | executor-probe.md「DS Bot 已接入通道」`[待验证]` 段 |
| OpenCode ACP stdio（AppContainer 离线） | `initialize` 成功（协议 1、agentInfo OpenCode 2.4.1、loadSession=true）；设 `OPENCODE_CONFIG_PROJECT_DISABLE=1` 后两次 `session/new` 成功、重启后 `session/load` 成功、`session/list` 返回两会话 | `[实测]` | executor-probe.md「AppContainer × OpenCode ACP 离线预检」「配置发现开关与公共目录只读核」（案例 `<redacted-tmp>/opencode/p0-acp-ac3-a8a339ef`） |
| OpenCode ACP stdio | 含内容的完整回合（`session/prompt` 未在任何探针中发送） | `[待验证]` | executor-probe.md「原生 ACP 空会话生命周期」「配置发现开关与公共目录只读核」 |

## 维度 2：Token/金额可观测性（能/不能/仅估算）

| 目标 | 能否观测到精确 Token/金额 | 口径 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- | --- |
| Codex CLI 0.171.0-alpha.13.2（live-call） | **能**：`turn.completed` 真实计量 `input_tokens=27063, cached_input_tokens=7168, cache_write_input_tokens=0, output_tokens=5, reasoning_output_tokens=0`；口径说明：input 含 agent 系统/工具上下文，非仅 8 词提示 | 精确 Token 可观测 | `[实测]` | codex-live-call.md「结果」（events.jsonl 12 行 1902B，SHA-256 `c0605bb1…2828f6`） |
| Codex CLI 0.171.0-alpha.13.2（resume） | **能**：`turn.completed` 真实计量 `input_tokens=454421, cached_input_tokens=286976, cache_write_input_tokens=0, output_tokens=867, reasoning_output_tokens=9` | 精确 Token 可观测 | `[实测]` | codex-resume.md「真实用量」（events.jsonl 1200B，SHA-256 `f8736cc6…26c980`） |
| Codex CLI 429/quota/rate-limit 信号 | 两次真实调用（live-call/resume）均未出现 429/quota/rate-limit | 信号可观测但样本未见 | `[实测]`（未出现的事实） | codex-live-call.md、codex-resume.md |
| OpenCode 2.4.1 | **不能**（当前）：429 失败时事件流可见 `step_start`+`error`（`provider.free-limit` HTTP 429），但用量未知；成功调用的原生用量未取得 | 错误信号可观测、用量不可观测 | `[实测]`（观测记录）+ 用量 `[待验证]` | executor-probe.md「真调用受阻」（2026-11-27T01:36Z 起 5 次） |
| ACP 通道（DS Bot→千巡） | **不能**（当前）：回合成功但未观测 Token 用量、请求时间与底层调用次数 | 用量不可观测 | `[待验证]` | executor-probe.md「DS Bot 已接入通道」`[待验证]` 段 |
| Claude Code 2.1.332 | **不能**（当前）：无实际调用记录，用量不可观测 | 用量不可观测 | `[待验证]` | PROJECT_STATE.md:38 |
| 精确金额/计费（全部通道） | **不能**（当前）：无任一通道取得真实计费金额记录；OpenCode 免费模型为限期免费 | 金额不可观测 | `[实测]`（无记录的事实）+ 免费属性 `[文档依据·未实测]` | executor-probe.md「许可和费用边界」（官方定价页）；codex-live-call.md 边界 |
| 本轮新增 Token/费用（团队运行） | 团队状态工具未提供本轮 Token 总量/剩余额度/费用，不能记零、不以模型自述当计费事实 | 不可观测 | `[待验证]` | PROJECT_STATE.md:51 |

## 维度 3：取消与进程树现状

| 条目 | 现状 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- |
| OpenCode 2.4.1 原生 ACP cancel | `session/cancel` 作为请求返回 `-32601 "Method not found: session/cancel"`——该版本不支持此 RPC 方法 | `[实测]` | executor-probe.md「P0-PROBE 三项离线实测·取消与进程树终止」（案例 `p0-cancel-resume-jjing`，2026-11-27） |
| `$/cancelRequest` 通知 | 发送后无错误响应（无确认语义可核） | `[实测]` | 同上 |
| 外层进程树终止 | `taskkill /PID <pid> /T /F` exit 0（1233ms）；进程树 5 PID（achost→opencode acp→serve 全链）杀净；杀后 achost 不存活、残留 0；9 断言全 true、EXIT=0 | `[实测]` | 同上 |
| 取消语义边界结论 | 2.4.1 无原生 ACP cancel 方法；取消语义依赖 `$/cancelRequest` 通知 + 外层 `taskkill /T /F` 进程树终止 | `[实测]` | 同节边界结论 |
| 完整回收机制（Phase 2/5 门禁） | 取消与进程树完整回收机制的闭环 | `[需开发]`/`[待验证]` | PROJECT_STATE.md:87 门禁剥离③：Phase 0 仅实测一次真实取消并记录进程树杀净/残留/副作用，完整机制移回 Phase 2/5 |
| Codex 侧取消与进程树终止 | 未执行 | `[待验证]` | executor-probe.md「收尾补记」未验证项汇总 |
| 并发进程树隔离 | 双案例并发启动：进程树不相交（treeA 5 PID vs treeB 5 PID，disjoint=true），交叉读取双向 `UnauthorizedAccessException` | `[实测]` | executor-probe.md「双案例并发隔离」（案例 `p0-multiA/B-resume-jjing`） |

## 维度 4：Session 现状

| 条目 | 现状 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- |
| OpenCode ACP `session/new` | 两次调用返回不同 sessionId | `[实测]` | executor-probe.md「原生 ACP 空会话生命周期」（2026-11-27T02:19Z，`<redacted-tmp>/opencode/p0-acp-qy8pqfbr/`）与「配置发现开关与公共目录只读核」（AppContainer 内复跑） |
| OpenCode ACP `session/load` | 同一隔离数据目录重启后 `session/load` 成功载入首个空会话，无需回退到 `session/resume` | `[实测]` | 同上 |
| OpenCode ACP `session/list` | `session/list` 返回两个会话 | `[实测]` | executor-probe.md「配置发现开关与公共目录只读核」（2026-11-27，`OPENCODE_CONFIG_PROJECT_DISABLE=1` 后） |
| OpenCode ACP 含内容会话与轮转 | `session/prompt` 未发送；含内容的恢复、轮转 | `[待验证]` | executor-probe.md「原生 ACP 空会话生命周期」`[待验证]` 段 |
| Codex `resume` | `codex exec resume --last --json …`（经所有者 2026-11-27 授权一次）exit 0、末条输出 `RESUME_OK`；接管既有线程 `01a21c92-6f37-70c0-a9e3-1fd938760b2a`——含曾一度挂起未返回事件流的 session | `[实测]` | codex-resume.md（2026-11-27 约 12:02Z） |
| 既有上下文具体内容保留 | input 454421 / cached 286976 仅支持「resume 时既有上下文被载入」的推断，不能证明此前对话内容被保留 | `[待验证]` | codex-resume.md「结论与限制」（收窄口径） |
| Codex 完整 Session 轮转能力（单机） | 单样本不外推；完整轮转待系统实测 | `[待验证]` | codex-resume.md「结论与限制」 |
| Codex `fork` | 仅在 `codex exec --help` 帮助输出确认存在，从未实际调用 | `[待验证]` | codex-resume.md（明文不列为 Phase0 必检） |
| 多设备会话连通/同步 | 本机单设备环境、无第二台授权设备，属依赖不满足；按 V3.1 局部熔断挂起留据 | `[暂不可行]`（解除条件：提供第二台授权设备） | executor-probe.md「收尾补记·多设备」、codex-resume.md「结论与限制」 |
| 既有线程可被 resume 接管（含曾挂起线程） | `thread.started` 的 `thread_id` 与既有探针 session 一致；曾挂起线程被接管并完成回合 | `[实测]` | codex-resume.md「真实用量」段 |
| OpenCode 宿主目录 watcher 边界 | 日志存在指向宿主家目录的 watcher 记录（`<redacted-home>/.opencode`、`.claude/skills`、`.agents/skills`）；具体文件读取情况未验证；隔离门禁未通过（该样本为生命周期观察） | `[实测]`（监听证据）+ 读取情况 `[待验证]` | executor-probe.md「原生 ACP 空会话生命周期」第二段 |

## 维度 5：预算上界现状

| 条目 | 现状 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- |
| OpenCode 配置透传 | 容器内 `opencode.json` 设 `agent.build.maxOutputTokens=128`、`thinkingBudget=64`；容器内 `opencode debug config --standalone` exit 0 完整解析（budget_parsed_in_container=true）；但 `session/new` 的 `configOptions` 仅 mode/model（budget_visible_in_acp_session_init=false） | `[实测]` | executor-probe.md「P0-PROBE 三项离线实测·预算配置上界」（案例 `p0-budget-resume-jjing`，2026-11-27） |
| OpenCode 真实强制生效 | 预算字段强制生效需真实模型调用闭环；本轮无模型请求，不以配置透传顶替 | `[待验证]` | 同节明文标注 |
| OpenCode 上限路径（审查者回执） | `agent.steps` 循环步数、`options.maxTokens` 向 SDK 输出上限透传、Provider 准入策略及事后配额错误；配置存在与参数透传不能证明所有 Provider/ACP 路径严格执行上限 | `[文档依据·未实测]` | PROJECT_STATE.md:58（grok 只读回执 `imperial-night-budget-controls-targeted-readonly-20261127`） |
| Codex 输出 token 上界配置面 | 三次 `-c` 覆盖（`model_max_output_tokens`/`model.max_output_tokens`/`max_output_tokens`）均在 `--strict-config` 校验阶段被拒、事件流 0 行、EXIT=1、未发起真实调用（键名无效时进程在调用前退出，零额度消耗） | `[实测]` | executor-probe.md「输出 token 上界配置键探测」（2026-11-27） |
| Codex 官方键表 | 官方 config-reference 全键表（2026-11-27 抓取全文检索）不存在任何「最大输出 token」配置键；config-schema.json 的 curl 下载动作被用户拒绝，schema 级二次核对未完成（该未核实限制保留） | `[文档依据·未实测]` | executor-probe.md「文档依据·未实测」段 |
| Codex 硬上界强制（该通道） | 该版本 CLI 不存在可显式强制输出 token 上界的配置面；硬上界需另法实现（外层超时/进程级终止） | `[暂不可行]`（范围仅限此通道此项）+ 另法 `[需开发]` | executor-probe.md「收尾补记」第三项（结论定格，无需重跑）；PROJECT_STATE.md:59 |
| Claude Code 2.1.332 预算旗标 | 帮助公开 `--max-budget-usd`（仅 `--print`）；二进制定位隐藏 `--max-turns` 与 `--task-budget`；审查回执判定前两项为逐轮返回后核算停止、可能超调，后者仅为服务端参数透传；不能作为执行前精确原子预留或严格金额上界证据 | `[文档依据·未实测]` | PROJECT_STATE.md:60（grok 只读回执）；认证/实际用量/实际停止行为 `[待验证]` |
| 多维原子预算契约 | Phase 1 正式编码前冻结多维原子预算契约（并发槽位、调用次数、可验证保守上界、精确 Token/金额、父子归集、幂等结算/释放、未知保守占用及可靠对账），Phase 0 不死磕 | `[需开发]` | PROJECT_STATE.md:62、:87 门禁剥离① |

## 维度 6：AppContainer 隔离现状

| 条目 | 现状 | 标签 | 证据来源与节点 |
| --- | --- | --- | --- |
| 常规 Win32 AppContainer 合成预检 | Windows 11 build 26200：16/16 断言成立；内侧合成文件读/写/枚举成功，同级边界外三项均 `0x80070005` 拒绝、SHA-256 不变、无越界产物；配置/注册表/合成目录回收 | `[实测]` | executor-probe.md「Win32 AppContainer 合成数据预检」（2026-11-27T05:50Z，`<redacted-tmp>/opencode/p0-appcontainer-5e16cc13/`，report.json SHA-256 `9905c834…318a99`） |
| AppContainer × OpenCode ACP 离线预检 | 隔离正负对照 **9/9 通过**：子令牌 `is_appcontainer=true`、SID 与 profile 一致；内侧读/写/枚举 ok；同级未授权目录三项 `0x80070005` 拒绝；外侧标记哈希不变；`debug paths` 8/8 落在授权 `run\` 内 | `[实测]` | executor-probe.md「AppContainer × OpenCode ACP 离线预检」（源/副本 SHA `f3da11bf…d2020e`） |
| ACP session/new 祖先遍历受阻与修复 | 未设开关时 `session/new` 连续 `-32603 Internal error / ClientError`（`ConfigDiscovery.discover` 向上遍历案例根祖先，首个未授权祖先抛 EPERM）；设 `OPENCODE_CONFIG_PROJECT_DISABLE=1` 后同签名错误消失、会话生命周期闭环 | `[实测]` | executor-probe.md「AppContainer × OpenCode ACP 离线预检」（受阻段）与「配置发现开关与公共目录只读核」（候选③通过段） |
| 双案例并发隔离 | 双 profile 独立、SID 各自匹配、`run\` 交叉读取双向拒绝、进程树 disjoint、会话 ID 独立；9 断言全 true | `[实测]` | executor-probe.md「双案例并发隔离」 |
| watcher 非阻塞限制 | 两代服务端日志无 `ConfigDiscovery.discover`/`PermissionDenied(<案例根>)`/`/api/* 500`/`ClientError`；仅剩启动期一条非致命 `failed to watch directory path=C:\ProgramData error=EPERM` | `[实测]` | executor-probe.md「配置发现开关与公共目录只读核·非阻塞限制」 |
| codex sandbox read-only 边界 | `codex sandbox … ':read-only'` 实测 `inside-read=True, outside-read=True`（exit 3）：无法强制拒绝工作目录外读取，不能用作 OpenCode 复跑边界 | `[实测]` | executor-probe.md「宿主隔离入口复核」（2026-11-27） |
| git 链路（权宜路径修复） | AppContainer 内 `git init` 失败同型复现（P1 exit 1，`cannot lock ref 'HEAD': unable to create directory` 逐字同型 r2）；宿主预写 `.git\HEAD` 后容器 reinit→add→commit→候选 SHA `ac41d71d41c2b1ee49631d800fc3cb6ff4ab7d73` 真实产生；worktree 创建移宿主侧。**权宜路径：非干净 init，容器内干净 init 与 worktree add 未根治**；根治受短祖先链授权阻滞（`icacls C:\tmp /grant` 在交付证据中无 `/grant` 命令记录，被拒/已授权均不可断言） | 复现/修复链/候选 SHA `[实测]`；根治 `[待验证]`（受阻） | `<redacted-tmp>\whale-gitinit-fix-99c89922\` phase4_summary.json `P1_init_stderr`/`P4_candidate_sha`/`P5_host_worktree_exit`；grok 三轮审查终审 PASS（PROJECT_STATE.md:97）；权宜路径口径（grok 打回改标，PROJECT_STATE.md:92）：宿主预写 `.git\HEAD` 后 reinit、候选 SHA `ac41d71d…` 为 `[实测]`，容器内干净 init 与 worktree add 未根治 |
| git 失败机理层 | git refs 层绝对化 git_dir 做逐级 mkdir/stat、EEXIST 短路不命中——GIT_TRACE 仅到 git.c:502，未观测 refs 层实际函数 | `[待验证]`；失败函数/行号 `[文档依据·未实测]` | grok 复审改标口径（PROJECT_STATE.md:92）；`<redacted-tmp>\whale-gitinit-fix-99c89922\phase2c_summary.json`（0x80131501 托管异常，非 Win32 错误码） |
| 官方仓负向隔离 | 容器读/写官方仓 exit 1（`P7_neg_read/write_official_exit=1`、`R8_neg_dir/type_official_exit=1`）；stderr 为乱码问号不可判读，**"拒绝访问"不成立、隔离类型未证实**；探针 `whale-neg-probe-99c89922.txt` 未落盘（`neg_write_landed=false` 事实）；官方仓 HEAD `c121297d…` 未变（事实陈述） | exit 1 `[实测]`；隔离类型 `[待验证]` | `<redacted-tmp>\whale-gitinit-fix-99c89922\phase4_summary.json` P7 段 + `P7_interpretation_note`；phase3b_summary.json + `R8_interpretation_note`；grok 打回改标口径（PROJECT_STATE.md:92） |
| 隔离 worktree 与正式分支写保护 | `git --no-optional-locks rev-parse --git-common-dir` exit 0 返回 `E:/Imperial-loop/.git`：隔离 worktree 与正式工作区共用同一 Git 存储与对象库，Git 层面不提供对正式分支的技术写保护；现有隔离依赖流程与纪律约束 | `[实测]`（只读核） | git-protection.md「ADR-09 门禁归属调整后的当前口径」（2026-11-27） |
| 临时研发隔离方案整体强制力 | 「隔离环境尝试写入正式分支被确定性拒绝」的正负向实测证据缺失，不标注 PASS | `[待验证]` | git-protection.md 同节；PROJECT_STATE.md:50 |
| hideDotFiles/hidden 候选排除 | B1 `core.hideDotFiles=false` reinit 仍同错 `[实测]`；D9 `attrib -h` 输出"找不到路径"且盘符重复 `C:\C:\`，hidden 位未证明被清除，**不能作为 hidden 排除依据**；实际属性状态以 phase2c GetAttributes `Hidden, Directory` 为准 | B1 `[实测]`；D9 排除力 `[待验证]` | `<redacted-tmp>\whale-gitinit-fix-99c89922\phase2b_summary.json` + `D9_interpretation_note`；grok 打回口径（PROJECT_STATE.md:92） |
| 遗留受阻动作 | `icacls C:\tmp /grant` 与 E 盘根新建：交付证据中无 `/grant` 命令记录，被拒与已授权均不可断言；均未重试未绕过 | `[待验证]` | `<redacted-tmp>\whale-gitinit-fix-99c89922\cleanup_case2.py` docstring；grok 打回口径（PROJECT_STATE.md:92） |

## 附录 A：SQLite 备份恢复演练（收口标准④相关索引）

| 条目 | 现状 | 标签 | 证据来源 |
| --- | --- | --- | --- |
| P0-SQLITE-RESTORE 演练 | 2026-11-26T15:21Z，1802.5ms：13 份实际迁移应用于全新临时库（50 表）、WAL 未 checkpoint 提交、`backup()` 一致性备份 vs 主文件拷贝差分（后者丢 WAL 提交）、恢复后 integrity_check ok、外键违规 0、10 张关键表数据摘要一致、恢复库可写；`runtime_db_touched=false`、`remote_writes=false` | `[实测]` | sqlite-restore.json（status PASS；report SHA-256 `52e75602…1f1d7b`，PROJECT_STATE.md:34） |
| 应用层 `Database.migrate()` 登记校验 | 001 旧库升级至 013、登记哈希 13/13 吻合、幂等重跑不变、001 校验和篡改被拒、合成 014 注入失败被拒且失败前 DDL 保留、恢复后全库转储 SHA-256 与升级前一致 | `[实测]` | PROJECT_STATE.md:36（`python -B -` 隔离临时库探针） |
| 运行态库、并发热备、跨版本兼容 | 未验证 | `[待验证]` | PROJECT_STATE.md:34、:36 |

## 附录 B：Git 外部保护核验（DEFERRED_TO_PHASE_6）

| 条目 | 现状 | 标签 | 证据来源 |
| --- | --- | --- | --- |
| 现有私有仓保护状态 | `main` 指向 `c121297d…`、`visibility=private`、`protected=false`、必需状态检查 off；`rulesets` 与 branch protection 接口 HTTP 403（集成连接无权限/需升级） | `[实测]` | git-protection.md（2026-11-26 15:11–15:15 UTC，只读） |
| GitHub Pro 代价 | 官方文档确认 Pro 支持个人私库分支保护；参考价 4 美元/月，实际结算与税费待升级摘要核对 | `[文档依据·未实测]` | git-protection.md「可行路径与代价」 |
| GitLab.com Free / Codeberg 替代 | 基础保护能力描述；目标文档路径 404 或细项待核，未逐条实测 | `[文档依据·未实测]` | git-protection.md「替代路径自主调查」 |
| 门禁归属 | 外部分支保护「正式配置及真实正负向验收」`DEFERRED_TO_PHASE_6`（ADR-09_FINAL）；Phase 0 仅保留可行性调查、风险登记与临时研发隔离方案真实验证 | `[文档依据·未实测]`（ADR-09 决议转述，归档在 `docs/adr/`） | git-protection.md「ADR-09 门禁归属调整后的当前口径」 |

---

## 结论汇总

| 维度 | 已验证核心（`[实测]`） | 主要限制（非 `[实测]` 部分） |
| --- | --- | --- |
| 1 可调用性 | OpenCode 2.4.1 CLI/路径/模型入口 exit 0；Codex 0.171.0-alpha.13.2 真实调用成功 exit 0；Claude Code 2.1.332 版本/帮助入口 exit 0；ACP 通道（DS Bot 回合 + AppContainer 离线 initialize/new/load/list） | OpenCode 真实生成（429 死路+无凭据）；Claude Code 实际调用；ACP 含内容回合 |
| 2 Token/金额 | Codex 两次真实调用 `turn.completed` 精确用量（能）；OpenCode 429 错误信号（用量未知）；金额全通道不能 | OpenCode 成功调用用量、DS Bot ACP 用量、Claude Code 用量、真实计费金额、本轮团队 Token 总量 |
| 3 取消/进程树 | OpenCode 2.4.1 无原生 `session/cancel`（-32601）；`$/cancelRequest`+`taskkill /T /F` 全链 5 PID 杀净、残留 0；并发进程树 disjoint | 完整回收机制移回 Phase 2/5；Codex 侧取消未验证 |
| 4 Session | OpenCode 空会话 new/load/list 离线闭环；Codex `resume --last` 接管既有线程（含曾挂起）完成回合 exit 0 | 上下文具体内容保留、完整轮转、fork、多设备（`[暂不可行]`） |
| 5 预算上界 | OpenCode 配置透传实测（ACP init 不可见）；Codex 三次 `--strict-config` 拒绝、事件流 0 行、EXIT=1 | OpenCode 真实强制 `[待验证]`；官方 config-reference 键表无输出 token 上界键 `[文档依据·未实测]`（config-schema.json 的 schema 级二次核对未完成）；Codex 硬上界该通道 `[暂不可行]`、另法 `[需开发]`；Claude Code 旗标口径 `[文档依据·未实测]`；多维原子预算契约 `[需开发]`（Phase 1/2） |
| 6 AppContainer 隔离 | 合成预检 16/16；ACP 离线正负对照 9/9（含开关修复后）；双案例并发隔离；git 链路权宜修复链与候选 SHA `ac41d71d…`；worktree 共用主存储只读核 | git 失败机理层 `[待验证]`；官方仓负向隔离类型 `[待验证]`；临时隔离整体强制力 `[待验证]`；容器内干净 init/worktree add 根治 `[待验证]`（受阻） |

**收口标准③满足度**：本矩阵集中落盘后，调用、Token 可观测性、取消/进程树现状、Session 现状四个方面均已具备真实运行记录与标签口径，并区分已验证与限制；按门禁剥离口径（PROJECT_STATE.md:87），预算强制、Session 完整轮转、取消完整回收不再作为 Phase 0 退出门禁。本文档不宣布 Phase 0 退出；整体退出裁决按收口标准①②④的独立核对口径由总管/所有者确认。
