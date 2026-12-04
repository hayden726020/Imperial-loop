# ADR-09：阶段门禁归属调整（终稿）

- **状态**：FINAL（正式版，所有者裁决，供仓库归档）
- **裁决日期**：2026-11-27
- **性质**：阶段门禁归属调整（增量架构裁决；不新增产品能力、不削减既有要求）
- **适用基线**：Master PRD V2.2 / Engineering Roadmap V2.2 / V3.1 自主研发总授权
- **生效方式**：经所有者正式裁决后，以增量 ADR 登记至 `docs/governance/BASELINE_MANIFEST.json`，精确覆盖基线中与外部分支保护阶段归属相关的条款；不覆盖基线原件，不重写无关章节，不变更 V3.1 自主研发授权。

---

## 0. 裁决定位与全局约束

本裁决仅调整「外部分支保护」相关门禁在阶段路线中的归属，回应 Phase 0 外部保护局部受阻的现实（仓库计划限制、成本与权限约束），不改变任何最终产品能力与安全要求。本文件忠实记录所有者 2026-11-27 裁决五条要点，不得扩围或改写含义；已批准不等于已实现，各阶段验收状态仍按真实证据登记。

## 1. 阶段门禁归属调整（五项裁决）

1. Phase 0 仅要求外部分支保护「可行性调查、风险登记、临时研发隔离方案真实验证」。
2. 外部分支保护「正式配置及真实正负向验收」后移至 Phase 6。
3. Phase 1–5 在安全隔离迁移环境正常推进，须确保研发 Agent 无法绕过隔离改正式分支。
4. Phase 6 未通过真实外部分支保护 + Merge Gate 验收，不得进入 Phase 7。
5. 保留 Master PRD V2.2 全部最终产品能力与安全要求。

## 2. 受影响文件与执行边界

- **Phase 0 门禁**：仅保留「可行性调查 + 风险登记 + 临时研发隔离方案真实验证」。P0-GIT 外部保护正式配置及真实正负向验收登记为 `DEFERRED_TO_PHASE_6`，不写 PASS、不以 `[实测]` 冒充验收。
- **Phase 6 门禁承接**：真实外部分支保护 + Merge Gate 验收为 Phase 6 退出前置；未通过不得进入 Phase 7。
- **Phase 1–5**：在安全隔离迁移环境正常推进；研发 Agent 禁止绕过隔离改正式分支（禁直推 `main`、禁强推、禁改写已推送历史，按既有约束执行）。
- **现行承载文件**：`docs/plans/phase0-phase1-contract-prep.md`（Phase 1 契约冻结准备状态行）与 `docs/standards/v2.2-coverage-matrix.md`（CORE-007 缺口口径与新增增量映射节）按本裁决调整；历史路线文档 `docs/plans/stage2-9-roadmap.md`、`docs/standards/autonomous-stage2-9-supplement.md` 相关表述保留原文，仅追加本裁决指向标注。
- **不修改**：`Plan/` 下 DOCX 原件、`docs/governance/V3.1_AUTONOMY_MANDATE.md`、`docs/progress/PROJECT_STATE.md`（总管自写）、权威索引既有 files 条目与 `frozen_phase_contracts` 完整保留。

## 3. 归档与生效清单

- 登记位置：`BASELINE_MANIFEST.json` files 新增 architecture_delta / version=`ADR-09_FINAL` / status=ACTIVE / effective_date=2026-11-27 / coverage_refs 引用本 ADR 自身小节及受影响 PRD、Roadmap、V3.1 章节。
- 校验器适配：`scripts/verify_baseline_manifest.py` 的 ADR 前缀白名单扩至 `ADR-08 §` 与 `ADR-09 §`（保持章节标记强制与非法前缀/裸串拒绝语义不变）；ACTIVE architecture_delta 允许多条并存（`(kind, version)` 唯一性约束不变），配套靶向单测。
- 本裁决不改变任何 CORE/E2E 现行状态；受影响映射见 `docs/standards/v2.2-coverage-matrix.md` §9。
