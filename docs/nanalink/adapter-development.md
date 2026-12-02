# 开发 NanaLink 平台适配器

现役平台 SDK 位于 [`nana_core.nanalink.sdk`](../../src/nana_core/nanalink/sdk.py)。
平台只负责适配账号、会话、传输与证据，原 Core owner 继续处理主体判断、权限、行动及独立核验。

1. 以 `AdapterManifest` 声明适配器 ID、SemVer、SDK 版本、平台与许可。
   用 `Account` 绑定相同适配器 ID 和平台。
2. 按 `Adapter` 协议实现连接、断开、健康、能力、接收、发送和停机。输入使用 `Event` 和
   `Segment`，保留来源、平台时间和接收时间。网络错误和未确认效果沿用现有 `OperationReceipt`。
3. 在自己的 Python 分发包中通过 `nanalink.adapters` 注册入口。官方示例见仓库
   [pyproject](../../pyproject.toml)及 [FeedAdapter](../../src/nana_core/nanalink/feed.py)。
   宿主预先安装固定版本并明确批准入口名，再由 `install_adapter` 加载。
4. 将事件接入已有路由与 [Core bridge](../../src/nana_core/nanalink/core_bridge.py)。输入可提供平台观察，
   真实动作需经过原权限门与独立核验。由宿主管理停用、离线替换和回退。
5. 优先以受控连接器测试账号冲突、队列上限、重复事件、撤权、断线、UNKNOWN 与回退。
   保留未接真实账号的验证范围。 [SDK 测试](../../tests/nanalink/test_registry_media_feed.py)

已有接线与具体平台限制见 [NanaLink](README.md)。历史 AstrBot 插件使用其宿主自己的入口与许可。
