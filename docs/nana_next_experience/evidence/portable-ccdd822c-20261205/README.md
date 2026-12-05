# 固定 ccdd822c Core 完整功能便携候选

S1/S2/S4/S7/S8 Advanced，融合与交付。

- [实测] 固定 `ccdd822cc1dbaac677aa8972373f22ff22d412b4` 的 CI `47469427173` portable 通过。原构建器同源双次相等，在新目录校验并解包，离线安装 `HOST_VAULT`、`NANALINK`、`PUBLIC_VIDEO_FRAMES` 三项可选依赖。独立预检通过，SQLite 3.53.1，空环境无主体、无 UNKNOWN 模型请求。该次独立安装没有 bwrap，生成 Python 技能仍不可执行。测试进程的 175 个原 Core 模块均从实际安装目录导入，安装用例 10 通过，无失败或跳过。含压缩落库两项、历史实体绑定、原 G 课程落库前和 D 入队前后四项、QQ 丢回执保留 UNKNOWN 且重启不重送、B 站通知一次独立核验、QR 加密保管。平台均为自有回环夹具。 [固定安装 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47469427173)
- [实测] 安装报告 ZIP 经连接器下载，本地 SHA-256 `8b0888464ddbc95f44fc5128bc2535b74fedbe9bdea64674a4e3042b0003d30d` 与 GitHub 摘要一致，JUnit 为 10 通过（4.488 秒）。制品 ZIP 18,102,134 字节，GitHub SHA-256 `356cc91e5dac9c086e5eabcf00439c170f96486c7bdc83f51d7b70ffe63d1b07`，连接器返回了下载文件。Cloud shell 对该 ZIP 的直接取件返回 403，本地无此包的独立 ZIP 复算。制品保留到 2026-12-19 02:47:30 UTC。 [便携候选 ZIP](https://github.com/xuni7-ui/nana-core/actions/runs/47469427173/artifacts/15910723926) [安装报告 ZIP](https://github.com/xuni7-ui/nana-core/actions/runs/47469427173/artifacts/15911083308)
- [实测] 固定较早 `11c02dbee8849b8ba409d20a358026ef5bfafba6` 的 CI `47467401066` 原隔离环境与全量源码回归通过，JUnit 3370 通过、12 跳过、0 失败；报告 ZIP 已下载复算 SHA-256 `c4aa215cb3c7b4d741173c7bfe19df2616415722b629c21fd15d83ff88ef0028`。此 CI 的后续安装预检通过，包内测试因旧夹具路径 `No module named 'tests'` 失败，未生成可用候选 ZIP。该失败在上述后继处理。对应 Web 构建、105 Vitest 与 168 Playwright 通过；`apps/nana-space` 和原 v2 契约在两固定版本间无差异。两处后继学习恢复源码另有 79 项定向 CI，装包覆盖四个中断点。 [前一全量 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47467401066) [后继定向 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47468738328)
- [实测] 当前远端交付分支 `dc3806ec` 的指针仍是 Core `266272a` / Android `409`，`production_activation=false`。新候选与 B 的客户端工作保持分开交付，可按上述固定包走原开发安装链。没有生产、真实账号、设备、新付费模型或长期体验资格。 [当前交付指针](https://github.com/xuni7-ui/nana-core/blob/dc3806ecfe581695f3d855ecc33f8364bce08448/deliveries/nana-space-next/CURRENT-DELIVERY.json)

[日志指纹](logs.sha256)
