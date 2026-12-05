# 固定 B Web 与两份已发布 Core 候选配对

S1-C02/C03、S4 与 S7-C04 Advanced，沿原 Nana Space、TLS 网关、Supervisor 和主体控制入口。B 的固定源码是 `474990d2e2da4052a7276da10625b5380447f493`，本次从原锁文件构建 Web 并保存各文件摘要。实际使用的是该源码的独立 Web 构建；未取得 B 原压缩包字节作比较。 [B 交接](https://github.com/xuni7-ui/nana-core/pull/42)

| Core 源 | 原发布 ZIP | 独立下载复算 ZIP SHA-256 |
| --- | --- | --- |
| `1d93b1de` | [当前候选](https://github.com/xuni7-ui/nana-core/actions/runs/47526219304/artifacts/15935038287) | `89cb280b0df2f086f051ab9a4e4c483432ba8ed58e8c19ca6cf16de48d8709ff` |
| `6221452c` | [前一候选](https://github.com/xuni7-ui/nana-core/actions/runs/47525653963/artifacts/15935127098) | `a8312f44b1f7b1258a585472ee05df954fe7f731c62a9b2d8a064779febf770c` |

独立 GitHub 执行器从两个历史运行取回原产物。下载分别复算外层 SHA-256，原解包器在新目录根据固定内层摘要验包，全新安装使用包内 wheel。两份运行元数据的源提交均和指定槽一致。Cloud 本地网络差额保留在原记录。

原包的内层 SHA-256 分别为 `3607ce5a76c0462ae8f69d9fa70131619475866a83b7500b1cb8e81b30c1cf84` 和 `350dd3cbe3634271c1173ec9972ff87f8eca82a4550a8fe8096b204f6b39e20b`，每包 313 个文件。

首轮桌面升级和回退用例通过；第二个网关日志确认复用端口触发 `EADDRINUSE`，其余场景未执行。后续为每个独立用例分配不同回环 TLS 端口，并在启动失败时打印网关日志。 [首次作业](https://github.com/xuni7-ui/nana-core/actions/runs/47539713054/job/145734995026) · [首轮原产物](https://github.com/xuni7-ui/nana-core/actions/runs/47539713054/artifacts/15941296583)

第二轮第一个网关已就绪，桌面 Web 偶发进入错误边界，未出现登录字段。两次新构建所含 46 个 Web 文件的摘要清单逐字节相同，清单 SHA-256 `981aa2f7e2d3590d37dc57a180d3b7f5e62146fe3e738a25109f7004137dc1b9`。第一和第二份小型诊断包均通过 GitHub 连接器交给工作区，独立读出网关日志和失败页面。后续各场景均独立执行，失败才保留浏览器追踪。 [第二次作业](https://github.com/xuni7-ui/nana-core/actions/runs/47540099163/job/145736209850) · [第二轮诊断](https://github.com/xuni7-ui/nana-core/actions/runs/47540099163/artifacts/15940874020)

最终两视口共四项通过，跳过、重试及失败均为 0。升级从前一槽进入本版，首次回包被受控丢弃，浏览器按原编号找回已经验证的回执。停机回退仍为同一主体和谱系，原笔记持续可读，所有者 epoch 前进。聊天直连本版，模拟回执查询断线后保留旧对话和新草稿，恢复仅核验原编号，客户端只提交一次。每个场景使用全新隔离库，没有真实 Provider 调用、平台账号或生产激活。早先的偶发首屏错误仍未定位，本轮成功不关闭该缺口。

四份浏览器 JSON、网关启动来源及 46 文件摘要均已本地从原证据归档独立读取。最终证据 ZIP 实际复算 SHA-256 `d23a80889257298af56471f3242185aabd13ff1c8c381793429cc75fe9454530`，证据直指 Core 固定制品和由 B 固定源码构建的 Web。Native 签名、真机、实际账号、商业模型及长期运行独立验收。 [最终作业](https://github.com/xuni7-ui/nana-core/actions/runs/47540626051/job/145737857445) · [可复核原证据](https://github.com/xuni7-ui/nana-core/actions/runs/47540626051/artifacts/15941426496)

## 首屏资源连接复现

沿固定安装 `1d93b1de` 和相同 Web，4 个独立串行桌面样本均进入错误边界；4 组桌面/390px 并发共 8 个样本，4 个登录页就绪、4 个进入错误边界。失败指向 CSS/JS 资源，浏览器记录 `ERR_TOO_MANY_RETRIES`、`ERR_EMPTY_RESPONSE` 和 `ERR_CONNECTION_RESET`。基线报告 ZIP 独立复算 `b859c97fe18379d42db1ac0c5d1627fb1218d3506b1b51b3fa678dad44442f5b`。 [首屏基线](https://github.com/xuni7-ui/nana-core/actions/runs/47541136264/job/145739437841) · [可复核基线](https://github.com/xuni7-ui/nana-core/actions/runs/47541136264/artifacts/15940689950)

原 BFF 上的真实 HTTP 回归保留八个已经读取完资源的连接，旧版第九个资源请求被重置。改为在静态文件和首页跳转响应完成时释放连接，九项均返回。连接槽仍为 8，JSON API 与流式行为继承原策略。修订后的匹配 Web/TLS 实测待做，因此独立 HTTP 回归暂不升级为首屏闭合。

| 本地回归原始日志 | SHA-256 |
| --- | --- |
| 旧版真实连接重置 | `eb2f6c56853efeea5697fa59a3bc658746fda722d9683b6f714cc044808241e8` |
| 修订版定向通过 | `320418a142dbb681dcc95cf0e2eab02616c1e2706712b2586cfb6de4b81dfb5b` |

固定修订 `6115dd20` 通过 265 项源码回归及 11 项包内实装测试。候选 ZIP SHA-256 `02284d09e80446f7137fbfb2c3431996099b801e7da13ecfc08ef61a6aed3bbb`，内层 `ea735250e9f810ce030e0ad474af4f583708c03d89f7080cad1b6ab4ab47a282`。以同源实际安装和相同 B Web 重测 12 次首屏，12 次均失败，均是 `LiveSpace-BDROH-ax.css` 产生 `ERR_TOO_MANY_RETRIES`，没有观察到原第二种资源 reset/empty-response。该受控报告 ZIP 独立复算 `6769c951f5e45d1d9791a336b71268d4c4137f6dab0df9cdb762dfc6f89dffff`。下一记录原网关连接拒绝、TLS 失败、实际请求及浏览器控制台。 [源码](https://github.com/xuni7-ui/nana-core/actions/runs/47556050220/job/145786595620) · [实装候选](https://github.com/xuni7-ui/nana-core/actions/runs/47556050303/artifacts/15947683690) · [流量失败报告](https://github.com/xuni7-ui/nana-core/actions/runs/47556238840/artifacts/15948066513)

带网络诊断的同源复验有 5 次登录就绪、7 次首屏失败。网关记录 528 次 `SSLV3_ALERT_CERTIFICATE_UNKNOWN`、227 个取得 HTTP 状态的请求、0 次连接槽拒绝。取得 200 的同名 CSS 共 5 次；浏览器对其余 7 次报告预加载失败。诊断 ZIP 独立复算 `d2199cfaaa5d124e7327cc470aaa34152a2203632dbc193f335fb798bdc15c8e`。隔离夹具调整为用新证书的 SPKI 限定浏览器信任，保留旧结果并复验原浏览器场景。 [诊断原产物](https://github.com/xuni7-ui/nana-core/actions/runs/47556638560/artifacts/15948421372)

## 固定修订版联合复验

验证脚本固定在 `a69e46de`。同一独立执行器取回 `6115dd20` 和 `6221452c` 的原归档，依固定摘要全新离线安装。B `474990d2` Web 从原锁文件构建：46 个文件清单的 SHA-256 仍为 `981aa2f7e2d3590d37dc57a180d3b7f5e62146fe3e738a25109f7004137dc1b9`。在桌面和 390px 触屏视口，每个视口的发布场景实走 `6221452c → 6115dd20 → 6221452c`；每个聊天场景实连 `6115dd20`。四项通过，失败、跳过和重试各为 0。测试记录中的四项耗时为 6.72、2.22、7.08 和 2.15 秒，包含各自交互步骤。 [作业](https://github.com/xuni7-ui/nana-core/actions/runs/47557093378/job/145789720053)

随后对同一已安装 `6115dd20` 重复先前的 4 次桌面串行和 4 组桌面/390px 并发首屏试验，12 次均出现登录页。请求日志有 252 个 HTTP 响应，包括 12 次同一个 CSS 的 HTTP 200，TLS 证书拒绝和连接槽拒绝均为 0。使用的信任例外限于当次隔离网关生成的证书公钥。源包、B 界面和生产证书继承原内容。证据 ZIP 已独立取回，CRC 校验通过，复算 SHA-256 `fc8e00dc82e29fa72d62ce97d6eb3720061152e035cac8b7513904364d5e7511`。实装范围为隔离 Linux、Chromium 和固定 Web，真机、Native 签名、真实账号、真实模型、跨日生活及生产仍单独验收。 [可复核联合证据](https://github.com/xuni7-ui/nana-core/actions/runs/47557093378/artifacts/15947998743)

随后核对 B 的 `951722ca` 及其联合候选 `2c041150`。B 回执记录复用 `474990d2` 的 Web、待签名 APK 和 Apple 源工程。两个工作线都已释放完成的静态连接；B 同时给八槽加入 100ms 等待。A 的精确回环 TLS 实装没有槽拒绝，保留 A `6115dd20` 的准入行为。若后续实际部署出现槽拒绝，再对照等待对聊天、管理操作和首屏的影响。 [原 B 改动](https://github.com/xuni7-ui/nana-core/commit/951722caddb6bbfbf79641099722c12aed157236) · [B 回执](https://github.com/xuni7-ui/nana-core/pull/42)

## 最新运行源码 32b7cc53 匹配配对

独立验证从既有 Actions 制品取回 `32b7cc53` 与 `6221452c`，沿原解包器按摘要核验并实际离线安装。两包各 313 文件。当前候选 `32b7cc53` 内层 SHA-256 为 `1eb5eb621eaecc4acbbee9df709b95efd14b305914d558d889a632df52d93b33`，外层发布摘要为 `c9794240c7408f3e67648ef1d91884fa9773c3889d5a84e7e98618df4e149dc9`。B `474990d2` 的 46 文件清单仍为 `981aa2f7e2d3590d37dc57a180d3b7f5e62146fe3e738a25109f7004137dc1b9`。桌面与390px两个浏览器的升级回退和原聊天回执各通过，四项无跳过、重试和失败；12个首屏全就绪，252个实际HTTP响应、12次指定CSS HTTP 200，证书及槽拒绝均为0。报告ZIP已独立取回、CRC校验并复算 `770a19d941b74cdff6febcbc4421420f400fa845b96323c18f2257df51ccf14c`。［实测／实装］ [配对作业](https://github.com/xuni7-ui/nana-core/actions/runs/47559654925/job/145797744867) · [联合报告](https://github.com/xuni7-ui/nana-core/actions/runs/47559654925/artifacts/15949691082) · [固定 Core 候选](https://github.com/xuni7-ui/nana-core/actions/runs/47558116023/artifacts/15948616635)
