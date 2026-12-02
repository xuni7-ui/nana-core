# Core 接收 B 的模型预检和 Apple Web 材料

S1/C02、S5/C03、S7 与平台横轴 Advanced。Core 固定 `c56458737d3b87984c63c5beb1813b50d1804b6d`，按 B [PR #42](https://github.com/xuni7-ui/nana-core/pull/42) 的 `ed17dee9`、`bd529eeb` 承接服务端和受限 Web 解包改动。接收基线为 A `b06dc1d9`。客户端和产品交接由 B 维护，对照固定 B `e8c8c4aca24e122b09a711e461eb1b15e73f6708`。本批回退可使用 A 基线的匹配服务端，或在开发分支反向提交本批 Core 变更。冷布局如已启用，回退旧 Core 仍先遵循原归档版本门。

原 `GET providers/candidate-readiness` 仅对有相应配置许可的宿主管理员开放，以供应商、精确模型和当前配置修订验明原路由、限额和凭据可用性。返回 `network_calls=0` 和 `dispatch_happened=false`，用于本地预检。能力从同主体原 Core 的版本声明和运行代际取得，新网关配旧 Core 时不宣传旧进程没有的接口。原默认路由、现有 UNKNOWN 和账本预留保持各自语义。

原发布工具只接收根路径的 Web 应用清单，原 BFF 返回对应 MIME，并继续要求 `source=live`。从固定 B 源码提取真实清单及三个公开图标，经原摘要解包、固定 Core 网关验证四个资源逐字节一致。页面壳为受控夹具，完整 B Web 包仍独立核验。

66项源码相关通过，含原路由预算、实际本地 HTTP、认证、回执和发布提取。首测临时路径过长，48通过、18 setup 错误；更正路径后环境内存退出137；清理已验证可再生的本批测试与解包暂存、分组后通过。固定含 Vault、视频和 NanaLink 依赖的313文件 Core 包独立解包验摘要，复用现有离线解释器，8项通过；165个 Core 模块从包加载。已固定保留首次运行器缺 pytest 的记录，仅另加已有测试工具路径。

B 的苹果 [CI 46890583749](https://github.com/xuni7-ui/nana-core/actions/runs/46890583749) 在 `014fad2f` 完成 iPhone 模拟器、原 BFF 会话重开及重启回执，并生成未签设备归档。PR #42 固定 `e8c8c4ac` 的源码检查另通过 [CI 46931135001](https://github.com/xuni7-ui/nana-core/actions/runs/46931135001)。该两项各自对应其提交；新 Core 与完整 B Web/Android/iOS 的匹配联合验收、真实模型、真机、账号、跨日和生产签发仍待。现有生产选择沿用 `266272a/409`。
