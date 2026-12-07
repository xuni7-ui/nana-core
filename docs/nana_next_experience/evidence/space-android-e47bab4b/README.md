# Nana Space Android 409 同源未签名候选

源码固定为 [e47bab4b](https://github.com/xuni7-ui/nana-core/commit/e47bab4b5c2fb0850e450ca6bfed37ce12b12f24)，Space 子树与 `d297b9ca` 一致。直接复用 [B 联合验收 8d5bb9fb](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md) 的 `web.tar.gz`，SHA-256 `e230fb4952255914c6a5b332e506b87ac9278077ea25d0a5593ef14fe75785bd`。旧 `aa79e29` 的包内入口为 `index-D7bPEyAC.js`。会话交付目录中检查的八个 Capacitor APK 均无同批 Web。旧包继续保留。

[包内实测](receipt.json) 由原离线 Gradle 工艺运行一次 `:app:assembleDebug`。新包 `nana-space-e47bab4b-dev-unsigned.apk` 为 4,763,764 字节，SHA-256 `87bd1d35705ad425a89f69c0850e9f6ca82c473ebdcfb57a0884afb6730865b2`。应用标识 `life.nana.space.dev`，版本 `409 / 4.0.9-next-debug`，最低 API 23，目标 API 35，入口为原 `life.nana.space.MainActivity`。

- APK 内 45 个 Web 文件与已验 Web 逐字节一致。入口 `index-BcEfmubu.js` 的 SHA-256 为 `d1d01cba88fcce4d46676ad94824712b7c362ac73ac5469b230998d92d3b9658`，与原 HTTPS 网关回执相同。另有 Capacitor 生成的两个 Cordova 文件。
- APK 与旧 `aa79e29` 的 439 个非 Web 文件逐字节一致，包括 DEX、AndroidManifest 和 Capacitor 配置。原信箱桥接及后台撤回通知沿用，另由原 `dexdump` 检查确认。ZIP 对齐通过。
- `apksigner` 确认包未签名。接续安装前需使用已安装 `.dev` 的原签名，核对签名和版本，再在获准真机原地升级并检查原数据。实际安装、升级、WebView 和系统输入法待验。原 Web/网关、JVM 和联合故障演练证据沿用。

## 复建入口

在隔离环境用原 JDK Temurin 21.0.5、Gradle 8.11.1、Android 平台 35、build-tools 34.0.0 及已有 Gradle 缓存。准备上方固定 Web 包并核对其摘要，使用 `package-lock.json` 对应依赖。先让 `KIT` 指向原工具链，`STAGE` 指向新空目录，`WEB_ARCHIVE` 指向绝对路径的固定 Web 包。从仓库根目录开始：

```sh
INIT=$(realpath docs/nana_next_experience/evidence/space-android-e47bab4b/unsigned-dev.gradle)
git archive e47bab4b5c2fb0850e450ca6bfed37ce12b12f24 apps/nana-space | tar -xf - -C "$STAGE"
cd "$STAGE/apps/nana-space"
printf '%s  %s\n' e230fb4952255914c6a5b332e506b87ac9278077ea25d0a5593ef14fe75785bd "$WEB_ARCHIVE" | sha256sum -c
tar -xzf "$WEB_ARCHIVE"
mv nana-space-web dist
npm_config_offline=true npm ci --include=dev --no-audit --no-fund
./node_modules/.bin/cap sync android
cd android
JAVA_HOME="$KIT/jdk" ANDROID_HOME="$KIT/sdk" ANDROID_SDK_ROOT="$KIT/sdk" \
  GRADLE_USER_HOME="$KIT/gradle-home" "$KIT/gradle-8.11.1/bin/gradle" \
  --offline --no-daemon --init-script "$INIT" :app:assembleDebug
```

输出为 `app/build/outputs/apk/debug/app-debug-unsigned.apk`。先核对包名、版本、签名状态和归档的 Web 内容。现有候选整包摘要见回执，第二次独立构建的整包逐字节复现尚未验证。APK 保存在会话交付目录，仓库保留构建输入和证据。
