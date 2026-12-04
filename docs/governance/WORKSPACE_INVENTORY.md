# Phase 0 工作区资产盘点

审计和迁移起点为 `c121297d654e46410a8cf1edc229e01101989414`。盘点时主工作区为 `feat/gui-workbench-cinnabar @ e3b6751`，有独立在制改动。盘点结合 Git 状态、原件 SHA-256 和千巡只读回执。以下路径相对于仓库根。

| 状态 | 资产 | 处理与证据 |
| --- | --- | --- |
| ACTIVE | V2.2 产品及路线原件、V3.1 授权 | 按 [权威索引](BASELINE_MANIFEST.json) 校验。签发原始来源保留在主工作区，候选工作树新增字节一致副本及规范化授权 |
| ACTIVE | `control_plane/`、`migrations/`、`tests/`、`evidence/`、通用控制面 CI | 保留现有结构和迁移序列 001–013。是否满足 V2.2 由分期真实回归核验 |
| REUSABLE | 旧 Stage 0–7 已集成源码、验证脚本及测试 | 旧工程结果作为候选复用依据。历史集成见 [台账](../reports/hungerg-historical-integration-ledger.md) |
| ARCHIVED | V1.0 和 V3.2 DOCX、旧 Stage 1 文档、历史报告、W12 冻结资产 | 迁移树保留批准原件及原路径；主树现有归档副本的 SHA-256 与 HEAD 相同。旧缺陷见 [收口报告](../reports/historical-defects-final-closure.md) |
| DEPRECATED | 旧 Stage 2–9 路线、补充协议及旧覆盖矩阵 | 保留历史引用。有效路线以 V2.2 为准 |
| QUARANTINED | 主树 GUI 在制品、未准入 Stage 8 工作树、私人便签及孤立 `chore/stage0-bootstrap` | 主树 GUI 三个 web 文件、两个 GUI 测试、logo 和 frontend 素材需保留。Stage 8 工作树保持隔离。孤立历史禁止推送、合流或改写 |
| QUARANTINED | `data/` 运行数据库及 WAL/SHM、可再生预览与缓存 | Git 已忽略运行数据。恢复演练只用临时隔离数据库。主树运行文件、预览及缓存保留 |

本轮整理在迁移工作树进行。Git 比对显示迁移起点与核对的远端 `main` 一致。根工作区、其他工作树、历史证据、CI 和运行态数据库均由原所有者保留。
