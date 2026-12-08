# Space aa4e792e · Web 固定候选

Web 源码 `aa4e792e8e1618f9891cab65aebb94885101fe29`，Space 子树 `8a0e2f107b516ee29731995c1a5fdd9205ca3c3e`。纳入 `cee765be` 中文选词防误发和 `aa4e792e` 单条消息原回执已核验但无正文的提示。沿用原锁及归档工艺，离线构建一次。归档 `web.tar.gz` 为 672339 字节，SHA-256 为 `848383fec26fca5022f43e86d6fa0e44557a162ed024cf7dced6c0d4a6d373cc`。 [摘要](SHA256SUMS)

配套 Core `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`，原归档 SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。解包器、归档及 Core 包内 319 项摘要均通过。 [原 Core 复建与校验](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

390×480 Chromium 从干净解包后的原 HTTPS 网关加载 HTML 和 LiveSpace，两项字节与归档一致。合成中文选词确认后提交为零，补全拼音后手动发送一次。浏览器丢弃原响应，隔离夹具仅清除该编号的易失正文缓存，再由原账本和原网关按同编号返回 VERIFIED 空结果。页面从「等待核验」转到「已核验 · 无正文」，保留新草稿，只有一次消息提交和一次原回执查询。Core 记录一条输入，环回回复为合成数据，零外部模型调用。正文可恢复的对照沿用 `aa4e792e` 原定向证据。系统输入法、正式宿主、APK 签发和真机安装仍待原资格。 [本轮脱敏回执](receipt.json)

## 固定复建

检出 `dev/b-pr42-space-handoff`。使用 Node 24.22.1、npm 11.9.0、GNU tar 和 gzip，运行[原锁定构建与归档命令](../space-web-d8b75e63/README.md#固定-web-复建)，替换下列三项。依赖已缓存时可设置 `npm_config_offline=true`。复建完成会核对本页所列 SHA。

```sh
revision=aa4e792e8e1618f9891cab65aebb94885101fe29
checksums="$PWD/docs/nana_next_experience/evidence/space-web-aa4e792e/SHA256SUMS"
output="$PWD/delivery-aa4e792e"
```

未找到能保存并验证此批原始字节可取的现有私有持久渠道。跨账户交接使用仓库内的固定源码、复建命令与校验。归档文件未长期托管。

## 单链路复验

校验两个归档摘要后，分别解包到新目录，再用 Core 包内 `SHA256SUMS` 核验解包内容。准备固定 Core 源码 `e47bab4b`、已装该版本开发依赖的 Python 3.12、按 Space 锁装有 Playwright 的项目目录和 `/usr/bin/chromium`。下面各变量是绝对路径。脚本使用仅有回环的网络及原开发自签 TLS 凭据，模拟浏览器丢包与单条缓存移除。

```sh
logs=$(mktemp -d)
bash docs/nana_next_experience/evidence/space-web-aa4e792e/run-installed.sh \
  "$logs" "$web_root" "$web_project" "$core_checkout" "$core_package/src" "$py"
```
