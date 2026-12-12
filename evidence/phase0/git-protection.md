# Phase 0 私有 Git 外部保护核验

核验时间为 2026-11-26 15:11–15:15 UTC。核验范围为现有私有仓库，只读 GitHub 连接和 Git 引用查询。候选起点为 `c121297d654e46410a8cf1edc229e01101989414`，暂未生成本阶段候选提交。

| 实际调用 | 结果 |
| --- | --- |
| `git ls-remote --refs origin refs/heads/main refs/heads/v2.2-migration` | 退出 0。返回 main 指向上述 SHA，当时没有远端迁移分支 |
| GitHub 仓库元数据 | 调用成功，`visibility=private`、`owner.type=User`、`default_branch=main`、`allow_auto_merge=false` |
| GitHub GET `branches/main` | 调用成功。同一 SHA，`protected=false`，必需状态检查为 off |
| GitHub GET `branches/main/protection` | HTTP 403，集成连接无此资源权限 |
| GitHub GET `rulesets` | HTTP 403，服务提示升级 GitHub Pro 或将仓库改为公开 |
| GitHub Actions 按该 SHA 查询 PR 运行 | 调用成功，返回空列表；仅核到该接口覆盖的 PR 运行 |

## 可行路径与代价

1. 保持现有私有仓库，所有者用现有个人账号选择 GitHub Pro。官方文档确认 Pro 支持个人私库的分支保护。官方价格公告给出的参考为 4 美元/月，当前账号实际结算价和税费待所有者在升级摘要核对。所有者完成套餐与仓库规则设置后，需实测最新候选的必需检查、独立审查、拒绝直推、拒绝强推和阻止陈旧审查。保留现有 GitHub 历史与 CI。[私库保护](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [升级方式](https://docs.github.com/en/billing/how-tos/manage-plan-and-licenses/upgrade-plan) · [官方价格公告](https://docs.github.com/en/get-started/learning-about-github/faq-about-changes-to-githubs-plans)
2. 如所有者批准变更托管，评估由已授权主机运行私有 Gitea。官方文档支持服务端限制 push/merge、当前 head 必需状态检查和过期批准失效。实际部署、角色隔离和 CI 可信来源待验证。成本包括已授权设备/存储/备份、运行维护以及迁移 PR、证据引用和 CI 的人力。目前缺实际主机与授权，无法给出实测成本。禁止把本地 Git 钩子或绿色 CI 当作外部强制保护。[Gitea 保护规则](https://docs.gitea.com/1.27/usage/access-control/protected-branches/)

推荐路径 1，变更范围较小。外部保护尚未生效，依赖真实外部保护的阶段验收和远端合并门禁保持阻断。Phase 0 的本地盘点、探针和契约准备可继续。费用及托管安排属于 V3.1 第十七章所有者裁决。

## 替代路径自主调查（2026-11-27 更新）

按局部熔断原则，P0-GIT 外部保护裁决局部挂起，其余 Phase 0 任务继续推进，不再整体等待。除上文 GitHub Pro 与 Gitea 自托管外，增核以下替代项，待与所有者一次性统一提交裁决：

| 方案 | 私有仓库 | 分支保护/推送限制 | 成本 | 证据等级 |
|---|---|---|---|---|
| GitHub Pro（现有仓库升级） | 是 | 个人私库 branch protection 与 rulesets | 参考 4 美元/月，实际结算与税费待升级摘要核对 | 官方链接见上文 |
| GitLab.com Free | 是 | 基础 protected branches 在 Free 可用；多审批人/角色分离（separation of duties）需 Premium | 0（基础），Premium 付费 | `[文档依据·未实测]`（本次目标文档路径 404，未逐条实测） |
| Codeberg（Forgejo 托管） | 是 | 分支保护能力与 Forgejo 一致，"阻止直推"细项待核 | 0（托管免费） | `[文档依据·未实测]` |

裁决完成前不升级套餐、不迁移托管、不新建远端、不改远端设置，仅锁定事实并汇总代价。经费与托管安排属 V3.1 第十七章，统一提交所有者裁决。

## ADR-09 门禁归属调整后的当前口径与真实缺口（2026-11-27 更新）

按 [ADR-09_FINAL](../../docs/adr/ADR-09_FINAL.md) §1/§2 调整后，本文件登记当前口径与真实缺口：

- 外部分支保护「正式配置及真实正负向验收」登记为 `DEFERRED_TO_PHASE_6`：Phase 0 仅保留可行性调查（上文两节）、风险登记与临时研发隔离方案真实验证；Phase 6 未通过真实外部分支保护 + Merge Gate 验收不得进入 Phase 7。归属调整不改判本文档任何既有结论。
- 临时研发隔离方案的真实验证仍为 `[待验证]`：截至本条更新，尚无「隔离环境尝试写入正式分支被确定性拒绝」的正负向实测证据，不标注 PASS。
- `[实测]`（2026-11-27，只读）：在隔离迁移 worktree 中执行 `git --no-optional-locks rev-parse --git-common-dir`，退出码 0，返回 `<redacted-repo-root>/.git`。隔离 worktree 与正式工作区共用同一 Git 存储与对象库，Git 层面不提供对正式分支的技术写保护；现有隔离依赖流程与纪律约束。
- 缺口结论：真实隔离需要独立的正负向证据（隔离环境写入正式分支被确定性拒绝、且正常隔离流程不受影响的实测记录）。在取得该证据前，临时隔离保持 `[待验证]`；不用 hook、制度声明或本文件的流程记录冒充强制隔离。
- 本次仅修订本记录；未尝试对正式 `main` 的任何写入、推送或保护配置变更。
