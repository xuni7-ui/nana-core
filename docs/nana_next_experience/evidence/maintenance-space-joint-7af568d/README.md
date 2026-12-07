# A 7af568d 与 B Space、独立维护配套候选

联合源码固定 `e47bab4b5c2fb0850e450ca6bfed37ce12b12f24`，Git 树 `65e7f35e763592408c18be3f532b23924a1c1124`。A 来源为 `7af568d`，[bcffd9c 的原安装回执](https://github.com/xuni7-ui/nana-core/blob/bcffd9cff40a86334119bdcb8c270b531f741c63/docs/nana_next_experience/ACTIVE_CHECKPOINT.md)记录了空槽离线安装与包内定向结果。B 维护取 `5764e168`，继承原集成 `bd96c1cf`，七个维护文件逐字一致。Space 子树与 `d297b9ca` 一致，包含 `41ea561d`、`0ef19ca1` 和 `d297b9ca`。两次合并的唯一冲突均为变更账本追加，保留双方内容。联合 Core 源码逐字采用 A 固定提交。

## 配套与复建

按原便携打包工具、原锁定轮子及 Space 的 `npm run build`，在仅回环网络一次生成新配套。旧 `6694b503` 制品和回执仍可作为原候选使用。配套归档通过 [完整 SHA-256](SHA256SUMS)，Core 安装依赖锁与 A 的回执一致。会话交付目录保留文件，原包无已确认的独立长期托管。接手人可以在此 B 集成分支从固定树复建。

```sh
bash docs/nana_next_experience/evidence/maintenance-space-joint-68be6314/reproduce-offline.sh \
  --pair e47bab4b5c2fb0850e450ca6bfed37ce12b12f24 \
  docs/nana_next_experience/evidence/maintenance-space-joint-7af568d/SHA256SUMS \
  ./delivery-e47bab4b
```

工具链沿用 [原交付说明](../maintenance-space-joint-68be6314/OFFLINE_INSTALL.md)，原精确轮子锁和固定的 npm 锁用于复建。新入口的 `--verify 目录` 已核对这次归档。整套新候选仅构建一次，跨新环境重新下载依赖后的逐字复建尚未单独验证。

## 联合验收回执

[实测](receipt.json) 原解包器核对 Core 包。319 项内包摘要通过，264 个运行源码、33 个便携文件及配套 Web 与构建对应。原 Core 和网关从解包目录加载，原 HTTPS 网关直接提供归档中的 Web，浏览器入口及 JS 摘要一致。

- `41ea561d` 验证填入完整 completion 请求地址会收到明确提示，字段可原地纠正，宿主写入为零。
- `0ef19ca1` 使用原网关实际 401 模拟时间到期。同标签页重登恢复未提交模型名和地址。用户确认前零写入，确认后供应商和模型各保存一次，原默认模型保持。
- `d297b9ca` 验证聊天草稿往返模型页后仍在，390×480 能续写，原消息 POST 一次并返回 VERIFIED。收起短视口后，回复用模显示与环回实参一致。同浏览器另一标签页替换登录后，原页重登不带旧草稿，无额外发送。

沿用原维护安装和回退证据以及 A 的固定安装回执，本轮未重新安装新组合或执行故障与回退演练。Android 未签名 409 仍对应原源码 `aa79e29`。正式宿主、真机、生产和正式签发保持待验。现场接续沿 [原维护宿主核对入口](../../../../packaging/portable/maintenance/HOST_REHEARSAL.md)。
