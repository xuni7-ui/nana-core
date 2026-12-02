# Nana Space

Nana Space 是同一 Nana Core 主体的 Web 与移动客户端。日常空间包含对话、记忆和成长，管理界面包含模型、平台、设备、权限与恢复。组合版本按交付描述匹配客户端和宿主。[交付版本](../../docs/guides/deliveries.md)

## 本地开发

用 Node.js 24，先安装项目锁定依赖并构建。本地 Vite 开发界面可用 `npm run dev`，独立演示使用 `npm run dev:demo`。

```sh
npm ci
npm test
npm run build
```

要连接真实的隔离开发 Core，从仓库根目录启动以下命令。BFF 使用同源 TLS 提供 Web 构建和 API。选用尚未创建的工作目录。

```sh
PYTHONPATH=src:. .venv/bin/python -m tools.nana_space.dev_serve --work /tmp/nana-space-dev
```

应用目录内 `npm run test:browser` 执行界面验证；`NANA_V2_TARGET=/tmp/nana-space-dev/target.json npm run test:gateway` 验证真实开发 Core。浏览器可通过 `NANA_BROWSER_PATH` 显式选择。报告写入 Playwright 输出目录。

## 移动端

Android 使用 JDK 21、SDK Platform 35 与 Build Tools 34.0.0，运行 `npm run android:debug`。调试包复用同一 Web 构建。Apple 安装与候选工程见 [iPhone 和 iPad](apple/README.md)。签名证书和实机升级按目标交付验证。

## 代码归属

- [应用外壳](src/features/LiveSpace.tsx)组织导航、会话和宿主投影。
- [对话](src/features/conversation/) · [记忆](src/features/memory/) · [模型](src/features/models/) · [连接](src/features/connections/) · [生活](src/features/life/) · [操作回执](src/features/operations/)分属产品目录。
- [Web API 客户端](src/data/v2.ts)与[版本契约](../../contracts/nana-space-live-v2/)共用，原生桥负责本机设备侧连接和凭据。
- 早期同 Core 联调和独立演示保持兼容入口。公开验证不使用生产主体。[素材来源](docs/ASSETS.md) · [依赖](docs/DEPENDENCIES.md)
