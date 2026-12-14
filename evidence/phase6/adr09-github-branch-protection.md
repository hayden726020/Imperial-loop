# Phase 6 ADR-09_FINAL 外部分支保护证据

- **状态**：`[文档依据·未实测]`
- **来源**：千巡 2026-12-12 回执（匿名只读探测与 PR #34 正负向探针）及千巡 2026-12-14 UTC 回执（持所有者授权只读 `GITHUB_TOKEN` 认证 GET 全字段 HTTP 200）
- **适用基线**：`docs/adr/ADR-09_FINAL.md` §1/§2、`docs/contracts/phase6-governance-delivery-contracts.md` §3.3/§5.2
- **结论口径**：本文件登记真实远端只读探测（含认证后 `/branches/main/protection` HTTP 200 全字段原文）与 PR #34 正负向探针事实；在 `grok` 独立只读终审 PASS、C35 落盘同步远端并由总管完成 Phase 6 退出核验前，Phase 6 退出保持 `blocked`，且本文件绝不等同产品级验收通过。

## 1. 范围与依据

- 门禁归属：按 `docs/adr/ADR-09_FINAL.md` §1（五项裁决）与 §2（受影响文件与执行边界），外部分支保护「正式配置及真实正负向验收」后移 Phase 6；Phase 6 未通过真实外部分支保护 + Merge Gate 验收不得进入 Phase 7。
- 退出前置：按 `docs/contracts/phase6-governance-delivery-contracts.md` §5.2，真实外部分支保护 + Merge Gate 验收为 Phase 6 退出强制前置；`branch_protection_evidence` 仅记录「未验证/403」事实时阶段退出保持 `blocked`。
- 仓库与可见性：`hayden726020/Imperial-loop`；所有者于 2026-12-12 裁定保持公开，并于 2026-12-13 放行只读 `GITHUB_TOKEN` 给千巡补齐认证后 HTTP 200 原文（未授权直推/强推 GH006 探测）。
- 证据等级：本节及以下全部远端 GitHub 探测条目为 `[文档依据·未实测]`，原始来源为千巡 2026-12-12 与 2026-12-14 UTC 真实远端实测回执；本文件落盘会话未重复调用远端，仅在本地复算嵌入 JSON 原文与文件哈希。

## 2. 只读摸底（匿名 REST，2026-12-12）

以下为千巡 2026-12-12 通过匿名 GitHub REST 只读探测的事实，均为 `[文档依据·未实测]`：

| 调用 | HTTP | 关键结果 |
| --- | --- | --- |
| `GET /repos/hayden726020/Imperial-loop` | 200 | `private=false`、`default_branch=main` |
| `GET /repos/hayden726020/Imperial-loop/branches/main` | 200 | `commit.sha=1c5188969597c0b83cea3fdbe7e8d5e9a4bcdebd`、`protected=true`、`enforcement_level=everyone`、`contexts=["static-gate","control-plane-tests"]`，两项 `app_id=15368` |
| `GET /repos/hayden726020/Imperial-loop/rulesets` | 200 | 返回 `[]` |
| `GET /repos/hayden726020/Imperial-loop/rules/branches/main` | 200 | 返回 `[]` |
| `GET /repos/hayden726020/Imperial-loop/branches/main/protection` | 401 | `Requires authentication`（匿名不可读，需认证 Token） |

要点：匿名只读已能确认 `main` 处于受保护状态、必需检查为 `static-gate` 与 `control-plane-tests`（`app_id=15368`，即 GitHub Actions），且 `enforcement_level=everyone`（管理员不豁免）；完整 protection 原文已由千巡于 2026-12-14 UTC 持授权只读 Token 通过认证 GET 取得，见 §5。

## 3. PR #34 正负向探针（2026-12-12）

以下为千巡 2026-12-12 在真实仓库 `hayden726020/Imperial-loop` 上通过 PR #34 执行的正负向探针，全部 `[文档依据·未实测]`（原文来源为千巡回执）。

- 临时分支：`chore/p6-adr09-gate-probe`，起点 `1c5188969597c0b83cea3fdbe7e8d5e9a4bcdebd`（与 `main` 同 SHA）。
- PR：<https://github.com/hayden726020/Imperial-loop/pull/34>。

| 探针 | 提交 / 运行 | 检查运行（check runs） | 结果 |
| --- | --- | --- | --- |
| 负向 A：红灯提交 | `dcd5d29b2d557d53b7ebf183f046b17a0b1a6f35` / run `48998988758` | `static-gate` id `150710889678` = failure；`control-plane-tests` id `150711046196` = skipped；`gui-regression` id `150711046386` = skipped | 管理员合并返回 HTTP 405，原文：`At least 1 approving review is required by reviewers with write access. Required status check "static-gate" is failing.` |
| 负向 B：作者自批 | 同一 PR | — | 被拒，原文：`Review Can not approve your own pull request` |
| 正向 C：修复提交 | `45db178a26a0ae59040714031cf8ea41b451340a` / run `48999160273`（`event=pull_request`） | `static-gate` id `150711456223` = success；`control-plane-tests` id `150711577680` = success；`gui-regression` id `150711577594` = success | 绿后 `mergeable=true`、`mergeable_state=clean`；未发起合并 |

