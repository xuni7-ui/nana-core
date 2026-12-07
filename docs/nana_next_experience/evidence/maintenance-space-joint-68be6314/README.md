# Nana 独立维护与 Space 联合运行

固定 A `68be6314`、独立维护集成 `bd96c1cf`、Space 交接 `b573b262`。联合运行提交 `6694b50314db7dd1332a4666074a3b9c22a4671c`，Git 树 `86ddd9abcce580e8dfdec83ce68338753bb65ee8`。核心运行源码与固定 A 相同。原 A 源码 CI 成功，近期可确认的原实装证据早于本组合；本次做源码联跑和同源 Web 构建。 [A 源码 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47753070968)

在仅回环的隔离网络使用新 DEV 主体、原 Supervisor、原 HTTPS 网关、原传输转发器与同一份 Web 构建。独立维护以自身 mTLS 登录。原网关不可达时实读状态；监听恢复后通过原按钮核验同一笔待核验回执。夹具只提供原格式的待核验记录与只读用户单元状态。实际 HTTPS 监听的核验由原路径完成，没有提交网关启动。此时 Core 仍明确停机，390px Chromium 的 Space 真实登录后保留草稿，消息 POST 为零。原 Supervisor 启动同一主体与谱系后，草稿留在输入框，用户触点发出恰好一条原消息，页面取得零模型的确定性回复并读回原编号 VERIFIED。无外部投递和推理。

本文件夹包含脱敏 [结果](verification.json) 和复现脚本。首次试跑的夹具误用必需类型属性等待发送按钮，未计入产品失败。最后一次只运行此联合链路。正式宿主开机与单元恢复、真机、签发、生产及同一提交的完整离线安装仍沿各自资格。

## 本机隔离复现

在 B 独立检出的证据提交执行，使用已准备的 Node 依赖、原项目 DEV Python 依赖和系统 Chromium。临时身份及 TLS 材料由夹具创建并删除。

```sh
repo="$(pwd)"
evidence="$repo/docs/nana_next_experience/evidence/maintenance-space-joint-68be6314"
(cd apps/nana-space && npm run build)
unshare --user --map-current-user --net --keep-caps /bin/sh -c '
  ip link set lo up &&
  exec "$1/.venv/bin/python" -B -I "$2/joint_probe.py" "$1" "$2/joint_browser.mjs"
' sh "$repo" "$evidence"
```

## 苹果主屏幕入口对应的 HTTPS 静态资源

同一 Web 构建不重建，使用原 HTTPS 网关实际取回入口、清单与 PNG 图标。启动路由保持 `/index.html?source=live#home`，清单 MIME 为 `application/manifest+json`，模式为 standalone，180/192/512 三个图标的真实尺寸通过。历史 Demo 入口仍返回 403，验证期间 Core 保持停机。此证据覆盖交付给 Safari 的服务端静态入口，系统安装、主屏幕会话和原生签发需 iPhone/iPad 真机确认。 [结果](home-screen.json)

```sh
unshare --user --map-current-user --net --keep-caps /bin/sh -c '
  ip link set lo up &&
  exec "$1/.venv/bin/python" -B -I "$2/home_screen_probe.py" "$1"
' sh "$repo" "$evidence"
```

## 同源离线安装

固定联合源码的 Core 离线包与配套 Web 已通过安装及一致性核对。 [摘要、步骤和回执](OFFLINE_INSTALL.md)
