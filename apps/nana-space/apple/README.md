# Nana Space for iPhone and iPad

## 在 Safari 安装

打开运行匹配新版 Web/BFF 的 Nana Space HTTPS 地址，在 Safari 的分享菜单选择「添加到主屏幕」。如果 iOS 显示「作为网页 App 打开」，请保持开启。随后从主屏幕图标打开，使用原主体 ID 与该宿主的会话口令登录。Safari 标签页与主屏幕应用可能各自要求登录。

主页通过应用清单打开现役 `source=live` 入口。网页应用使用同一个 Core、现有会话权限和原宿主数据，在线使用。安装图标、启动地址及清单由匹配的 Web/BFF 版本提供。

## 原生候选

原生工程需要 iOS/iPadOS 17 及以上。首次启动输入现有服务器的 HTTPS 地址，包括需要时的端口，随后使用同一 Web 登录。不同源使用各自的 WebKit 数据存储。客户端沿用 Web 的权限范围，原生模型密钥绑定等 Android 专属操作继续通过已有授权入口完成。

打开 `NanaSpace.xcodeproj`，选择 `NanaSpace` scheme，即可使用模拟器。物理设备需要在 Xcode 选择获授权的 Apple 签名团队和对应设备，公开分发走原签名团队的 TestFlight 或渠道。开发团队若要求唯一标识，应在签名前确定并保留同一标识用于升级。默认 Bundle ID 为 `life.nana.space`。

`Nana Space Apple candidate` 工作流验证 HTTPS 源约束，构建并尝试在模拟器安装启动，同时生成待签名设备 `.xcarchive`。模拟器 `.app` 与待签名 `.xcarchive` 用于开发验收，真机交付以原团队签发的 `.ipa` 为准。

工作流中的原生会话测试通过回环 HTTPS 运行原 BFF、鉴权和操作回执代码，并用受控宿主提供运行状态。测试覆盖应用重开后的会话恢复、原生确认对话框和宿主操作回执。真实 Core 进程与数据复验在 Linux 完成。
