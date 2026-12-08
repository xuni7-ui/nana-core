# Space c2c372ed · Web 固定候选

固定 Web 源码 `c2c372ede145e4039546cafffba971503d9a1547`，Space 子树 `62dea71fd4c522b1f5d1f963d30a3fcf9845eabd`。收录 `cafd85b5` 的口令登录辨错和 `c2c372ed` 的高级预设隔离，继承 `aa4e792e` 已验证的聊天修复。锁文件与上批相同，用原工艺离线构建一次。Web 归档为 672375 字节。 [归档 SHA-256](SHA256SUMS)

复用通过包内 319 项校验的固定 Core `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`，归档 SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。 [原 Core 复建与解包器](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

390×480 Chromium 从原隔离 HTTPS 网关读到的 HTML 和 LiveSpace 与解包文件字节一致。准备阶段用原宿主 API 保存一条合成供应商并绑定内存凭据。随后从原 Web 登录进入高级配置，A→B→A 切换清空旧目标并禁用注册。切换期间浏览器零配置写入，原设置和凭据状态读回一致，合成密钥未进入页面或 Web Storage。目录及推理调用为零。口令错误及断线行为继承 `cafd85b5` 的定向验收。APK、正式签名及真机资格沿原交接。 [脱敏回执](receipt.json)

## 固定复建

从 `dev/b-pr42-space-handoff` 检出。用 Node 24.22.1、npm 11.9.0、GNU tar 和 gzip，运行[原锁定构建与归档命令](../space-web-d8b75e63/README.md#固定-web-复建)，替换以下三项。有锁定缓存时可设置 `npm_config_offline=true`。原归档未长期托管，换账户后从 Git 复建并核对 SHA。

```sh
revision=c2c372ede145e4039546cafffba971503d9a1547
checksums="$PWD/docs/nana_next_experience/evidence/space-web-c2c372ed/SHA256SUMS"
output="$PWD/delivery-c2c372ed"
```

## 单链路复验

校验并解包 Web 和固定 Core，核对 Core 包内清单。准备固定 Core 源码检出、包含该版本开发依赖的 Python 3.12 和按 Space 锁安装 Playwright 的目录。以下路径变量均为绝对路径。 `web_root` 指解出的 `nana-space-web`，`core_package` 指解包的 Core，`web_project` 指含 Playwright 的 Space 源码目录。复用原隔离 HTTPS 入口及回环夹具。

```sh
evidence="$PWD/docs/nana_next_experience/evidence"
probe=$(mktemp -d)
logs=$(mktemp -d)
cp "$evidence/space-web-d4c44d13/serve.py" "$evidence/space-web-d4c44d13/run-installed.sh" "$probe/"
cp "$evidence/space-web-c2c372ed/browser.mjs" "$probe/"
bash "$probe/run-installed.sh" "$logs" "$web_root" "$web_project" \
  "$core_checkout" "$core_package/src" "$py"
```
