# Space 406af6e3 · Web 配套候选

固定 Web 源码 `406af6e3e5e9c15a349a63ffe7f3192c87ba0fe1`，源码树 `c67d6d504fc639cef01a10739ee4b70a1a389627`。包含 `e014d298` 的模型启用复查结果和 `406af6e3` 的窄屏流式阅读位置修复。配套 Core 与独立维护沿用 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`。其已验 Core 包 SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。 [Core、维护和原回退交接](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

[本轮回执](receipt.json) 在仅回环网络用锁定 npm 缓存构建 Web 一次。45 个文件从归档解出与产物逐字一致。390px Chromium 从原 HTTPS 网关实际加载入口、主 JS 和 LiveSpace 模块，逐件匹配归档。模块含两项改动。原登录与 bootstrap 返回 200，发一条合成消息后用原编号核验，回执 200、VERIFIED，主体和会话一致。两项功能原来的浏览器对照、旧安装、故障演练和回退证据直接继承。Android 409 仍对应 `e47bab4b`，正式宿主、签发和真机未验。

## 从仓库复建 Web

在 `dev/b-pr42-space-handoff` 检出根目录运行。使用原 Node 24.22.1、npm 11.9.0、GNU tar 和 gzip。本轮有缓存时设置 `npm_config_offline=true`。缓存不足时可由锁文件从 npm 公共源取依赖。输出目录必须为新目录。

```bash
set -euo pipefail
revision=406af6e3e5e9c15a349a63ffe7f3192c87ba0fe1
checksums="$PWD/docs/nana_next_experience/evidence/space-web-406af6e3/SHA256SUMS"
output="$PWD/delivery-406af6e3"
umask 077
mkdir "$output"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$revision" apps/nana-space | tar -xf - -C "$stage"
(
    cd "$stage/apps/nana-space"
    env -u NODE_ENV npm ci --include=dev --no-audit --no-fund
    env -u NODE_ENV -u VITE_NANA_DELIVERY npm run build
)
mv "$stage/apps/nana-space/dist" "$stage/nana-space-web"
epoch=$(git show -s --format=%ct "$revision")
LC_ALL=C tar --sort=name --mtime="@$epoch" --format=ustar --owner=0 --group=0 \
    --numeric-owner --mode='u+rwX,go=' -C "$stage" -cf - nana-space-web \
    | gzip -n > "$output/web.tar.gz"
cp "$checksums" "$output/SHA256SUMS"
(cd "$output" && sha256sum -c SHA256SUMS)
```

## 在隔离环境接续

1. 校验 [Web 归档摘要](SHA256SUMS)，将 `web.tar.gz` 解到新目录。原网关的静态根指向解出的 `nana-space-web`。如缺 Core，用上方 `8d5bb9fb` 的固定源码、原打包入口和轮子锁复建，再核对原 Core 摘要。现有已验 Core 可直接复用。
2. 在获准的全新隔离目录，使用 `e47bab4b` 检出的 `tools/nana_first_life_android_v2/dev_serve.py --work <新目录> --port <空闲本地端口> --web-root <Web根绝对路径> --synthetic-sequence`。沿用原开发 Python 依赖，从该检出设置 `PYTHONPATH="$PWD/src:$PWD"`。浏览器打开夹具的 `/index.html?source=live#models`，使用本地 `target.json` 给出的 Subject ID 和原脚本中的开发测试口令。
3. 核对浏览器的入口、主入口 JS 与 LiveSpace 模块摘要和回执一致。转到聊天，关闭逐字回复，发送一条合成消息。用原编号核验 VERIFIED。实测采用同一包中解出的 Core、原 HTTPS Gateway 和受控环回回复。

整套新 Web 仅构建一次，尚未独立重复生成归档。会话目录保留归档副本，仓库留固定源码、摘要和复建入口。
