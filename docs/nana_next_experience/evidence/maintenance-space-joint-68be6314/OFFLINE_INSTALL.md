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

## 接手人取得制品

[实测] 原四件套在会话交付目录通过完整 SHA-256 核对。GitHub 公开发行列表为空，固定提交 `6694b503` 的 Actions 运行数为 0，原 B 集成分支也无对应制品。既有 B Apple 和 A 便携候选流水线生成各自版本的制品，未发现接收已验证本地四件套的既有入口。**原四件套未长期托管**。[Actions 候选记录](https://github.com/xuni7-ui/nana-core/actions) · [固定 SHA 清单](SHA256SUMS)

检出 B 集成分支 `dev/b-pr45-pr42-joint-validation` 后，在仓库根目录运行这一条命令。输出路径的父目录需存在。

```sh
bash docs/nana_next_experience/evidence/maintenance-space-joint-68be6314/reproduce-offline.sh ./delivery-6694b503
```

准备 Linux x86_64、CPython 3.12（原 3.12.14，zlib 1.3.2）、Node 24（原 24.22.1 / npm 11.9.0）、GNU tar（原 1.35）和 gzip（原 1.13）。生成时需要访问固定 PyPI 轮子及 npm 锁文件的公共下载源。安装仍可离线。入口用原 Core 打包器、[原包 19 个轮子的精确 URL 和哈希](wheels-6694b503.lock)、固定 Git 快照和原 Web 构建命令。全部摘要匹配后才交出四件套。已有副本时，同一入口加 `--verify 目录` 即可校验，无需构建或联网。

[实测] 19 个轮子项逐一吻合 PyPI 公开元数据，按锁文件下载的轮子与原安装包逐字节相同。`--verify` 对现有四件套通过，改动 SHA 清单或替换归档时均拒绝。原离线实装和联合运行证据直接沿用。复测脚本 `installed_pair.py` 由安装后的 `.venv/bin/python -I -B` 运行，参数为安装目录、Web 根和源码检出。

## 一次完整复建回执

[实测] 在 B 隔离检出固定 `9f16078fdef71cf15b0c90c8992a43e080baad2f`，使用新输出目录执行原脚本：

```sh
npm_config_offline=true bash docs/nana_next_experience/evidence/maintenance-space-joint-68be6314/reproduce-offline.sh ./delivery-6694b503
```

CPython 3.12.14，Node 24.22.1，npm 11.9.0。pip 的 19 个锁定轮子全部命中缓存，npm 使用离线缓存，未隔离整个进程的网络。脚本退出码 0，用时 23 秒，随后用 `cmp` 将四个输出逐字节与原批次核对，全部相同。

```text
d43f3b85351dd4d24bef5841004ab7c5d15b76d3f30714d797880d18943258bd  core.tar.gz
d7f9f4cfa1d08b2a8f3f2e704a0cd229af65e9cf4e3e843d383f4b5fafb45e63  web.tar.gz
43cae88c58ea6db1e5e5226807ae00f6ab06281f0a801ef4a0832e1b2428cdf7  nana-unpack.py
ffebb026db450f83a9cec26a4398f23df1bf73356b172809d32a13ee930c15fb  SHA256SUMS
```

本次只验证复建与摘要。原包仍无独立托管。安装、故障演练及 Android 包沿用原证据，正式宿主与真机资格保留。

下一步在获准宿主按原只读清单核对摘要和入口，再进入设备与原签名资格。 [独立维护指引](../../../../packaging/portable/maintenance/HOST_REHEARSAL.md#获准宿主只读核对)
