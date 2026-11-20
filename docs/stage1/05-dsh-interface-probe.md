# DS Bot / DSH v0.3.8 扩展接口探测

| 项目 | 内容 |
|---|---|
| 版本 | v0.1 |
| CORE | CORE-006、CORE-012 |
| 结论 | 未发现可直接用于中央控制面的稳定外部扩展 API；采用独立适配层 |
| 方式 | 只读解析 `app.asar`、读取包元数据/README；未修改安装包、未调用模型 |

## 1. 本机安装事实

| 检查 | 结果 | 等级 |
|---|---|---|
| `app.asar` | `E:\Autoloop\trial\app\resources\app.asar`，310,161,801 bytes | `[实测]` |
| 应用包 | `name=dsbot`、`version=0.3.8`、main=`src/main.mjs` | `[实测]` |
| 顶层目录 | `engine`、`src`、`ui`、`node_modules`、`assets`、`scripts`、`test` | `[实测]` |
| `engine/package.json` | `dsbot-engine` 0.2.1；依赖 `dsh-plugin-manager`、`dsh-api-*`、`dsh-host-webserver` 等 | `[实测]` |
| 顶层 `plugin`/`extension` 目录 | 未发现 | `[实测]` |

## 2. 可用协议/插件包

| 包 | 作用 | 是否适合本项目 |
|---|---|---|
| `@deepseek-ai/dsh-plugin-manager` | 管理 profile 组合包：安装/启停/选择 bundle，依赖 pnpm 与 Host 激活 | 不适合；会修改 profile/依赖，不是外部账本接口 |
| `@deepseek-ai/dsh-sdk-protocol` | JSON-RPC stdio SDK 协议（initialize、session/prompt、session/query、resume、通知） | 可作为未来宿主适配参考；预发布无兼容承诺 |
| `@deepseek-ai/dsh-hook-protocol` | Claude Code/Codex 钩子拦截 | 不适合作为中央账本接口 |

## 3. 安全最小实验

只读步骤：

1. 解析 asar header，读取 `package.json` 与 `engine/package.json`；
2. 遍历 asar 文件树，查找 `plugin`/`extension`/`sdk` 目录；
3. 提取 `dsh-plugin-manager`、`dsh-sdk-protocol`、`dsh-hook-protocol` 的 `package.json` 与 README；
4. 未执行任何 DSH 安装/启停，未调用模型，未写安装目录。

结果：

- 存在内部插件管理/SDK 协议，但没有可直接从外部注入任务/账本事件的稳定扩展入口；
- 插件管理会修改 profile、pnpm 依赖和 Host 激活，不属于“中央控制面 API”；
- SDK 协议明确处于预发布、无兼容承诺，且面向会话/运行时，不是任务账本；
- 因此当前不绑定 DSH，设计独立 `HostAdapter`。

## 4. 适配层设计

- `control_plane/adapters/base.py` 定义 `HostAdapter`：`status()`、`emit(event)`；
- `LocalOnlyAdapter` 明确未连接，避免把“未验证”当“已接入”；
- 未来可实现 `DSHAdapter`：通过 SDK JSON-RPC/宿主桥接发送任务事件，但必须：
  - 不修改安装包；
  - 单独验证许可与安全边界；
  - 失败时账本仍可独立运行；
  - 不将 DSH 内部状态写回为第二套账本。

## 5. 未验证与限制

- SDK 协议真实连接、会话恢复、事件订阅未实测 `[待验证]`；
- 插件 manager 的 Host 环境、pnpm 构建/许可未在本批使用 `[待验证]`；
- DSH 版本升级兼容性无保证 `[待验证]`；
- 本批中央服务不依赖 DSH，可作为独立进程运行 `[实测]`。