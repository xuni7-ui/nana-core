# NanaLink

NanaLink 连接已有 Nana Core 主体。平台输入经过账号、会话、来源和权限检查，再交给原运行时。行动仍使用 Core 的判断、授权和回执。[平台契约](../../src/nana_core/nanalink/contracts.py) · [插件 SDK](adapter-development.md)

| 接口 | 当前支持 |
|---|---|
| QQ OneBot | HTTP、正反向 WebSocket、按账号与会话绑定的文字。已有受控 PUBLIC 图片路径，启用所需的来源和授权由宿主配置。 |
| QQ 官方 Bot | 使用官方渠道和显式账号授权。可选 AstrBot 适配器转发已有会话。缺少独立送达证据时保留 UNKNOWN。 |
| B站 | 通过原服务读取获授权的动态、通知、私信、评论与视频材料。故事板和字幕覆盖各自范围，真实账号及完整视频感知按发布回执验收。 |
| RSS / Atom | 订阅内容作为有来源的观察进入 Core。可通过现有 SDK 安装其他适配器。 |

## 验证配置与运行

在 Core 虚拟环境安装 [平台锁定依赖](../../requirements-nanalink.lock)。配置检查可使用自带的本地占位样例，期间不读取凭据或访问网络。

```sh
uv pip install --python .venv/bin/python -r requirements-nanalink.lock
.venv/bin/nanalink --config deployment/nanalink/config.example.json --check
```

确认账号、精确路由及宿主授权后，使用实际配置和隔离的 adapter-only vault 启动。侧车与 Core 使用独立账号凭据，默认 `allow_send=false`。用回执检查已提交的操作，未知结果保留原请求。连接状态、收件状态与发送权限在 Nana Space 的设备与连接页面分别显示。[侧车模板](../../deployment/nanalink/) · [Nana Space](../../apps/nana-space/README.md)

```sh
.venv/bin/nanalink --config /path/to/adapter.json --adapter-vault /path/to/adapter-vault
```

原插件接入、已发版本与历史兼容证据可按固定树追溯。[可选宿主插件](../../plugins/README.md) · [历史恢复](../reference/history.md)
