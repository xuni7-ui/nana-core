# 许可证与来源

## Nana Core

原创 Core、Nana Space 和 NanaLink 软件的项目许可证由维护者确认。原有版权声明继续适用。公开构建只使用已登记的原创标识与源码背景。历史角色和插画素材的公开分发权单独确认。[Nana Space 素材来源](apps/nana-space/docs/ASSETS.md)

## 当前依赖与可选适配器

- Core 使用 CPython、SQLite、Pydantic 和项目声明中的依赖。客户端与本机桥接依赖按原锁文件和构建器获取。[Python 依赖](pyproject.toml) · [NanaLink 锁](requirements-nanalink.lock) · [Web 锁](apps/nana-space/package-lock.json) · [Android 工具链](apps/nana-space/android/gradle/wrapper/gradle-wrapper.properties)
- NanaLink 的可选官方适配器在独立 AstrBot 宿主中运行，使用宿主的现有 API。AstrBot 4.28.0 上游以 AGPL-3.0-or-later 发布。插件安装与分发按实际组合使用方式核对相应义务。[可选插件](plugins/README.md) · [AstrBot 上游](https://github.com/AstrBotDevs/AstrBot)
- B站归一化来自本仓库旧平台脚本的纯输入处理部分。旧来源及摘要可恢复。[现役实现](src/nana_core/nanalink/bilibili_events.py) · [历史源码](docs/reference/history.md)

## 历史派生资料

早期 AstrBot 补丁与 Iris 定制沿用各自 AGPL 许可和署名，保存在原固定树。旧版安装包保留随包依赖及许可。新增派生实现前需核对其组合范围、完整许可与源代码提供义务。[原来源登记](https://github.com/xuni7-ui/nana-core/blob/748cd0bed6f8be1fb6286919d58f54829e04d7bb/LICENSES_AND_PROVENANCE.md) · [交付与恢复](docs/guides/deliveries.md)
