# B 固定 Web 与两份独立安装 Core 联合验证

S1、S4、S7 Advanced 和 A–H 产品交接。[实测] B `50fb334b509472a44acfea23ec88a48343b029de` 的 101 个 Web 输入按原 Git blob 校验，Node 24.19.0/npm 11.9.0 执行锁定依赖安装、`tsc -b` 及 Vite 6.4.5 live 构建。Web 归档含 46 个文件，SHA-256 `4ef7f7f748c37cdd908cd0f57b104a27ed493404cb2803dfdcbb5c30e091858e`。

原 Core `58d422f93ba98250b22877744de05e81a2fd232c` 的 313 文件包，SHA-256 `fa4f9c5baa4532ee0c1fdd81b2c7c6347fa2effe26d0c8e16c8b1d5bfcaf294c`，经过摘要验证、正式解包器、离线安装和原预检。另一槽使用已独立安装的 `7131161e4d790565d4439d3a21e96476943beb84`，包 SHA-256 `b2a11f9e3336b7861bb812ccbaec0307953a3d41df24ab5d2ff776d18fe9bc8d`。实际 SQLite 3.53.1。浏览器连接的是运行于 `58d422f` 安装包的原 GatewayService/Supervisor，以及其按槽启动的原 Core 所有者。

四个 Chromium 场景使用固定 B 的 `Original host switches and rolls back one subject through exact release receipts`，分别启动独立的合成数据目录。浏览器记录并中断第一份已完成升级的 HTTP 响应。原操作实际成功，重载后通过原请求编号读回回执，整个过程只执行一次升级和一次回退。两份 Core 使用同一主体与谱系，本地笔记经切换、回退后仍可见，所有者 epoch 前进。记录所用项目为桌面及 360/390/412px 窄屏。各自主机账本独立核对 `MEMORY_NOTE`、`UPGRADE`、`ROLLBACK` 各一且均 `VERIFIED`。

B 原 DEV 启动夹具 Git blob 为 `d5af3429c704f6b62fe04e13564e35bf313e8b7c`。本地夹具调整原入口的路径解析及主槽定位，主槽和备槽都由安装元数据固定，B 测试未修改。每个视口独立数据、独立回环 TLS 端口，未对外开放。首次依赖或编译遇执行器内存终止；释放已中止的下载临时包，以文件内容校验保存旧隔离环境后重跑成功。首次浏览器运行遇 Chromium 崩溃，后续用同一主体导致起始槽偏移；隔离数据后复用端口又遇操作系统 `EADDRINUSE`，改为独立端口后四项通过。完整运行日志路径见 [回执](qualification.json)。

原生产 CURRENT `266272a`/`409`。本批为本机回环受控制品联合证据。真实模型调用 0，无真实账号、真机或生产验证。B 继续客户端软件与签发。