- 负向 A 证明：必需检查 `static-gate` 失败时服务端阻止合并，且需至少 1 个具备 write 权限的审批。
- 负向 B 证明：作者不能自批，独立审批由服务端强制。
- 正向 C 证明：三项检查全部 success 后 `mergeable_state=clean`；但本次未发起合并，`mergeable_state` 不作为放行依据（放行仍以服务端拒绝/接受为准）。
- 收尾：结论评论 <https://github.com/hayden726020/Imperial-loop/pull/34#issuecomment-7655834686>；PR 已关闭（`merged=false`）；临时分支 `chore/p6-adr09-gate-probe` 已删除；`main` 仍为 `1c5188969597c0b83cea3fdbe7e8d5e9a4bcdebd`。

## 4. 可采信结论

综合 §2 匿名摸底、§3 PR #34 探针与 §5 认证后 HTTP 200 全字段原文，可采信 GitHub 服务端已对 `hayden726020/Imperial-loop` 的 `main` 分支强制配置以下保护项（`[文档依据·未实测]`，来源千巡 2026-12-12 与 2026-12-14 UTC 回执）：

1. 必需检查 `static-gate` 与 `control-plane-tests`（均绑定 GitHub Actions `app_id=15368`）为合并前置且 `strict=true`（合并前要求分支保持最新），失败即阻断合并（负向 A HTTP 405 实证）。
2. 管理员不豁免：`enforce_admins.enabled=true`（与匿名接口 `enforcement_level=everyone` 及负向 A 管理员合并返回 HTTP 405 自洽）。
3. 独立审查与陈旧审查驳回：`required_approving_review_count=1`（至少 1 个具备 write 权限的审批）且 `dismiss_stale_reviews=true`；`require_code_owner_reviews=false`、`require_last_push_approval=false`。
4. 禁止自批：负向 B 作者自批被服务端拒绝（`Review Can not approve your own pull request`）。
5. 禁止强推与删分支：`allow_force_pushes.enabled=false`、`allow_deletions.enabled=false`；保护规则完全由 classic branch protection 承载，`/rulesets` 与 `/rules/branches/main` 均返回 `[]`。

`mergeable_state`（如 `clean`）不能作为放行依据；是否可合并以服务端实际接受/拒绝为准。

## 5. 认证后完整分支保护原文与契约映射（2026-12-14 UTC）

以下为千巡于 2026-12-14 UTC 持所有者授权的只读 `GITHUB_TOKEN`（仅经环境变量注入内存，未回显、未落盘、零写操作）执行的 4 个纯只读 GitHub REST GET 实测结果，本文件登记为 `[文档依据·未实测]`：

