# Nana Space

Nana Space 是 Nana Core 的 Web 和 Android 客户端。默认构建使用 v2 宿主 API，Web 和 Android 共用界面及数据契约。
已安装制品的源码和签名以[交付索引](../../docs/guides/deliveries.md)为准。当前产品候选以
[B 的交接](../../docs/nana_next_experience/CODEX_B_QUEUE.md)和对应 Git 提交为准。

## 开发

使用现役 CI 的 Node.js 24。从此目录运行：

```sh
npm ci
npm run dev
npm test
npm run build
```

`npm run dev:demo` 提供独立演示场景。真实宿主接入使用原 BFF 和已授权的开发 Core。
在 `npm run build` 后运行 `npm run test:v3` 做受控浏览器回归。真实开发 Core 的 TLS 联调从仓库根启动
`PYTHONPATH=src:. .venv/bin/python -m tools.nana_first_life_android_v2.dev_serve --work /tmp/nana-space-dev`，
再从应用目录运行 `NANA_V2_TARGET=/tmp/nana-space-dev/target.json npm run test:v2`。
选用尚未创建的工作目录。测试截图写入 Playwright 的 `test-results`。
浏览器选择顺序为显式 `NANA_BROWSER_PATH`、宿主 Chromium、Playwright 自带 Chromium。
首次使用 Playwright 发行版可运行 `npx playwright install chromium`。测试环境见对应 [Playwright 配置](playwright.v3.config.ts)和[现役 CI](../../.github/workflows/nana-next-qualification.yml)。

Android 使用含 javac 的 JDK 21、SDK Platform 35、Build Tools 34.0.0 和仓库 Gradle Wrapper。设置本地 SDK 后运行
`npm run android:debug`，从同一 Web 构建同步 Capacitor 并构建 `life.nana.space.dev`。
当前源码的版本码见 [Gradle 配置](android/app/build.gradle)。本地 debug 包与交付包的升级关系需核对签名。

## 模块入口

| 职责 | 入口 |
|---|---|
| 现役界面与导航 | [LiveSpace](src/features/LiveSpace.tsx)、[v3 页面与导航](src/features/v3/)、[模型设置](src/features/next/) |
| 共用组件、样式和本地偏好 | [组件](src/components/)、[全局样式](src/styles.css)、[本地偏好](src/app/preferences.ts) |
| API 与视图数据 | [v2 客户端](src/data/v2.ts)、[生成类型](src/data/v2.generated.ts)、[JSON Schema](../../contracts/nana-space-live-v2/) |
| 手机原生桥 | [Android 插件](android/app/src/main/java/life/nana/space/NanaHostPlugin.java) |
| 服务端授权、会话与配置 | [Core BFF](../../src/nana_core/life/live_api/)、[便携宿主](../../packaging/portable/host_gateway.py) |
| 演示与早期适配 | [演示适配器](src/data/demo.ts)、[早期开发网关](gateway/)、[兼容回归](gateway_tests/) |

新增平台和配置界面沿用原 BFF 的作用域、角色、结果和 UNKNOWN 规则。Web 使用现有 v2 客户端，
Android 处理设备侧连接与原生凭据输入。按原 Schema 生成客户端契约时运行：

```sh
# 从仓库根执行
PYTHONPATH=src:. .venv/bin/python -m tools.nana_first_life_android_v2.schema
```

原 [V1/V3 说明](https://github.com/xuni7-ui/nana-core/blob/5a790bf32fe1e00251c4d2bc6aefdc070073d9fb/apps/nana-space/README.md)和
[早期预览与接入](docs/HANDOFF.md)留作版本历史。素材来源见 [ASSETS](docs/ASSETS.md)。
