# 获取与核验 Nana 交付

## CURRENT 与候选

正式选择入口在 `delivery/nana-space-next-apk` 的
[CURRENT-DELIVERY.json](https://github.com/xuni7-ui/nana-core/blob/delivery/nana-space-next-apk/deliveries/nana-space-next/CURRENT-DELIVERY.json)。
下载前先固定交付分支提交，再取得 selector、两个 manifest 及其列出的文件，保留相对路径。

```sh
python3 tools/nana_next_experience/verify_delivery.py \
  --root /path/to/nana-space-next --current CURRENT-DELIVERY.json
```

2026-12-01 核对的交付提交为 `dc3806ecfe581695f3d855ecc33f8364bce08448`，
选择 Core `266272a`、Web `b873a4a` 与 Android 409。其他候选的源码、回执和资格见
[当前状态](../../PROJECT_BRAIN/09_STATE.md)和[客户端交接](https://github.com/xuni7-ui/nana-core/blob/748cd0bed6f8be1fb6286919d58f54829e04d7bb/docs/nana_next_experience/CODEX_B_QUEUE.md)。
版本码相同的候选也需要分别核对源码、签名证书和升级路径。

## 恢复历史交付

以下路径在固定 Git 提交 `5a790bf32fe1e00251c4d2bc6aefdc070073d9fb` 保存原文件、清单和工具。

| 版本 | 固定入口 |
|---|---|
| First-Life V3 云端交接 | [原 CLOUD_DEPLOY_HANDOFF](https://github.com/xuni7-ui/nana-core/tree/5a790bf32fe1e00251c4d2bc6aefdc070073d9fb/CLOUD_DEPLOY_HANDOFF) |
| Living V4 Core、Web、APK、镜像和部署工具 | [原 NANA_CORE_LIVING_V4_RELEASE](https://github.com/xuni7-ui/nana-core/tree/5a790bf32fe1e00251c4d2bc6aefdc070073d9fb/NANA_CORE_LIVING_V4_RELEASE) · [独立验证 ZIP 分支](https://github.com/xuni7-ui/nana-core/tree/b95001dc17664658b3d8b7cd75d7faeab01b8450) |
| 早期 Shadow、First-Life、Android 和镜像 | [原 artifacts](https://github.com/xuni7-ui/nana-core/tree/5a790bf32fe1e00251c4d2bc6aefdc070073d9fb/artifacts) |
| AstrBot 视频插件 | [v0.3.0](https://github.com/xuni7-ui/nana-core/tree/65a2583fd5e4fdfdb03ce82649f9395126d9c12a) · [v0.4.0](https://github.com/xuni7-ui/nana-core/tree/2ddeb0b50ff0bb688b1466f08cf4b2ffe7c29c9d) |

从源码克隆恢复所需目录。以 V4 为例，在仓库根执行：

```sh
revision=5a790bf32fe1e00251c4d2bc6aefdc070073d9fb
git fetch --filter=blob:none --no-tags origin "$revision"
mkdir -p work/history-v4
git archive -o work/history-v4.tar "$revision" NANA_CORE_LIVING_V4_RELEASE
tar -xf work/history-v4.tar -C work/history-v4
python3 tools/nana_first_life_unified_release/check_delivery.py \
  --handoff work/history-v4/NANA_CORE_LIVING_V4_RELEASE \
  --manifest-sha256 911ef8f7b94ae6d5c12348b39657dada3cad92378617ac5b4b4307c332ef30a2
```

V3 使用目录 `CLOUD_DEPLOY_HANDOFF` 和封签摘要
`46d009c14f82f23b9448c9d26bc48f71dfd90363007e8c9a469f1c38e6b6b41b`。
早期 `artifacts/` 可按具体子目录从同一提交导出，再按包内说明检查原摘要及分片顺序。
Living V4 的构建器从固定 Git 提交读取三个旧 Core 兼容输入，并核对原 SHA-256。
原封签和运行工具应同包保存。恢复前参考对应版本的宿主要求、签名和回退说明。

## 新交付

源码分支提交构建输入、契约、版本与验证记录。大体积交付包沿用独立交付分支，或按维护者安排使用 GitHub Releases。
随包保存源码 SHA、组件清单、摘要、签名或兼容信息及安装回执。更新 CURRENT 走原选择和验证流程。

## 正式源码分支审查

候选为 `review/nana-core-product`。先固定其远端提交，核对原创代码许可、Nana Space 素材的分发范围、源码树差异及组合验收。核对时可以用 `git diff --stat origin/main origin/review/nana-core-product`，用 `git merge-base --is-ancestor` 确认候选包含已审查的主分支。维护者批准后，按仓库分支保护规则推进已经核对的提交。若主分支产生新提交，重新核对差异及受影响路径。CURRENT 交付选择继续由独立制品流程处理。