| 调用 | HTTP | 响应 `Date`（UTC） | 响应字节数 | 原始响应体 SHA-256 | 关键摘要 |
| --- | --- | --- | --- | --- | --- |
| `GET /repos/hayden726020/Imperial-loop/branches/main/protection` | 200 | `Mon, 14 Dec 2026 03:15:36 GMT`（`2026-12-14T03:15:36Z`） | 1377 | `2e36192f884b520a9e59b90b0b051a59955823f43b335b028b731aa65ec72918` | `strict=true`、`contexts=["static-gate","control-plane-tests"]`、`enforce_admins=true`、`required_approving_review_count=1`、`dismiss_stale_reviews=true`、`allow_force_pushes=false`、`allow_deletions=false` |
| `GET /repos/hayden726020/Imperial-loop` | 200 | `Mon, 14 Dec 2026 03:15:37 GMT` | 6150 | `408868266c37cf85d3ba91768635936f71137f29b2cb94fa3e1ef8acdcec6ebd` | `full_name=hayden726020/Imperial-loop`、`private=false`、`visibility=public`、`default_branch=main`、`allow_auto_merge=false`、`allow_merge_commit=true`、`allow_squash_merge=true`、`allow_rebase_merge=true`、`delete_branch_on_merge=false`、`open_issues=0`、`pushed_at=2026-12-12T16:46:01Z`、`permissions.admin=true` |
| `GET /repos/hayden726020/Imperial-loop/rulesets` | 200 | `Mon, 14 Dec 2026 03:15:38 GMT` | 2 | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` | `[]`（无 ruleset） |
| `GET /repos/hayden726020/Imperial-loop/rules/branches/main` | 200 | `Mon, 14 Dec 2026 03:15:39 GMT` | 2 | `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945` | `[]`（无 branch ruleset） |

### 5.1 `/branches/main/protection` HTTP 200 完整原始 JSON（1377 字节，逐字节原样保留）

```json
{"url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection","required_status_checks":{"url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection/required_status_checks","strict":true,"contexts":["static-gate","control-plane-tests"],"contexts_url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection/required_status_checks/contexts","checks":[{"context":"static-gate","app_id":15368},{"context":"control-plane-tests","app_id":15368}]},"required_pull_request_reviews":{"url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection/required_pull_request_reviews","dismiss_stale_reviews":true,"require_code_owner_reviews":false,"require_last_push_approval":false,"required_approving_review_count":1},"required_signatures":{"url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection/required_signatures","enabled":false},"enforce_admins":{"url":"https://api.github.com/repos/hayden726020/Imperial-loop/branches/main/protection/enforce_admins","enabled":true},"required_linear_history":{"enabled":false},"allow_force_pushes":{"enabled":false},"allow_deletions":{"enabled":false},"block_creations":{"enabled":false},"required_conversation_resolution":{"enabled":false},"lock_branch":{"enabled":false},"allow_fork_syncing":{"enabled":false}}
```

字段判读补充：
- 未启用开关：`required_signatures`、`required_linear_history`、`block_creations`、`required_conversation_resolution`、`lock_branch`、`allow_fork_syncing` 均为 `enabled=false`。
- `restrictions` 键未返回，表示未配置推送限制名单。
- 自洽复核：该响应字节数（1377）与 SHA-256（`2e36192f884b520a9e59b90b0b051a59955823f43b335b028b731aa65ec72918`）与千巡前次 2026-12-13 采样完全一致，说明期间保护配置未变动，且与 §3 PR #34 负向 A（要求至少 1 个 write 权限审批且 `static-gate` 失败阻断）与负向 B（自批被拒）完全自洽。

### 5.2 Phase 6 契约证据字段映射（`docs/contracts/phase6-governance-delivery-contracts.md` §3.3 / §5.2）

| 目标账本表 | 契约字段与真实远端映射值 |
| --- | --- |
| `branch_protection_evidence` | `provider="github"`、`repo_ref="hayden726020/Imperial-loop"`、`branch="main"`、`protected=1`、`required_checks_json='["static-gate","control-plane-tests"]'`、`ruleset_ref=null`、`http_status=200`、`verdict="protected"`、`evidence_ref="evidence/phase6/adr09-github-branch-protection.md"`、`evidence_sha256="2e36192f884b520a9e59b90b0b051a59955823f43b335b028b731aa65ec72918"`、`verified_at="2026-12-14T03:15:36Z"` |
| `remote_ci_evidence` | `provider="github_actions"`：① PR #34 正向 C `run_id="48999160273"`、`pr_number=34`、`head_sha="45db178a26a0ae59040714031cf8ea41b451340a"`，`check_name="static-gate"`（check run id `150711456223`）与 `check_name="control-plane-tests"`（check run id `150711577680`）均为 `conclusion="success"`、`exit_code=0`；② 既有 `main` 绿灯 `run_id="48991260173"`（`head_sha="1c5188969597c0b83cea3fdbe7e8d5e9a4bcdebd"`，`2026-12-12T15:24:59Z`） |

说明：本仓库不提交持久化运行态 SQLite 数据库文件，上表为真实远端证据对应的契约入库字段映射；是否写入运行时库并解除 Phase 6 退出阻断，须在 `grok` 独立只读终审 PASS、C35 落盘同步远端后由总管按门禁核定。

## 6. 未执行项与诚实边界

- `[待验证]`：直推 `main` 与强推的真实负向探测（GH006）。所有者于 2026-12-13 选择仅放行只读 `GITHUB_TOKEN` 补齐 HTTP 200 原文（未授权直推/强推探测），本次全程零写操作、未执行 GH006 探针；§5 HTTP 200 原文证实配置层面 `allow_force_pushes.enabled=false`、`enforce_admins.enabled=true`、`required_approving_review_count=1`，但不将其冒充为真实直推/强推拒绝探针，也不以本地 Git 钩子替代。
- `[待验证]`：PR #34 正向 C 为保持 `main` 零污染未发起真实合并；`mergeable_state=clean` 不作为放行依据。
- 在 `grok` 独立只读终审 PASS、C35 落盘同步远端并由总管完成 Phase 6 退出核验前，Phase 6 退出保持 `blocked`，不得进入 Phase 7。
- 本文件仅覆盖 ADR-09_FINAL 公开仓外部分支保护与 Merge Gate 远端证据，**不等于产品级验收通过**，不改变既有诚实边界（真实 KMS 签名、真实生产部署与回滚、真实 MCP 服务器安全边界、真实供应商额度计量及 `TD-P0-GIT-001` 容器层干净 `git init`）。
