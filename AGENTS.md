# Imperial Harness 研发入口

## 有效基线

启动 Session 或领取任务时读取 [权威索引](docs/governance/BASELINE_MANIFEST.json)，按 task ID 查阅 [项目状态](docs/progress/PROJECT_STATE.md) 和对应契约。依据顺序为所有者正式授权和裁决、Master PRD V2.2、Engineering Roadmap V2.2、已冻结架构和契约、Sub PRD、任务单。现行授权见 [V3.1](docs/governance/V3.1_AUTONOMY_MANDATE.md)。现行架构增量裁决见 [ADR-08_FINAL](docs/adr/ADR-08_FINAL.md)（manifest kind `architecture_delta`，version ADR-08_FINAL，ACTIVE）：所有者正式签发的增量精确覆盖 V2.2 冲突条款，不覆盖 V2.2 原件、不重写无关章节、不变更 V3.1 自主研发授权；与 V2.2 冲突的条款按 ADR-08_FINAL 执行，其余条款仍以 V2.2 为准。阶段门禁归属调整见 [ADR-09_FINAL](docs/adr/ADR-09_FINAL.md)（manifest kind `architecture_delta`，version ADR-09_FINAL，ACTIVE，条目生效日期 2026-11-27）：外部分支保护正式配置及真实正负向验收后移 Phase 6，Phase 0 仅保留可行性调查、风险登记与临时研发隔离方案真实验证；Phase 1–5 须在安全隔离迁移环境推进，研发 Agent 不得绕过隔离改正式分支；Phase 6 未通过真实外部分支保护 + Merge Gate 验收不得进入 Phase 7。历史基线和旧 Stage 2–9 工程成果保留，历史研发路线已停止。

## 职责

| Bot | 主要职责 |
| --- | --- |
| 大肥龙规划师 | 唯一总管，负责需求、依赖、契约冻结、调度、状态及阶段验收 |
| 哈基米 | 授权交接替补 |
| 大白龙不是大肥龙 | D3/D4 核心研发及复杂技术缺陷 |
| 哦鲸鲸 | D1/D2 常规研发、脚本、GUI 和常规修复 |
| Grok | 独立工程验收，包括需求、安全、证据及 Merge Gate |
| 千问大小姐 | E2E、CI、恢复演练、真实 DOM、覆盖与证据 |
| 千巡 | 确定性巡检、资产维护、历史回归及授权范围内的合并执行 |

仅在明确任务或必要控制事件时定向联系对应 Bot。由确定性工具获取运行状态，禁止广播、集体确认、重复转述授权和无任务模型调用。按依赖并行，明确每个文件和 worktree 的写入责任。总管轮转按 V3.1 第十至十一章持久化交接，以可核实的运行状态核验唯一指挥权。替补只继承研发调度权。

## 实施与门禁

- Deterministic First、Harness First、Memory as Infrastructure、Capability Integrity。真实证据优先，以最小治理开销逐步重用和重构工程资产。
- 主工作区用于核查。开发使用隔离 worktree，记录任务、负责人、分支和基线 SHA。保护原件、未提交工作、历史证据和迁移校验值。禁止把含敏感文本的孤立历史带入现役分支或推送。
- 切片经过真实测试和独立验收才可集成到隔离迁移分支。D3/D4 先冻结共享契约。有限 M3 预授权只在 V3.1 第八章全部条件具备时有效，需 Grok 独立审查并绑定候选 SHA。产品验收、正式 main 的 M3 与正式 R3 发布遵循所有者裁决。禁止直推 main、强推、修改权限、绕过保护和 Merge Gate。
- 同一工作树运行适用靶向测试，并执行 `python -B scripts/verify_stage0.py`、`python -B scripts/stage1_checks.py`、`python -B -m unittest discover -s tests -v`。校验前后核对 Git 状态，数据库验证使用临时隔离目录。证据记录候选 SHA、时间、环境、命令、退出码、产物和审查。区分实测、文档依据、需开发、暂不可行和待验证。历史绿灯、Mock 和静态核对各自只支持对应的结论。
- 禁止泄露凭据、未经授权的付费或登录态共享。V3.1 第十七章管辖支出及外部托管变更、外部资源及所有者权限、无合规替代的能力冲突。优先局部停下受影响的依赖链，保留其他授权工作。
- 远端研发成果同步纪律（2026-11-29 所有者签发，长期有效）：独立研发任务完成并通过相应检查后，推送合法提交至对应远端研发分支；每个 Phase 收口后，将阶段成果、验收证据及最新项目状态同步至远端迁移分支；长时间运行任务在安全检查点增量推送，不长期积压仅存在于本地的研发成果；推送后核对远端 SHA，不以执行过推送命令代替同步成功的证据；推送失败时持久化记录待同步状态并在条件恢复后重试，不阻塞无关研发任务；禁止直推 main、强推、泄露敏感信息及绕过既有 Merge Gate；新建 Session、上下文轮转、Agent 交接及异常恢复后继续遵守本纪律。
