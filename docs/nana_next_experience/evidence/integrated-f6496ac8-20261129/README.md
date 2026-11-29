# 日期回忆、关系链接与兼容回退的受控联合候选

Core 与 NanaLink wheel 固定源码 `f6496ac88db7012a664a6cce56eb044fed017f65`。Web 和 Android 调试包使用固定 `3255024` 制品，重新核对实际字节和当前客户端源码差额，沿用原 74 个构建输入及 APK 内 42 项 Web 资产验证。编译器、APK 签名和版本未重新生成。 [清单](bundle-manifest.json) · [摘要](bundle.sha256) · [安装](HANDOFF.md) · [来源](clients-and-wheel.txt)

S2、S3 与 S6 上下文优化。普通已绑定对话直接用原来源、状态和隐私校验读取有效承诺及项目链接。旧路径先读无关经历正文，再丢弃同批构建出的计划及承诺详情。相同合成输入中无关正文读取从 24 降到 0，当前关系链接保留，来源撤回后从下一次包移除。原完整关系视图仍供其原消费者。79 项相关和 1 项撤回复验通过。该读数不代表整次请求 Token 或延迟。 [基线](dialogue-load-baseline.txt) · [回归](dialogue-related.txt) · [撤回](dialogue-withdrawal.txt)

两槽和 Web 从最终归档独立解开，19 项清单校验及外层摘要核对通过。按交付手册离线安装，两槽预检和侧车配置检查通过。实际安装 Core 7 项覆盖选择、日期、撤回、学习和待处理恢复，4 项 HTTP 与真实本地静态资源通过，涵盖十视图、反馈、原生会话和 QQ 合成目标。真实开发宿主同一库停机 453e0cc4 往返，原身份、谱系与未处理调度保持。 [安装](handoff-install-results.txt) · [Core](installed.txt) · [HTTP](gateway.txt) · [回退](lifecycle.txt)

侧车默认安装缺少可选 Pillow 时，视频帧能力正确关闭。此配置下首轮 38 通过、1 项期望画面能力可用而失败。由同一归档轮包补装固定 Pillow 12.3.0 后，安装侧车 39 通过。 [首次](side-tests-without-visual-extra.txt) · [复验](side-tests.txt)

当前环境归档在 `/dev/shm/nana-joined-recall.0Uh1sP/nana-controlled-f6496ac8.tar.gz`。该路径随环境生命周期。Git 中保留校验、输入来源及安装收据。真实模型、实际平台发送、真机、实际自然度、跨日生活与生产验收保持开放。远端 CURRENT 仍选 266272a 与 409。

固定包完成后补验原 S3/S4 关系意见与内在倾向在正常运行中的后续选择 12 项，以及 S10 原 G 反例和独立复审 3 项。业务模块均从同一固定安装槽读取。证据采用虚拟时间及受控 Provider。 [关系后续行为](installed-s3-life.txt) · [S10 后续验证](installed-s10-meta.txt)
