# 固定 c261cb10 笔记复验恢复的包内验证

[实测] 固定源码 `c261cb10177333e47bd1232a10c036f2d8c3d71e`，保留 `HOST_VAULT`、`PUBLIC_VIDEO_FRAMES` 和 `NANALINK`，原白名单构造 313 文件 Core 包。SHA-256 `b4a7845cb587250ea0b7186d15726c18b35c0ee1405a79eeb465631ee1f29263`。独立解包，312 项内部清单校验通过。归档和原解包器保存在 `/tmp/nana-note-review-restart.vHaqwg/build-c261cb10177333e47bd1232a10c036f2d8c3d71e/`。

[实测] 用上版同锁独立离线依赖运行本包，确认所加载 143 个 Core 模块均来自解包。包内通过新旧待复验中断与同主体去重三项。GitHub 的同提交定向检查通过，无真实模型调用。 [定向 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47311019313)

此包的全新依赖安装仍待资源；上一固定 `112011b7` 的全量工作流独立推进，需核对实际离线安装步骤和归档回执。交付指针经远端确认仍为 Core `266272a` 和 APK `409`。真实模型、真机、长期运行及生产验收保持开放。 [全量 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47310245375)
