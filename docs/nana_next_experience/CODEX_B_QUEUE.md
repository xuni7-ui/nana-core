# Codex B 工程队列

工作线 `NANA_ENGINEERING_PLATFORM_AND_EFFICIENCY`，继承原 `UNIVERSAL_EXPERIENCE_AND_TECH_TRANSFER` 的工程成果，服务A唯一总任务 `NEXT_EXPERIENCE_AND_TEN_DOMAIN_REFINEMENT`。事实入口仍为 `PROJECT_BRAIN/09_STATE.md`，不另建项目或主体权威。

## 当前 A → B 交接（2026-11-30）

B 接手 Nana Space 软件精修，包括 Web、Android 和使用体验。A 继续 Core，向 B 提供服务端契约、已验证制品、版本对应及资格记录。本交接按以下固定源码与制品核对，B 的工作树和候选分支由 B 管理。

- **客户端基线**为 `3255024`。原 Web 和签名 Android `.dev` 可从固定交付提交 `dc3806ec` 取得。安装 ID 为 `life.nana.space.dev`，历史调试包与此包证书不同，更新前按原签名记录核对。正式交付选择为 Core `266272a` 与 Android `409`。 [固定制品](https://github.com/xuni7-ui/nana-core/tree/dc3806ecfe581695f3d855ecc33f8364bce08448/deliveries/nana-space-next/server-3255024-candidate) · [签名记录](evidence/android-3255024-20261125/README.md)
- **服务端兼容基线**为 `b6f82f86` 联合候选，复用固定客户端，两槽离线安装、原网关本地 HTTP、侧车和停机回退有实测。后继 `1123fc51` 另有 Core 单独安装记录，包含跨午夜回忆。真实手机、真实 Provider、平台和生产仍待验收。 [联合安装回执](evidence/integrated-b6f82f86-20261130/README.md) · [Core 后继回执](evidence/unanswered-date-scope-20261130/README.md)
- **连续消息契约**由原网关和 Core 管理。能力开关是 `conversation_continuation`。子请求沿已认证的原会话提交 `continuation_of`，原请求收到 `DEFERRED_TO_CONTINUATION` 时文本为 `null`，最终回复以 `respond_to_memory_ids` 标明实际覆盖的输入。客户端按已验证回执呈现。查询或原样复交同一请求时沿用该请求键。 [请求字段](../../src/nana_core/life/live_api/contracts.py) · [原行为验证](../../tests/first_life_android_v2/test_http_continuation.py)

- **2026-12-01 服务端接续**。固定 Core `bb1f8e63` 已独立离线安装。原网关和发布槽 owner 通过 12 项合成跨端、连续消息、反馈、隐私撤回复验。客户端兼容入口按上述连续消息契约。此版供 B 用作后端验证基线，现有客户端制品继续按原资格使用。 [构建与摘要](evidence/learning-job-reuse-privacy-20261201/README.md) · [网关证据](evidence/installed-gateway-continuity-20261201/README.md)

- **2026-12-02 服务端接收**。固定 A `c5645873` 接入 PR #42 的只读精确预检和原 Web 清单。启用取自同主体实际 Core 能力，模型未预留或派发。B `e8c8c4ac` 的清单和三个图标在固定 A 包实读，客户端仍沿 B 工作线完成合包。苹果模拟器采用 B `014fad2f` 的 CI 回执，设备签名与匹配联合验收保留。 [服务端与版本证据](evidence/core-b-product-contract-20261202/README.md)

- **2026-12-03 服务端候选**。固定 Core `b7ad8782` 双构建并独立离线安装。原 Core、原网关和本地 HTTP 沉默回执随包装载验证。正式客户端仍沿 B 原候选。已核对 B 联合分支 `cd0e7a59` 继承 A `c2679dcc`，该联合提交的推送与 PR CI 暂无回执。完整匹配、真机和生产仍待。 [Core 证据](evidence/portable-install-retry-20261203/README.md)

- **2026-12-03 两槽验证交接**。固定 B `50fb334b` Web 及 A `58d422f`/`7131161e` 独立安装 Core。原宿主管理 HTTP 经过同一主体的升级、丢响应后精确核验和回退，Chromium 桌面及三窄屏通过。Core、Web及对应摘要、失败边界与复核路径见回执。客户端自行继续原真机、签名和发行资格。 [证据](evidence/b-web-two-installed-core-20261203/README.md)

- **2026-12-03 成长修复 Core 后继**。固定 Core `68027084` 独立验证安装及包内三项。复用 B `50fb334b` Web，桌面 Chromium 验证两槽、笔记和无模型话题边界。可按固定 SHA 在原候选上作联调，分设备和签发继续。 [制品摘要及回执](evidence/installed-private-method-revalidation-20261203/README.md)

- **2026-12-05 Core 候选交接**。固定 A `ccdd822c` 纳入原 NanaLink Core 消费者与离线依赖，双构建、预检和 10 项包内通过。现有 v2 契约及 Web 源在 `11c02dbe` 至该版本逐字无差异，原 105 单测与 168 浏览器结果按这一范围继承。当前正式指针、客户端工作归属及真机资格继续分别记录。 [Core 制品和验证](evidence/portable-ccdd822c-20261205/README.md)

- **同日固定后继**。A `2210c33e` 的 Web 与 v2 契约无变化，可复用原固定客户端。新 Core 的定向 80 项和实装 10 项回执已到。 [匹配 Core 制品](evidence/qualified-note-profile-review-20261205/README.md)

- **同日固定 Web 配对**。独立取回并安装 Core `6115dd20`/`6221452c`，复用 B `474990d2` 的固定 Web 源。桌面/390px 的两槽升级回退和聊天回执共四项，实际回环 TLS 首屏12次均通过。配对证据中有原包摘要与 Web 文件清单，Native 真机与签名资格分列。 [配对证据](evidence/fixed-web-core-pair-20261205/README.md)

- **同日 Core 便携后继**。A `32b7cc53` 双构建一致、全新离线安装、包内 11 项及 B `474990d2` Web 的四项配对与12次首屏通过。相对 `6115dd20`，BFF、Web、Android 和 v2 契约源码无差额。B 的 `2c041150` 维持其原配套制品与签发资格。 [便携后继](https://github.com/xuni7-ui/nana-core/actions/runs/47558116023/artifacts/15948616635) · [同源配对](https://github.com/xuni7-ui/nana-core/actions/runs/47559654925/artifacts/15949691082)

- **2026-12-06 Core 复盘学习后继**。固定 `4269ef86` 双构建、离线安装、包内12项通过，包含同一主体重启后的独立方法迁移。源码另验证已排期复盘在课程撤回后仍完成。相对已配对 `32b7cc53`，BFF、Web、Android 和 v2 契约无源码差额。客户端制品和签发继续按 B 原证据。 [固定候选](https://github.com/xuni7-ui/nana-core/actions/runs/47590609820/artifacts/15962193910)

## 历史工程记录

- **已完成并继承**：A的通用客户端文案与有界原生模型目录读取；PR11/12/13仓库焕新；原连续输入、凭据/Vault、预算、UNKNOWN与路由。不重复治理或另做同类实现。
- **已测试候选**：在A `45e7432` 上整合B的显式目录续页、供应商实际协议继承、简易/高级预设。保留A每次读取8页/256KiB/10秒窗口、256可见ID和当前中性文案；追加经过验证的续页cursor与客户端状态。38客户端/56四视口/44本地认证HTTP及Web构建通过，形成单一候选。
- **历史待集成（A已于revision240吸收）**：[PR14](https://github.com/xuni7-ui/nana-core/pull/14)为整合候选；[PR16](https://github.com/xuni7-ui/nana-core/pull/16)的预设功能纳入该候选，原分支保留，验证已完成，停止独立PR推进并关闭其PR；功能和原分支保留。B只修改自己的候选，不向A主分支合并未确认业务。
- **已关闭/被取代**：[PR15](https://github.com/xuni7-ui/nana-core/pull/15)的窄图展开候选经查询感知对照被否定；原API组合已足够，分支/反例保留，不重跑88key实验或增加图服务。A后续已覆盖的目录和文案实现直接继承。
- **外部资格差额**：真实Provider/账单、Java/手机、实际账号、生产与最终匹配发行分列；不冒充通过，不影响独立工程开发。已定位artifact403无新路线不重试；APK在匹配发行阶段才统一构建。
- **研究候选/下一项**：目录等待提示已纳入PR14；[PR17](https://github.com/xuni7-ui/nana-core/pull/17)为独立draft解析复用候选，18行生产差额，保留文件信任/实际读取/CAS与动态凭据。每侧240次合成投影64/256中位4.619→0.732ms，四份大配置Python跟踪保留约2.34MB；冷miss无收益且两次P95退化，不称Token/聊天优化，A按工作负载评估。89相关通过/环境缺PIL2失败→按仓库版本补齐后原媒体3路径通过。下一优先核对普通Web模型配置的连接测试/凭据入口真实差额，不增加悬空性能方案。涉及C/记忆语义/学习评价的改变只交A评估，不直接接入。

恢复先核对最新远端HEAD、A/B交接和PR结果。当前只操作B工作树；不覆盖A未提交工作，不reset/rebase/force。验证分级，提交后记录实际收益、验证范围、是否集成、剩余差额和下一项，不以测试/文档数量作为成果。

## A集成回执（北京时间2026-11-16）

PR14固定d409随A双亲提交吸收：预设/目录合并/等待消费者已入主线，A较新echo/错误码/身份权限预算保留；原B同类after_id/Java由A已有后继替代。31目录/79认证BFF/99单测/28四视口通过，仅受控，非手机/真实Provider/生产。当前事实以A09/ACTIVE为准；B原分支和历史资格不改。PR17待A按独立冷热/内存及信任边界评估；两仓视觉研究归B，A不抢占其不可见WIP。

[2026-11-16 CST A集成] PR17固定30459已采用：原ProviderConfigService/Life状态投影接通，166相关及固定5d同输入对照见provider-parse-integration-20261115。冷热/内存限制保留，无B未提交状态推断；PR14/17已有主线消费者，不重复开发。

平台能力文案候选：A d5c0a42，按原NanaLink状态提供中性中文及授权/缺失原因；2单元、构建及桌面/390模拟手机通过；首测夹具漏字段后修正。未部署、未真机或真实平台验证。

[2026-11-17 CST A集成] PR24固定8e3198e采用到原平台产品消费者；A合并后unit2/TS-Vite/桌面390浏览器2通过，Core权限不变。B原视觉22仍draft，按实际契约/效果继续，不重复本产品工作。

简易模型配置新增主动目录连接检查候选：复用原授权接口、复核配置和身份、尊重冷却；24单元、构建及两视口受控通过。真实Provider/手机/费用及无密钥自托管仍未资格。

PR26补充：简易和高级模型目录共享当前页面会话中的服务端冷却提示；双向切换不提前发出被限流请求，不自动重试。桌面及390px浏览器受控夹具覆盖双向切换和现有目录流程；服务端全局限流及其他设备并发仍由原接口执行，真实Provider和真机未验证。

PR26补充在途互斥：高级目录请求未返回时简易入口禁用，反向由原写入busy保护；使用请求身份避免旧响应清理新请求状态。桌面/390px受控浏览器覆盖双向冷却、延迟响应和现有简易流程，TS/Vite构建通过；不改变BFF限流或模型配置权威。

2026-11-22 A→B。PR26 已合入。原 `GET providers/models` 非 2xx 对已受权目录读失败及目录429现在可带可选整数 `retry_after_ms`（0–10000）。缺省按旧错误码且无需推测。B可在同一在途检查、原请求身份与配置新鲜性下，将它纳入两个界面共享的原冷却。安卓如需消费复用同一语义。无自动重试。后端实际认证HTTP覆盖56项。

2026-11-23 CST A集成。原目录错误字段消费已接入两个现有界面及Android错误桥源码。原模型切换保留当前能力路由限制与备用。104单测、4个390合成浏览器项和构建通过，Java/APK/真机需后续匹配资格。见 docs/nana_next_experience/evidence/model-route-policy-and-catalog-cooldown-20261123/README.md。

2026-11-23 B通用产品候选：基线6a483b3；现役LiveSpace及LifeViews将默认女性代词与固定角色房间文案改为中性表达，保留真实来源、主体判断与授权行为。TS/Vite构建及桌面、390px浏览器4项通过；不含演示模式全面去私人化、可配置品牌、真实手机或部署资格。

PR28补充：现役新窗口默认中性图标，已有本地头像偏好按原值恢复，设置在房间/聊天/侧栏/登录一致生效；桌面与390px受控浏览器8项及构建通过。旧头像仍可启用，用户上传并持久配置形象尚未实现。

PR28补充当前设备窗口名称设置：本地保存、空值回退、界面和浏览器标题同步，不修改主体身份或服务器；受控桌面/390px浏览器10项及构建通过。并非部署级共享品牌或安装包名称配置。

PR28窗口名称兼容：独立本地展示键避免旧客户端重写既有偏好时丢失名称；存储不可用显示仅本页有效。模拟旧偏好重写和存储异常，桌面/390px受控浏览器12项与构建通过；不代表跨设备或部署级品牌。

## 2026-11-24 A 接管回执

#28/#30现役消费者已合，#31平台范围交接已合；B与NanaLink固定专项收口，后续集成维护归A。#22保留经测试的可选视觉机制，已采用的时轴不重复移植；#29保留原实验及端口复用反例。实际接入条件和验收见 [专项接收证据](evidence/scoped-handoff-integration-20261124/README.md)。
