# Android Chrome 操作者证书

Android 提供系统级 PKCS#12 导入，Chrome 的人工选择路径使用 Android KeyChain。标准接入方式是把带私钥的 `.p12` 安装到 Chrome 所在的设备配置文件。具体菜单文字随 Android 版本和厂商变化。设备管理策略可能阻止用户安装或选择。当前证据为平台源码核对及本机 TLS 实测，Android 上的导入和选择尚待真机核验。 [Android KeyChain](https://developer.android.com/reference/android/security/KeyChain) · [Chromium 的 Android 选择流程](https://chromium.googlesource.com/chromium/src/+/4b9b39fbc3d894ca4eb1a7e2008dd8d88e829403/components/browser_ui/client_certificate/android/java/src/org/chromium/components/browser_ui/client_certificate/SSLClientCertificateRequest.java#215)

## 安装与连接

1. 从获准的本地签发设备直接传入密码保护的 `.p12`，例如有线复制。口令单独交给操作者。保留已登记的 HTTPS 地址与证书别名。私钥和 `.p12` 不上传到代码仓库、聊天或云盘。
2. 在手机「设置 → 安全与隐私 → 更多安全设置 → 加密与凭据 → 安装证书」选择「VPN 和应用用户证书」，打开 `.p12`，输入口令并确认别名。设备若要求，先设本机屏幕锁。导入成功后删除手机文件管理器里的临时 `.p12` 副本。 [Pixel 设置与移除路径](https://support.google.com/pixelphone/answer/2844832?hl=en) · [AOSP 证书类型菜单](https://android.googlesource.com/platform/packages/apps/Settings/+/f0e052dc28e951f78510877cfda19f69dddf4435/res/values-en-rCA/strings.xml)
3. 连接已授权私网，在 Chrome 直接打开登记的 HTTPS 地址。在系统证书选择器选该别名，确认显示「Nana 独立维护」。若 Chrome 提示服务器不可信，先核对名称及已有受信服务器证书链。若换发后仍使用旧选择，结束 Chrome 进程再打开，在选择器中选新别名。客户端签发 CA 和服务器信任分别管理。

## 换发与移除

1. 宿主使用单个 `--operator-fingerprint` 登记。换发后以新叶证书的 DER SHA-256 替换旧值，仅重启独立维护单元。新旧不能并行授权，切换期间维护入口会短暂重连。没有继任操作者时停用该独立 HTTPS 入口。设备遗失时先在宿主撤权。
2. 手机上进入「加密与凭据 → 用户凭据」，只删除这张旧证书。保留其他应用、Wi-Fi 和管理配置的凭据。用新别名再次进入维护页。在隔离宿主以旧证书复测应被拒绝，即使旧证书仍留在另一客户端。 [Pixel 单项凭据删除](https://support.google.com/pixelphone/answer/2844832?hl=en)

## 宿主签发与最低复测

使用登记客户端 CA 签发具备 `clientAuth` 用途的设备叶证书。以下命令在可信本地签发工作站执行，OpenSSL 会询问导出口令。仅在存在签发中间证书时用 `-certfile` 加入所需中间链。

```sh
umask 077
openssl pkcs12 -export -name Nana-Rescue -in operator.pem -inkey operator.key -out Nana-Rescue.p12
openssl x509 -in operator.pem -outform DER | sha256sum
```

Android 最低复测只需核对三件事。系统成功导入并且 Chrome 显示登记别名。选新证书能进入，宿主撤权后旧证书无法进入。移除旧凭据后仍能用新证书进入，宿主原 Core owner 和代际保持。旧证书访问拒绝限于 Nana 的操作者登记，其他服务的 CA 吊销由原签发方负责。
