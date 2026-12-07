# Space 7a6ad541 · 模型配置恢复 Web 候选

Web 固定为 `7a6ad5415e53ee170db26ec48659fef75483064f`，Space 子树为 `0efbdb61e5dff2ab88cab560f63a8423e043e4d4`。配套 Core 与独立维护沿用 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`，Core 归档 SHA-256 为 `89e86a56be30adfc51c513ec2a611f947c3c3a56ad314b251e95e1accce89c67`。本次只构建 Web。 [原 Core 制品复建、校验与回退](https://github.com/xuni7-ui/nana-core/blob/8d5bb9fb0ff87325f9d244b8d342cf0c2ee08e32/docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/README.md)

新目录解包后核验 Core 包 319 项摘要。原隔离 HTTPS BFF 从新 Web 目录提供资源，390px Chromium 实际收到的 HTML 和 LiveSpace 模块与归档字节一致。测试仅丢弃第二步模型保存的回包。离开向导再返回，页面明确分开供应商已保存和模型结果待确认。手动查询一次同一回执，结果为 VERIFIED。供应商和模型各写入一次，核验无额外写入，原默认路由保持。回环和外部模型调用均为零。共同生活卡片和保存前到期的草稿恢复分别继承 `9e87ec50`、`aa055557` 的定向证据。 [本轮脱敏回执](receipt.json) · [共同生活](../space-share-reception/verification.json) · [草稿恢复](https://github.com/xuni7-ui/nana-core/commit/aa05555706c27adf1ccaebf884adcb0dd5b92251)

## 固定复建

从 `dev/b-pr42-space-handoff` 检出目录运行[已有锁定构建与归档命令](../space-web-d8b75e63/README.md#固定-web-复建)。使用 Node 24.22.1、npm 11.9.0 和缓存完整的同一 `package-lock.json`，替换命令中的三项。

```sh
revision=7a6ad5415e53ee170db26ec48659fef75483064f
checksums="$PWD/docs/nana_next_experience/evidence/space-web-7a6ad541/SHA256SUMS"
output="$PWD/delivery-7a6ad541"
```

本次使用 `npm_config_offline=true`，归档保留在隔离工作区。仓库提供固定源码、锁和[归档摘要](SHA256SUMS)。已有归档的长期获取方式为从仓库复建。

## 单链路复验

用原 Core 解包器验证 Core 归档及包内 `SHA256SUMS`。在新的目录解开经 SHA-256 校验的 Web，用相同固定 Core 源码检出提供开发夹具和测试依赖。变量使用绝对路径。 `core_package` 指 Core 解包根，`web_root` 指新解包的 `nana-space-web`，`web_project` 指按锁安装 Playwright 的 Space 目录，`evidence` 指本目录。

在仅有回环网络的隔离环境执行以下命令。使用 `unshare --user --map-current-user --net --keep-caps` 建立网络隔离并启用 `lo`，或沿用等效的隔离环境。

```sh
set -euo pipefail
cd "$core_checkout"
export NANA_PAIR_SOURCE_COMMIT=e47bab4b5c2fb0850e450ca6bfed37ce12b12f24
test "$(git rev-parse HEAD)" = "$NANA_PAIR_SOURCE_COMMIT"
export NANA_PAIR_PACKAGE_SRC="$core_package/src"
export PYTHONPATH="$NANA_PAIR_PACKAGE_SRC:$PWD" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d /tmp/nmr.XXXXXX)
"$py" -B "$evidence/serve.py" --work "$work/local" --web-root "$web_root" --port 14377 > "$work/gateway.log" 2>&1 &
gateway=$!
trap 'kill -TERM "$gateway" 2>/dev/null || true; wait "$gateway" || true' EXIT
for _ in $(seq 1 150); do
    test -s "$work/local/target.json" && break
    kill -0 "$gateway" 2>/dev/null || exit 1
    sleep .1
done
test -s "$work/local/target.json"
node "$evidence/browser.mjs" "$work/local/target.json" "$web_root" "$web_project"
kill -TERM "$gateway"
wait "$gateway"
trap - EXIT
tail -1 "$work/gateway.log" | jq -e '.model_calls == 0'
```

正式宿主、Android 签发与真机仍待原资格。本次未生成 APK。Core 安装、维护及回退继续沿用既有证据。
