# V2.1 首段持续语境与平台输入回归

[实测] DOMAIN S2/S5/S6/S7 Advanced。基线 d43c794a 的正常 HTTP 入口中，原回复生成返回空草稿时，已接纳的「不是周五，是周六」没有继续共用回应目的。原 C 已接纳的纠正现在可以在任何一次渲染结束时承接前一条未回答输入，复用原会话、来源和回执。被替换的回复无最终文字，不多发新的模型请求。受控场景共四次既定阶段模型请求，随后回执重读为零调用。原授权、单 Store 与等待上限沿用现有值。 [基线](dialogue-baseline.txt) · [45 项相关回归](dialogue.txt)

[实测] 继承 PR38 固定 e004e792 的两项后端差额。B站按匹配 CID 选择分 P 时长，复现 5 秒分 P 被记为 600 秒；分 P 无法匹配时只保留元数据。QQ 心跳明确离线时暂停新消息与操作，继续接纳已认证通道的撤回通知，后续明确在线可恢复，不重发旧动作。撤回通知仅保留原诊断与处理路径，无新增自动撤权。未改 Web/APK，现有客户端按原“需要重新登录或更新授权”状态显示。 [PR38](https://github.com/xuni7-ui/nana-core/pull/38) · [视频基线](video-baseline.txt) · [55 项平台回归](platform.txt)

[文档] PR37/39/40 固定头分别为 66eb93b5 / 5db1b717 / 7856765f。37 提供独立视频材料及受控对照；39 差额为交接和浏览器测试；40 有独立 Ollama 协议及小模型实跑证据，未进入原 Core 相同输入/预算的实聊。四项 PR 现场均开放；PR38 本批只吸收后端差额。 [PR37](https://github.com/xuni7-ui/nana-core/pull/37) · [PR39](https://github.com/xuni7-ui/nana-core/pull/39) · [PR40](https://github.com/xuni7-ui/nana-core/pull/40)

[实测] 运行均由回环夹具驱动。覆盖纠正来源和成组回复，实际模型理解、多个并行群话题、真人和长期验收均待。d3279077 联合候选早于本修改。未启用生产或真实账号外发。

[实测] 6cb9d774 源码的 313 文件便携 Core 实际离线安装与预检通过。单独安装的同源 NanaLink wheel 核对了 323 个包内源码文件。Core 安装内复验 HTTP 纠正和分 P 两项；侧车安装内复验离线恢复、撤回两项。原 Core 便携槽只包含桥接功能，首次在该槽中附带侧车测试时无法收集 sidecar 模块；后者由实际独立安装的 wheel 提供。CPython 3.12.14、SQLite 3.53.1，模型为回环夹具。联合包保存在工作区，独立重解压及摘要通过；Web、APK 与回退 Core 继承 d3279077 联合候选中的原字节，未重新构建。 [Core构建](build.json) · [Core复验](core-tests.txt) · [侧车复验](side-tests.txt) · [联合清单](bundle-manifest.json) · [摘要](bundle.sha256)
