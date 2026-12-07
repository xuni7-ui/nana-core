# Space d8b75e63 · 记忆与成长 Web 配套候选

固定 Web 源码 `d8b75e635347f9493140139dcf6864d555898919`，Space 源码树 `ec9f8ad640fc81867cca764c4171cf6f6ddbc63f`。新增 `a307c958` 的 S8 近期学习方法和 `d8b75e63` 的 S2 更正后回到当前备注。两项使用原 BFF 只读投影。用户发起的更正继续走原保存和原回执。配套 Core 和独立维护沿用 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`。Core 归档 SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。 [原 Core、维护及回退](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

[定向回执](receipt.json) 使用新解包的 Web、原 Core 程序和原 HTTPS Gateway，主体数据为本地合成，网络命名空间只有回环。390px Chromium 实际加载的 HTML 和 LiveSpace 模块与归档一致。S8 经原 Inspector 读回带来源的 `CANDIDATE`，页顶显示待验证。S2 从超过最近 32 条窗口的原搜索结果进入，更正只提交一次，原回执为 `VERIFIED`。页面只显示当前备注和新来源，主体标识保持一致。没有执行模型推理。无数据与隐私范围边界沿用两项源码的定向检查。Android 409 仍对应 `e47bab4b`，正式宿主、签发及真机待验。

## 固定 Web 复建

在 `dev/b-pr42-space-handoff` 检出根目录使用 Node 24.22.1、npm 11.9.0、GNU tar 和 gzip。依赖齐全时可设置 `npm_config_offline=true`。输出路径必须尚未存在。会话归档在原隔离环境留存，仓库提供源码和摘要。

```bash
set -euo pipefail
revision=d8b75e635347f9493140139dcf6864d555898919
checksums="$PWD/docs/nana_next_experience/evidence/space-web-d8b75e63/SHA256SUMS"
output="$PWD/delivery-d8b75e63"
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

## 定向复验

1. 准备短路径的私有隔离工作目录、上述 Web 解包目录、原 Core 包解包目录和单独检出的 `e47bab4b` 源码。运行前比对 Core 归档及包内 `SHA256SUMS`。Python 环境用该固定版本的开发依赖，Space 项目目录按锁文件安装 Playwright，浏览器使用 `/usr/bin/chromium`。
2. 在只有回环网络的隔离环境，从 Core 源码根目录运行以下命令。四个路径变量用各自的绝对路径，`work` 指向尚不存在的短路径。首条命令可在独立终端运行。使用本地生成的短期测试证书。

   ```sh
   PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONPATH="$core_package/src:$PWD" \
     python "$evidence/serve.py" --work "$work" --web-root "$web_root" \
     --package-src "$core_package/src" --port 14367

   node "$evidence/browser.mjs" "$work/target.json" "$web_root" "$web_project"
   ```
3. 核对两项投影、原更正回执及静态摘要，再停止隔离夹具。仅保留脱敏标准输出。
