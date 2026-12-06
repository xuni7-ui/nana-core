# Android 接入前的证书生命周期证据

S4/S7 Advanced。固定运行候选 `af8c525c36f62f381b839d19066d8877beef04cc` 的已安装维护程序与原 Core。沿用 390px 恢复闭环证据，本轮仅测试证书生命周期。 [Android 最短接入步骤](../../../../packaging/portable/maintenance/ANDROID_OPERATOR_CERT.md)

- [文档] Android KeyChain 支持用户 PKCS#12 导入；Chrome Android 的人工选择交给系统 KeyChain。仍需在目标设备核实系统菜单、设备策略、选择器及服务器证书链。 [Android KeyChain](https://developer.android.com/reference/android/security/KeyChain) · [Chromium Android 选择流程](https://chromium.googlesource.com/chromium/src/+/4b9b39fbc3d894ca4eb1a7e2008dd8e829403/components/browser_ui/client_certificate/android/java/src/org/chromium/components/browser_ui/client_certificate/SSLClientCertificateRequest.java#215)
- [实测] 同一测试 CA 的两个叶证书分别构建为加密 `.p12`，OpenSSL 重新导入且校对叶证书和密钥匹配，重新导入的密钥实际用于双向 HTTPS。单独重启独立维护服务以替换指纹登记，旧证书从 200 变为 403，新证书从 403 变为 200。旧证书访问页面、状态及恢复动作均为 403，恢复尝试为零。
- [实测] 开始前、两轮 TLS 访问后及证书切换完成时，比对原 Core 的主体、谱系、PID、进程启动标记、boot ID 和 owner epoch，结果一致。原控制通道就绪。测试只开私有网络命名空间内的回环，脚本退出时清理包含临时 CA、客户端私钥、口令及 `.p12` 的本地目录。
- [未验] SDK 的 ADB 列表为空，执行环境没有可用 Android 模拟器。没有做 Android 菜单点击、证书选择或外部宿主连接。目标手机需实测 `.p12` 导入、Chrome 选证书、真实私网可达及撤权后旧证书拒绝。另保留原宿主及公网资格。 [机器可读结果](verification.json)

## 复现

用现有离线包安装原候选。只需系统 OpenSSL 和候选的解释器。本实验没有运行 390px 浏览器、原 Web、原恢复流程或模型。

```sh
bundle=/absolute/path/to/installed/nana
"$bundle/.venv/bin/python" -B -I \
  tools/nana_first_life_android_v2/maintenance_certificate_lifecycle_probe.py \
  --bundle "$bundle"
```
