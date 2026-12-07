# Space 1e172153 · Web 固定候选

固定检出 `1e172153db0b7463fc92a7c0efd55196a615cb6d`，Space 子树 `a89f4ea34a0e53ebcfc821965da9934930be2fc6`，与产品源码 `bd44acdc` 一致。原 `7a6ad541` 归档已含 `f31974a6` 窄屏返回修复。本批另外包含 `11a77f86` 的默认模型切换回执指路及 `bd44acdc` 的记忆重连提示。回执指路沿用 390px 受控 BFF 证据，窄屏返回沿用隔离浏览器证据。 [默认模型回执](https://github.com/xuni7-ui/nana-core/commit/11a77f8625e3a8faab4c45af6b4c81c631c3e62a) · [窄屏返回](https://github.com/xuni7-ui/nana-core/commit/f31974a6)

与原 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24` Core 归档配对，Core SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。新目录解包，Core 包内 319 项摘要通过。390px Chromium 的 HTML 和 LiveSpace 模块均由原隔离 HTTPS BFF 直接提供，与 Web 归档逐字一致。只复验记忆重连。夹具持有原快照读锁时，同一主体成功认证、记忆读取超时，页面显示待核实。释放后原 CURRENT 投影只返回一条获准 PUBLIC 记录，旧 PROJECT 记录没有出现。恢复零写入，模型和外部操作均为零。 [脱敏回执](receipt.json) · [原 Core 制品及校验](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

## 固定复建

使用 Node 24.22.1、npm 11.9.0、GNU tar 与 gzip，在 B Space 分支检出根目录执行[原锁定构建与归档命令](../space-web-d8b75e63/README.md#固定-web-复建)。三项取值如下。

```sh
revision=1e172153db0b7463fc92a7c0efd55196a615cb6d
checksums="$PWD/docs/nana_next_experience/evidence/space-web-1e172153/SHA256SUMS"
output="$PWD/delivery-1e172153"
```

本次锁文件与 `7a6ad541` 相同，命中原离线缓存。归档可从仓库固定源码复建并核对 [SHA256SUMS](SHA256SUMS)，现有归档保留于隔离交付目录。

## 单链路复验

验证两个归档摘要后，在新目录解开 Web 与原 Core，并核对原 Core 包内 `SHA256SUMS`。准备相同固定 Core 源码检出及含该版本开发依赖的 Python 3.12。下面变量均为绝对路径。 `web_root` 指解出的 `nana-space-web`，`web_project` 指按锁装有 Playwright 的 Space 目录，`evidence` 指本目录。脚本沿原回环隔离，只读复验通过 BFF 实际装载和记忆重连。

```sh
logs=$(mktemp -d)
bash "$evidence/run-installed.sh" "$logs" "$web_root" "$web_project" "$core_checkout" "$core_package/src" "$py" \
  "$(dirname "$evidence")/space-memory-reconnect"
```

正式宿主、线上部署、Android 和 Apple 真机及正式签发仍沿原资格。Web 一次合批，APK 与 Core 归档沿用既有版本。
