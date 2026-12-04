# 固定 9f90c23b 便携候选与全量续验

[实测] 以 `9f90c23bd19d7a4ddd55ae9d25f5fab54300e0e4` 构建 313 文件便携包，包含 `HOST_VAULT`、`NANALINK`、`PUBLIC_VIDEO_FRAMES`。SHA-256 `4f60eb9f768b8fdd09104e4ab7468d42a8378fb759b8176fb7ad527ad708ff42`。使用原解包器独立解包，312 项内部清单与同锁文件比较通过。归档在 `/tmp/nana-full-473102.5viTj7/portable-9f90c23bd19d7a4ddd55ae9d25f5fab54300e0e4/`。

原持久化修订的源码检查三项已通过。额外回执检查重试和包内持久化检查都触及本地 cgroup 内存上限，进程退出 137。包内持久化、本包全新依赖安装及实际可用性继续待验证。没有真实 Provider 请求、设备、平台账号和生产变动。

固定同一 SHA 的全量 CI 47363841569 已接续上次两项持久化夹具的失败，目标包括原全量回归、双构建与独立离线安装。定向 CI 47363756126 同一 SHA。需读取各自实际回执，辨明远端默认候选功能和本地全选项候选。 [全量 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47363841569) · [定向 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47363756126)
