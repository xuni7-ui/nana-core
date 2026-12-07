# 6694b503 · Core 与 Web 离线交付

固定源码 `6694b50314db7dd1332a4666074a3b9c22a4671c`，源码树 `86ddd9abcce580e8dfdec83ce68338753bb65ee8`。Core 与 Web 分别归档。沿用 [联合验收](README.md) 的 Web 构建，入口摘要与源码联跑一致。Android 409 沿用 `aa79e29` 未签名候选。

| 文件 | SHA-256 |
| --- | --- |
| `core.tar.gz` | `d43f3b85351dd4d24bef5841004ab7c5d15b76d3f30714d797880d18943258bd` |
| `web.tar.gz` | `d7f9f4cfa1d08b2a8f3f2e704a0cd229af65e9cf4e3e843d383f4b5fafb45e63` |
| `nana-unpack.py` | `43cae88c58ea6db1e5e5226807ae00f6ab06281f0a801ef4a0832e1b2428cdf7` |

在获准的隔离 Linux x86_64 宿主用满足原包要求的 CPython 3.12。先核对上表摘要，再从交付目录运行：

```sh
sha256sum -c SHA256SUMS
python3 -I -B nana-unpack.py core.tar.gz \
  --sha256 d43f3b85351dd4d24bef5841004ab7c5d15b76d3f30714d797880d18943258bd \
  --destination ./nana
(cd nana && sha256sum -c SHA256SUMS && ./install.sh "$(command -v python3.12)" && ./nana preflight)
tar -xzf web.tar.gz
```

按包内 `docs/QUICKSTART.md` 继续，配套 Web 根是解包后的 `nana-space-web`。 [安装回执](offline-install.json) 使用原解包器、原安装脚本和哈希锁轮子，在只有回环网络的新目录完成。319 个包内摘要通过，264 个 Core 源文件和维护、网关入口逐项与 Git blob 一致。原只读预检核对主体绑定。原 HTTPS 网关提供配套 Web 入口和主 JS，隔离登录和认证 bootstrap 返回 200，独立维护读到网关可达、Core 已就绪。原 Supervisor 正常停机。消息 POST、恢复 POST 和模型推理为零。既有故障演练与苹果资源证据直接继承。

复建 Core 使用固定源码及原已校验 wheelhouse。入口为 `python3 -m tools.nana_portable_cloud.build --revision 6694b50314db7dd1332a4666074a3b9c22a4671c --output <新目录> --wheels <原wheelhouse> --feature HOST_VAULT --feature NANALINK --feature PUBLIC_VIDEO_FRAMES`。Web 使用锁定依赖 `npm run build` 的输出，归档根名为 `nana-space-web`。复测用本目录 `installed_pair.py`，在只有回环的命名空间以安装后的 `.venv/bin/python -I -B` 运行，依次传入安装目录、Web 根和源码检出。

下一步在获准宿主按原只读清单核对摘要和入口，再进入设备与原签名资格。 [独立维护指引](../../../../packaging/portable/maintenance/HOST_REHEARSAL.md#获准宿主只读核对)
