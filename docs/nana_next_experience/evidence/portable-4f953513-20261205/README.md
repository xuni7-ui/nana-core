# 固定 4f953513 的便携安装与检索复验

S1/S2/S4/S7/S8 Advanced，交付匹配。固定源码 `4f9535138562178e63434ee02283f394871302d9`，此前业务同源定向 `ea51514e` 82 项通过。Cloud 原工作树两份遗留文件与 GitHub 接收的 `8fbdc80f` 逐字一致，已保留副本并快进。生产交付指针仍为 Core `266272a` / Android `409`。 [源码验证](https://github.com/xuni7-ui/nana-core/actions/runs/47497092021)

[实测] `47510669890` 双构建相同，313 文件，三项功能 `HOST_VAULT`、`NANALINK`、`PUBLIC_VIDEO_FRAMES`。新目录离线安装、空运行目录 CLI 预检、独立安装 import 路径检查及仍适用的 10 项包内检查通过。候选 ZIP 经连接器下载，由 Cloud 执行器复算外层 SHA-256 `1110f8d15a964d27d76919965c0787eb9d3fb4fe0e962ae77bcb3769784cf2aa`。内部 tar SHA-256 `56e727308c594c39777d4c8ec2f806078063c9662e261b7d18547ed4efabecf1`，与包内及两次构建一致。测试报告 ZIP 实复算 `aa937f8c13a662c0e9b704aef5d58ba70780e36d5bc668bd7c6db29ae2d71972`，JUnit 10 项无失败或跳过。 [安装 CI](https://github.com/xuni7-ui/nana-core/actions/runs/47510669890) [固定候选](https://github.com/xuni7-ui/nana-core/actions/runs/47510669890/artifacts/15928438401) [安装报告](https://github.com/xuni7-ui/nana-core/actions/runs/47510669890/artifacts/15929056641)

[实测] 本地以原解包器独立解包及全清单校验。通过与固定 Git tree 比对验证检索模块来源，并与已有全功能离线环境比对依赖锁后复用该环境的依赖。将本仓库仅作为测试夹具，两次受控检索用例均通过，143 个加载的 Core 模块全部属于实际解包路径，SQLite 3.53.1。稳定快照和维护间新增笔记各一项。第一次本地测试引导的路径拼接 TypeError 发生在测试开始前，修正后通过。旧的五个 A 归档按原封签复制到磁盘，保留原入口和内容，释放 tmpfs。 [验证指纹](logs.sha256)

[实测] 该批真实 Provider 调用为零，真实 QQ/B站账号、真机、自然度、跨日及生产资格独立待完成。未产生新 B 客户端源码变化。本地原始日志、复算及全归档存于 `/workspace/nana-matched-install.rSdIMJ` 和下载记录。

## 原维护中途退出与撤回 revision478

[实测] 固定同一解包 Core 启动受控合成主体，在原 Runtime 到期维护调用中，文本复验和快照记录已提交，词形复验还未开始。对子测试进程自身施加实际 SIGKILL（137），同一持久 Store 当时仅一条文本成功。新进程以原租约恢复，epoch 2→3，后续到期补出一次词形成功，文本无重复、总课程仍为 2，Provider 调用 0。

[实测] 再开同一主体为 epoch 4。撤回已用于复验的词形笔记后，两条依赖旧快照的成功证据均退役，两门来自训练来源的原资格保留。正常维护重新独立核对仍可用的文本笔记，活跃成功记录为 1，精确关联原文本课程与未撤回笔记。使用实际解包路径；到期时钟受控，不作为跨日自然体验。原隔离试验及逐相回执保留在本地候选目录。 [对照指纹](interrupted-review.sha256)
