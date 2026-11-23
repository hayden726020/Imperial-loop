# 阶段 1 第二批验收计划（验收制度 V1.0 落地）

## 0. 依据与快照

| 项目 | 内容 |
|---|---|
| 验收依据 | [Imperial-loop 验收协作规范 V1.0](../standards/acceptance-collaboration.md)（2026-11-22 生效） |
| Master PRD | `Plan/朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx`；只读引用，不改原件 |
| 阶段计划 | [阶段 1 任务计划与 P1 验收映射](04-stage1-task-plan.md) |
| 本批子 PRD | [阶段 1 子 PRD：Worker/租约/GUI V0.2](07-sub-prd-worker-lease-gui-v02.md) |
| API 契约 | [Worker 实例与执行租约 API 契约](08-worker-lease-api-contract.md) |
| 历史报告 | [阶段 1 第二批交付报告](../reports/stage1-worker-gui-v02-report.md)；历史阻塞证据见本文件 §4.1（本机原稿路径文本不随 Git） |
| 当前出口台账 | [阶段 1 出口证据与待核台账](../reports/stage1-exit-evidence.md)（2026-11-23） |
| 基线提交 | `51c4b881db5509dc7d9d8457ec9823b0138546cf` |
| 冻结快照 | `.runtime/takeover-freeze-docs-20261121-231606/manifest.json`，23:16:06 生成，37 个文件；本文件不在该快照内；原始基线只读；v6 是第六次 CI 工程快照，出口文档另外记录 |
| 第六次 W12 验证基线 | `feat/stage1-worker-lease-gui-v02`，head `b3bfb13`、merge checkout `fec704f`。[PR #4 合并记录](https://github.com/hayden726020/Imperial-loop/pull/4)。 |

本计划只调整验收协作与取证方式，不改变 Master PRD 的 CORE、阶段退出语义、W-01~W-12 原用例或阈值。历史结果必须与当前真实执行分开；静态检查、历史运行和当前实跑不得互相冒充。

## 1. 三类验收分开

### 1.1 自动工程验收

Agent 负责开发自测、单元/接口/集成/E2E、GUI 自动化、响应式、Worker 心跳/离线、权限、租约、并发与恢复。自动门禁以实际命令和退出码为准。

| 编号 | 自动工程验收项 | 当前证据状态 |
|---|---|---|
| W-01 | 独立 Worker 真实注册 | `[实测]` 独立进程 HTTP/注册证据（Grok 第 5 轮进程链路）；同机隔离，不冒充跨物理机 |
| W-02 | 心跳在线与超时离线（后端） | `[实测]` 服务/HTTP/进程证据；GUI 呈现不在本项通过 |
| W-03 | 有效租约/单主/epoch | `[实测]` 服务层与 HTTP 回归 |
| W-04 | 并发重复租约拒绝 | `[实测]` 服务层并发；独立探针命中冲突，历史记录保留 |
| W-05 | 过期/撤租拒写与持久化 | `[实测]` 服务层与重开 DB |
| W-06 | 旧 Revision 拒写 | `[实测]` 服务层 |
| W-07 | 中央重启/租约/审计持久化 | `[实测]` 独立进程脚本；同机 SQLite 不等于跨物理机 |
| W-08 | 跨项目与资源鉴权拒绝 | `[实测]` 服务/HTTP 负向 |
| W-09 | 浏览器任务创建/修改/筛选/历史/详情 | `[实测]` 第 6 次 1440/390 两视口完整通过创建/详情/修订/筛选 |
| W-10 | 真实 Worker 心跳/离线（Agent） | 后端 `[实测]`；GUI 第 6 次两视口通过暂停/恢复/离线 |
| W-11 | 390px 布局/交互 | 第 6 次两视口通过（含 overflow ≤1）；工程 `[实测]`；Android 真机/产品主观体验延期 |
| W-12 | 完整 pytest 回归 | `[实测]` 第 6 次 run `45044820832` / job `137276998697` / checkout `fec704f`，92 passed / 0 failed / 0 errors / 0 skipped / exit 0 / 64.16s |

自动工程安全项可在正常授权内继续：`python scripts/stage1_checks.py`、`python scripts/verify_stage0.py`、`python -m unittest discover -s tests -v`，以及不含被拒动作的服务层测试。完整 `pytest tests/stage1 tests/stage1_worker tests/stage1_gui_v02` 需要正常审批；未获准时保留原用例和真实状态。

### 1.2 延期的人类体验

W-09、W-11 的**所有者主观产品体验**按**所有者 V1.0 安排**延期到阶段 5（首次集中产品体验）和阶段 8（完整 GUI 集中验收）。这是所有者 V1.0 的验收安排，不是 Master §12 阶段 5/8 原退出证据的改写，也不等于通过：

- Master §12 阶段 5 原退出证据是“报告 Bug 到目标可测试环境复测，版本分发与结案不混淆”，对应 Bug 自动派单、构建/发布、真实复测与回滚、三端兼容追踪。
- Master §12 阶段 8 原退出证据是“全域可观测且不虚构状态，已有安全机制从早期持续完善”，对应治理/审计/健康、复杂恢复与可视化。
- 所有者 V1.0 安排的是阶段 5 首次集中产品体验、阶段 8 完整 GUI 集中验收；两者分别记录，不互相冒充。
- W-09/W-11 原用例不删除、不缩窄；工程上的 GUI 功能与响应式证据继续追踪。
- 不为延期要求用户手验手机；不启动手机入口、不安装 Playwright、不重试此前被拒绝的动作。
- W-09/W-11 工程状态为 `[实测]`（第 6 次 1440/390 两视口）；所有者主观产品体验仍按 V1.0 延期阶段 5/8，不能以工程通过宣告人类体验通过。

### 1.3 不可跳过的强制阶段退出

按 Master PRD 第 13.5 节，阶段退出必须同时满足：

1. 指定场景通过；
2. 证据链完整；
3. 关键权限/版本/资源负向用例通过；
4. 已知阻塞项有责任人、后续阶段和风险说明；
5. 覆盖报告已更新；
6. 阶段关口由有权人员按治理规则确认。

阶段 1 还必须满足 [阶段 1 任务计划](04-stage1-task-plan.md) 的 P1-A…P1-J 和 Master §12 阶段 1 原退出：GUI 发任务可持久化、用户权限及状态读取可验证；不得以服务层结果替代 HTTP/GUI/真实 Worker 证据。阶段 5/8 的 Master 原退出证据与本批所有者 V1.0 的集中体验安排分别见 §1.2。

本批的关闭条件与保留缺口：

- W-09/W-10 工程双视口已通过；W-11 的 390 工程与 overflow 已通过，Android 真机/构建与所有者主观产品体验仍延期。
- W-12 第 6 次 92 passed / 0 failed / 0 errors / 0 skipped / exit 0 / 64.16s；工程回归全绿。
- 子 PRD 6.2 两条负向在 1440/390 两视口动态通过。
- Grok 独立终审确认工程门槛满足。按所有者事先授权，在 PR #4 正常合并并核验主分支同一文件树后关闭阶段 1。
- CORE 本批切片通过，但不冒充全产品；后阶段 CORE 缺口、责任与阶段风险见覆盖矩阵。

## 2. W-01~W-12 状态与责任

| W | 自动化/工程 | 人类体验/裁决 | 当前结论 |
|---|---|---|---|
| W-01~W-08 | Agent 自动与服务/HTTP/进程证据 | 无主观门禁 | 自动工程原则通过；W-10 GUI 另计 |
| W-09 | 浏览器功能用例；第 6 次两视口完整通过 | 所有者 V1.0 安排阶段 5/8 集中体验；非 Master 原退出 | `[实测]` 工程；人类体验延期 |
| W-10 | 真实 Worker 心跳/离线；第 6 次两视口 GUI 通过 | GUI 工程已闭环 | `[实测]` |
| W-11 | 390px 响应式/overflow；第 6 次两视口通过 | 所有者 V1.0 安排阶段 5/8 集中体验；非 Master 原退出 | 工程 `[实测]`；Android 真机/主观延期 |
| W-12 | 完整 pytest 第 6 次全绿 | 阶段退出必须全绿 | `[实测]` 92/0/0/0/exit 0 |

禁止：缩小用例、降低门槛、用静态脚本冒充 e2e、用历史运行冒充当前通过、把手机入口/Playwright 安装或已拒绝命令重新包装执行。

## 3. 当前可独立推进项

可安全执行且零/临时写入隔离的工程项：

```text
python scripts/stage1_checks.py
python scripts/verify_stage0.py
python -m unittest discover -s tests -v
```

需要正常审批、不得自行重试：

```text
python -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage1_gui_v02
```

W-09/W-11 自动 DOM 已在第六跑两视口完整通过；后续重跑仍需正常执行授权，Playwright 安装与手机入口不擅自推进。历史拒绝范围与证据边界见本文件 §4.1；本机原稿路径为 `.runtime/w09-w12-acceptance-blockers-20261121.md`（被 `.gitignore` 忽略，不随 Git）。

本地基础检查与 CI 回执（2026-11-23）：

- `python scripts/stage1_checks.py`：exit 0，TEST-01~09 全部 PASS。
- `python scripts/verify_stage0.py`：exit 0，10 项 PASS；包含相对链接与敏感扫描。
- `python -m unittest discover -s tests -v`：exit 0，25 tests OK。
- W12 第 6 次：run `45044820832` / job `137276998697` / checkout `fec704f`，92 passed / 0 failed / 0 errors / 0 skipped / exit 0 / 64.16s。
- 6.2 两项负向在 1440/390 两视口动态通过；v6 时序修复经第六跑实证。

## 4. 证据与判定

- 本计划和覆盖矩阵作为出口文档归档，37 文件工程快照由 v6 清单标识。
- CORE 覆盖与缺口见 [Master PRD 需求覆盖矩阵](../standards/master-prd-coverage-matrix.md)。
- 若本轮实跑安全项，命令、退出码和结果必须写入交付回报；未执行项保持 `[待验证]`。
- 阶段 1 第二批的工程证据已齐：W-10 GUI 双视口、W-12 全绿、W-09 两视口、6.2 双视口均通过；Grok 独立终审已确认工程门槛满足，关闭记录见出口台账和 PR #4。
- W-09/W-11 主观体验延期只影响阶段 5/8 的人类体验裁决，不改变阶段 1 工程证据要求。

<a id="historical-blockers"></a>
### 4.1 历史阻塞证据（可移植记录）

- 来源：`.runtime/w09-w12-acceptance-blockers-20261121.md`（本机原稿，被 `.gitignore` 忽略，只作为路径文本，不随 Git；不作为本节的运行证据）。
- 时间：2026-11-21 23:12 前后，大肥龙规划师/Grok 第 5 轮只读复核记录。
- 结果/拒绝范围：Grok 第 5 轮代码审查通过；完整 pytest 历史为 exit 1、90 passed、2 errors（均 Playwright 缺失）；W09/W11 未实测，W10 后端 HTTP/进程有证据、GUI 呈现未验，W12 未全绿；项目局部 Playwright 安装、完整 pytest、Edge 无头启动均未获执行（审批 deny；Edge crashpad `0x5`）。
- 证据边界：这是历史记录，不是当前运行；不得据此判定业务 GUI 缺陷、当前通过或手机可用；不得把 `.runtime` 原稿内容当作已由 Git 跟踪的证据。
- 可移植引用：本文件是本次将纳入 Git 的新计划；[Master PRD 覆盖矩阵](../standards/master-prd-coverage-matrix.md) 通过 `#historical-blockers` 链接本节。旧本机运行目录路径不再作为可点击链接。

### 4.2 2026-11-22 W12 首次执行回执（历史）

所有者本轮明确授权完整回归。哦鲸鲸在同一工作树核对基线 `51c4b881db5509dc7d9d8457ec9823b0138546cf` 与 23:16:06 冻结清单（37 文件，缺失 0、哈希不一致 0），使用 Python 3.14.0 和 pytest 9.0.3 提交原全量命令。

```text
python -m pytest -p no:cacheprovider tests/stage1 tests/stage1_worker tests/stage1_gui_v02 -q
```

运行器在测试启动前返回：“用户拒绝了执行此命令的请求。命令被沙箱拦截,用户选择不直接执行。”这是运行器回显，所有者的书面授权另有记录。来源为本轮执行 Agent 回传的原始工具回显；无测试进程、退出码、日志和本轮用例计数。历史 90 passed、2 errors（exit 1）仍属此前运行。W12 受阻，须由正常执行机制实际放行后再测。

### 4.3 W12 运行序列（滚动台账）

| 次序 | Head / Checkout | Run / Job / Artifact | 结果 | 失败点 |
|---|---|---|---|---|
| 第 1 次 | head `309a3aa` | `44978466837` / `137073527169` / `14737005799` | 90 passed / 2 errors / exit 1 | DOM fixture 启动前失败（`central process did not start`） |
| 第 2 次 | head `e2029fe` | `45016854696` / `137190901875` / `14751787393` | 90 passed / 2 failed / exit 1 | `_login` 等大小写敏感 `Governor` 超时 |
| 第 3 次 | head `89443ff` | `45020130504` / `137200951466` / `14752989503` | 90 passed / 2 failed / exit 1 | 无作用域 `.task-card` 命中隐藏 workbench 卡片 |
| 第 4 次 | head `58226b9` / checkout `d8f1e66` | `45039209611` / `137259651633` / `14760798339` | 90 passed / 2 failed / exit 1 | 1440 `#worker-select option` 原生 option 不可见；390 root 溢出 187px |
| 第 5 次 | head `f87dda5` / checkout `0d68469` | `45042422783` / `137269598740` / `14761874776` | 91 passed / 1 failed / exit 1 | 仅 1440 `#detail-title` 等 `DOM task v2` 超时；390 完整通过 GUI/Worker/offline/6.2 |
| 第 6 次 | head `b3bfb13` / checkout `fec704f` | `45044820832` / `137276998697` / `14763237910` | 92 passed / 0 failed / 0 errors / 0 skipped / exit 0 / 64.16s | 无；1440/390 两视口三目录全绿 |

第 6 次环境为 Windows Server 2025、Python 3.14.10、Edge 157.0.4341.60；v6 + 五份历史身份、原三目录、两视口全部通过，含任务/权限/Worker pause-resume-offline/overflow ≤1/两条 6.2。artifact SHA-256 `76e62f3d7b5ee73c6f1f38cc44e39a96fd3a3eeedeaeb7e1328b1fecc5fbd3a1`，保留 7 天，无归档截图。W12 工程 PASS；Grok 独立终审已确认工程门槛满足，关闭记录见出口台账和 PR #4。

### 4.4 子 PRD 6.2 负向取证（双视口已通过）

- ① 真实表单 409：先真实 `PATCH` 推进修订，再由真实 `#patch-form` 提交过期修订；服务端返回 `409 revision_conflict`。断言 `#error-banner` 可见且含 `[revision_conflict]`，详情不显示伪成功，服务端标题/修订未写入被拒内容，修订列表无 `DOM task rejected`。
- ② offline 拒绝：确认 GUI `offline` 后创建探针任务并推进 `ready`；新幂等键领取返回 `409 worker_offline`，`start_execution` 返回 `409 lease_required`；重读任务仍 `ready` / `pending` / version 不变 / revision 1。
- 第 6 次 1440/390 两视口均动态通过；两项未 Mock、未降低既有断言、未改产品权限。
- 同一 fixture 随 v6 更新（fixture `781D398E…`，v6 manifest `36990434…`；legacy/v2/v3/v4/v5 五份历史身份保留，其余 35 文件一致）。

### 4.5 所有者授权与条件

所有者书面授权（2026-11-22，Asia/Shanghai）：

> “直到完成阶段一再给我发消息，在这期间所有需要我批准的我都同意。”

记录为**阶段 1 范围内的事先授权**，与测试证据、独立验收和阶段关口审核分开：

- 授权不改变 Master PRD、W-01~W-12 原用例、证据标签或阶段退出语义。
- 规划师依据所有者授权执行阶段关口记录和受控合并。
- Grok 独立终审确认工程门槛满足。按所有者事先授权，在 PR #4 正常合并并核验主分支同一文件树后关闭阶段 1。

## 5. 关闭范围

- V1.0 验收分工、覆盖矩阵及[W12 第六次运行](https://github.com/hayden726020/Imperial-loop/actions/runs/45044820832)证据见[阶段 1 出口验收与证据台账](../reports/stage1-exit-evidence.md)。
- Grok 独立终审确认工程门槛满足。按所有者事先授权，在 PR #4 正常合并并核验主分支同一文件树后关闭阶段 1。
- Android 真机和所有者主观产品体验延期。阶段 2 尚未启动。
