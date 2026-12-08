# Space d4c44d13 · Web 固定候选

固定 Web 源码 `d4c44d131ca9f9c66d93e0d3991cee2e96fdc6b1`，Space 子树 `2e434aee090f24c735974327ce79203c05ad4835`。包含 `4c28666a` 的已保存模型显示、`bf9a9f72` 的过期预检隔离及 `d4c44d13` 的多端确认冲突提示。与已交接的 `e47bab4b` Core 配对。 [Core 制品及校验](../space-web-1e172153/README.md) · [归档摘要](SHA256SUMS)

本轮用原锁只构建一次，在新目录解包 Web 和原 Core。Core 内 319 项摘要通过。390px Chromium 直接从原隔离 HTTPS 网关加载解包后的 HTML 与 LiveSpace，字节与归档一致。只走默认模型确认的多端冲突路径。第二客户端先写入，原网关拒绝唯一一次旧确认请求并返回 409。候选仍已保存、原默认仍在，无待核验提示、无重试。原生桥和目录用合成输入，网关预检、配置和拒绝为原实现，零推理。前两项沿用其源码验证。APK、签名、真机和正式环境沿用原交接。 [脱敏回执](receipt.json)

## 固定复建

从 `dev/b-pr42-space-handoff` 检出。使用 Node 24.22.1、npm 11.9.0、GNU tar 与 gzip，沿用[原构建和归档命令](../space-web-d8b75e63/README.md#固定-web-复建)，将命令中的三个变量替换如下。已有锁定依赖缓存时可离线执行。

```sh
revision=d4c44d131ca9f9c66d93e0d3991cee2e96fdc6b1
checksums="$PWD/docs/nana_next_experience/evidence/space-web-d4c44d13/SHA256SUMS"
output="$PWD/delivery-d4c44d13"
```

原 Web 文件保留在本次隔离环境的交付目录。换账户或执行器后，可按上方固定命令复建并核对摘要。

## 单链路复验

校验后分别解开上述 Web 和原 Core 包。准备固定 Core 源码 `e47bab4b`、已装其开发依赖的 Python 3.12 和原 Space 锁定的 Playwright。变量为绝对路径。 `web_root` 是解包的 `nana-space-web`，`web_project` 是含 Playwright 的 Space 目录，`core_package` 是解包的 Core 根目录。脚本自己进入仅有回环的隔离网络。

```sh
logs=$(mktemp -d)
bash docs/nana_next_experience/evidence/space-web-d4c44d13/run-installed.sh \
  "$logs" "$web_root" "$web_project" "$core_checkout" "$core_package/src" "$py"
```
