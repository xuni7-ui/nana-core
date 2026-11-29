# Nana Core f6496ac8 受控联合候选

Core 和 NanaLink wheel 来自 f6496ac8。Web 与 Android .dev 沿用 3255024 的固定字节和签名。通过开发环境离线安装、HTTP、编译制品校验及同一主体停机回退。生产使用需沿既有授权路径。

## 离线安装

准备支持 FTS5、JSON 和 SQLite 3.51.3 或更高版本的 CPython 3.12。在当前目录验证清单后将各组件安装至干净的 DEV 目录。原网关配置的 Web 路径指向解压出的 `web/dist`。

```sh
set -eu
sha256sum --check SHA256SUMS
PYTHON312=/absolute/path/to/qualified-python3.12
NANA_SLOTS=$(mktemp -d "${TMPDIR:-/tmp}/nana-check.XXXXXX")
core=nana-core-f6496ac8-portable.tar.gz
fallback=nana-core-453e0cc4-fallback.tar.gz
for slot in core fallback
do
    if [ "$slot" = core ]; then
        archive=$core
    else
        archive=$fallback
    fi
    "$PYTHON312" nana-unpack.py "$archive" --destination "$NANA_SLOTS/$slot" --sha256 "$(sha256sum "$archive" | cut -d' ' -f1)"
    "$NANA_SLOTS/$slot/install.sh" "$PYTHON312"
    "$NANA_SLOTS/$slot/nana" preflight
done
mkdir "$NANA_SLOTS/web"
tar -xzf nana-web-3255024.tar.gz -C "$NANA_SLOTS/web"
"$PYTHON312" -m venv "$NANA_SLOTS/sidecar"
"$NANA_SLOTS/sidecar/bin/python" -m pip install --no-index --find-links="$NANA_SLOTS/core/wheelhouse" -r nanalink/requirements-nanalink.lock nanalink/nana_core_offline-0.1.0-py3-none-any.whl
"$NANA_SLOTS/sidecar/bin/python" -m nana_core.nanalink --config nanalink/config.example.json --adapter-vault "$NANA_SLOTS/unused-vault" --check
```

若此隔离侧车需要启用视频画面能力，另从同一个已校验 wheelhouse 安装 `pillow==12.3.0`。真实视频访问仍由原 Core 配置和有效授权决定。

## 停机回退

通过既有网关先停止同一 DEV 主体，再切换至 453e0cc4 槽。保持原 Home 及身份绑定。实际核对切换前后主体 ID、谱系、owner epoch 与待处理调度，回到 f6496ac8 后再次核对。受控回退操作见 `evidence/lifecycle.txt`。Android 应用 ID 为 `life.nana.space.dev`，安装覆盖需设备上证书吻合。

真实模型、真实账号、手机和实际跨日运行资格仍开放。正式选择保持 Core 266272a 和 Android 409。
