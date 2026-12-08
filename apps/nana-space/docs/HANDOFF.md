# Nana Space PR #42 · B 续办交接

- **换账号接续。** 从 `dev/b-pr42-space-handoff` 独立检出。固定产品源码为 `c2c372ed`。共同生活原网关回执保留在 `9e87ec50`，原 PR #42 的 `c4a88cac` 用于历史对照。 [固定产品源码](https://github.com/xuni7-ui/nana-core/tree/c2c372ede145e4039546cafffba971503d9a1547) · [原 PR](https://github.com/xuni7-ui/nana-core/pull/42)
- **可交付 Web。** 当前固定归档为 `c2c372ed` 配 Core `e47bab4b`。纳入口令登录辨错和高级预设目标隔离，继承原聊天修复。390px Chromium 通过原 HTTPS 网关核对解包后的入口与 LiveSpace 字节，切换预设后无旧目标、无隐式写入，原配置和合成凭据状态读回一致。从 Git 固定源码复建并核对摘要。 [固定复建及验收](../../../docs/nana_next_experience/evidence/space-web-c2c372ed/README.md) · [上一批归档](../../../docs/nana_next_experience/evidence/space-web-aa4e792e/README.md)

- **聊天中文输入源码增量。** 390px Chromium 合成事件复现了组合中触发表单提交和结束组合后收到带 IME 标记的 Enter，旧版清空未完成的草稿。现只允许通过发送按钮或非 IME 的 Ctrl/Cmd+Enter 提交。复验选中并替换原拼音段，前半句和焦点保持，明确发送后只有一条完整中文消息。复验入口为 `v3.spec.ts` 中的 `preserves the Chinese draft until an explicit send`。已纳入页首 Web，Android APK 沿用原候选，Android 系统输入法待真机核验。

- **模型向导地址纠错。** 在基线 `b573b262` 的 390px 浏览器中，提交带 `/chat/completions` 的 HTTPS 地址会锁定输入框，宿主写入为零。现用原校验在锁定前提示原因。原隔离 HTTPS 网关与受控手机桥验证通过：错误输入仍可编辑，零写入、零绑定。原地修正后只保存一次供应商、绑定一次合成凭据、检查一次受控目录、保存一次模型，并从原设置 API 读回模型。无外部模型调用，手机设备资格沿用原状态。

- **Web 会话到期后恢复未提交的模型草稿。** 基线 `41ea561d` 在原 HTTPS 网关返回 401 并重新登录后丢失未提交的模型名和地址。现仅在同一标签页内存保留，原宿主、主体、代际和隐私范围仍匹配且仍有配置授权时才恢复。390px 隔离浏览器实测独立会话看不到草稿，原标签页恢复时零写入，手动保存只产生原供应商与模型各一笔写入，旧默认路由保持，配置从原 API 读回。已提交步骤沿用原回执。TypeScript 检查通过。

- **已保存候选遇会话到期。** 在 `0ef19ca1` 的 390px Web 与原隔离 HTTPS 网关上，候选预检后到期，首次切换遇原 401，路由写入为零。原标签页重新登录仍在模型页，原已保存候选可重做预检，旧默认和 Core 所检模型保持。用户再次确认后只有一笔路由写入并读回原回执。随后一条合成聊天回执为 VERIFIED，点击「回复用模」显示新模型，受控环回也记录两阶段都用了新模型。测试时钟只用于推进真实网关会话到期。既有目录拒绝时旧模型可用的结果直接继承。

- **聊天草稿往返模型页与会话隔离。** 390px 浏览器经原隔离 HTTPS 网关，在同一 Web 会话从聊天切到模型再返回，草稿原样保留。缩至 390×480 后可继续编辑并发送，原网关接收一条、同编号回执 VERIFIED。基线 `773b77d0` 中，另一标签页退出并以同一主体重新登录时，旧页会悄悄接纳替换后的会话并显示原草稿。现识别原网关的会话凭据变化，清除旧页的草稿、待核验入口和队列，请用户重新登录。原页重登无旧草稿，无额外消息 POST。独立会话及同标签页登录另一个隔离主体也均无串稿。TypeScript 检查通过。采用受控环回回复，未验证真机系统键盘。

- **确认启用时的复查结果。** 基线 `bf621b92` 在候选已保存、首次预检通过后，如果确认时原候选预检接口返回额度耗尽，模型卡片清掉结果，只显示短提示。现于同一卡片显示候选已保存、宿主复查原因及本次未提交切换，并可重新预检。390px Chromium 配合隔离 BFF 替身通过完整路径：首次连接、选择 Anthropic 预设并保存，复查失败时零路由写入，旧默认仍在；恢复后显式确认只写一次，回到聊天后「回复用模」读取原格式消息回执中的新模型。TypeScript 检查通过。无真实模型调用，APK 与签发沿原交接。

- **流式回复抢回阅读位置。** 基线 `e014d298` 的 390×480 Chromium 在 31 轮历史中，从最新回复上滚 48 CSS 像素，接下来的两段回复把阅读位置累计拉回 135 像素。现只在用户停在底部时跟随更新，滚动限在消息区。复测位移为零，手动回到底部后后续分段与最终回复继续跟随，输入焦点和文字保留。同一隔离主体只收到一次消息 POST、一个原 VERIFIED 回执，Core 仅一条输入事件。用原 HTTPS 网关、合成历史与环回分段回复验证。Android 系统输入法和真机仍待验。 [前后回执](../../../docs/nana_next_experience/evidence/space-stream-scroll-20261207/receipt.json)

- **Web 合批候选。** 固定 Web `406af6e3`，沿用 Core/维护 `e47bab4b`。从归档经原 HTTPS 网关实际加载最新入口及 LiveSpace，合成消息取得原 VERIFIED 回执。沿用两项功能前后对照、原安装和回退证据。 [配套摘要、回执与复建步骤](../../../docs/nana_next_experience/evidence/space-web-406af6e3/README.md)

- **S8 成长页近期学习方法。** 基线 `0140ef3c` 的 390px Chromium 中，12 张技能卡会把学习记录推到「再看一些」之后。现将原 `views/growth` 授权投影中的方法记录放到成长页顶部，按 Core 原顺序展示，区分候选、测试通过与启用等状态，并沿用「查看来源」。当前范围空、投影过期、读取受限分别有提示。390px Chromium 以原 BFF 字段的本地合成响应验证记录排序、来源、过期隐藏、当前无学习记录和整个视图无数据，零写入。相邻技能状态检查与 TypeScript 通过。验收定位为 `v3.spec.ts` 的 `Growth brings current learning methods`，实际网关与设备沿用原资格。本次为源码增量，旧 Web 归档和 409 APK 沿用此前固定版本。

- **S2 从旧搜索结果更正备注。** 基线 `a307c958` 在 390px Chromium 中已收到原格式 VERIFIED 回执、原记忆视图也已读回更正，但页面仍被旧搜索快照占用。更正经原回执确认后清掉旧搜索及详情，回到最近记忆。卡片使用原 `assessment=CURRENT` 和用户备注标志显示「当前备注」，来源仍从同一可见记录读取。隔离浏览器配合本地合成 BFF 响应验证旧卡消失、当前来源可见、越范围正文与详情不显示，只有用户发起的一次读取搜索与一次更正提交。原备注保存、UNKNOWN 核验和 TypeScript 检查通过。复验定位为 `v3.spec.ts` 的 `Memory correction from older search`。本次为 Web 源码候选，真实网关合批与真机仍待验。

- **S2/S8 配套 Web 候选。** 固定 Web `d8b75e63` 配原 `e47bab4b` Core/维护。一次离线锁定构建，原 HTTPS 网关在 390px Chromium 提供同源归档入口。成长页显示原 Inspector 带来源的待验证方法。旧备注超出最近 32 条，沿原搜索更正一次取得 VERIFIED，刷新显示当前备注和新来源，仍为同一主体。正式宿主、Android 409 及签发沿原资格。 [归档摘要、回执与复验入口](../../../docs/nana_next_experience/evidence/space-web-d8b75e63/README.md)

- **聊天模型拒绝后的直达入口。** 基线 `d1664baa` 的 390px Chromium 中，bootstrap 仍显示本地检查通过，发送却收到同一请求未派发的 `CAPABILITY_ROUTE_UNAVAILABLE`。原草稿已恢复，聊天提示条缺少模型设置入口。现沿同一未派发回执显示「上次发送未提交」和原原因，一步打开原模型页，当前探针有明确异常时优先显示当前原因。隔离 BFF 合成响应实测返回原会话保留未提交回执和原草稿，导航期间零配置写入、零重发。用户再次点击后同一会话只新增一次提交并收到回复。TypeScript 通过。复验取 `v3.spec.ts` 中 `a rejected model route` 的 390px 用例，实际 Provider 与真机待验。

- **「回复用模」标明用量与费用缺证据。** 基线 `17735244` 在 390px Chromium 中能显示回执的返回模型，但提示未交代按条计量。现沿用原提示，明确本条实际用量和费用未知。隔离 BFF 响应分别给出已保存的默认、Core 检查的备用及回执的返回模型，三者不同。模型页继续显示原预算占用，聊天只读返回模型和未知提示。单条发送且查看提示无需新增请求。定向用例为 `v3.spec.ts` 的 `Reply model notice distinguishes`，TypeScript 通过。真实账单与真机仍待验。

- **聊天模型回执配套候选。** 固定 Web `a64543d3` 配原 `e47bab4b` Core/维护。一次离线锁定构建，原 HTTPS BFF 提供同源归档。390px Chromium 在实际受控路由停用下取得原 REJECTED 未派发回执，从设置回到同一草稿后手动发送只派发一次。原 VERIFIED 回执显示实际返回模型，单条用量与费用未知。沿用原 S2/S8 和 Android 证据。 [归档摘要、回执与复验入口](../../../docs/nana_next_experience/evidence/space-web-a64543d3/README.md)

- **从模型页返回时清理遮挡聊天的提示。** Android `MainActivity` 已转交 WebView 历史，侧栏打开时优先收起侧栏。本次只核对桥源码，未运行 JVM、模拟器或真机。基线 `7ad6ec51` 的 390×480 Chromium 在本地整理模型草稿后用真实浏览器历史返回，原会话草稿保留，但旧提示拦截输入框中心的点击。历史换页现与应用内导航一样清理旧提示。定向复测能立即编辑原草稿，消息、配置和登录写入均为零。复验用 `v3.spec.ts` 中的 `Mobile history Back keeps`，TypeScript 通过。Android 系统返回键、手势及输入法仍待获准设备验收。

- **共同生活卡片显示原接收条件。** 基线 `f31974a6` 将原 `DENY_PRIVACY` 写成「留待适合的窗口」。原候选卡现用现有接收评估说明投递范围受限、接收条件满足或待核实，继续标记「尚未送达」。390px Chromium 以原只读 BFF 形状复现并验证 `DENY_PRIVACY` 到 `ELIGIBLE` 后仍是候选，范围变化、投影为空时原卡片消失，零写入。复验取 `v3.spec.ts` 的 `Shared-life mobile card explains`。TypeScript 通过，本轮证据为隔离浏览器与合成响应。

- **共同生活接收条件的原网关联调。** 固定 Web `58fd2148` 配原 `e47bab4b`。沿原 `test_real_owned_outcome_original_c_candidate_projection_and_withdrawal` 的 OwnedApplication 本地文档场景形成一个 PROJECT 分享候选。由隔离夹具在候选形成后调用原 `presence("AVAILABLE", privacy_classes=("PUBLIC",))`，保持同一候选与来源，原 Core 改报 `DENY_PRIVACY`、`delivery=NONE`。原 HTTPS BFF 的只读 `GET /life/shares` 将该结果交给 390px Web，页面显示范围受限与尚未送达，PUBLIC-only 读不到该候选。登录后浏览器零写入，候选、行动、授权、队列和认知请求记录计数一致，零外联和模型调用。仅构建选定 Web 源码作本地验证。该源码继承 `f31974a6`，其返回键路径仍按原浏览器证据和设备待验边界。 [本次脱敏回执](../../../docs/nana_next_experience/evidence/space-share-reception/verification.json)

## 已有实测与包资格

- 已有隔离 390px Chromium 经固定原 HTTPS 网关覆盖模型保存与实际路由、断线后依原编号核验、首登后单次合成发送、发送前确认停机时零消息提交和草稿保留，以及短视口登录可触达。S7 回执状态和本机备份详情复用原网关。Android 通知桥和撤回路径继承离线编译、包内及 JVM 证据，实际系统通知仍待设备确认。
- Android 开发候选 `nana-space-e47bab4b-dev-unsigned.apk` 与联合验收 `8d5bb9fb` 的 Web 同源。应用标识 `life.nana.space.dev`，版本 `409 / 4.0.9-next-debug`，SHA-256 `87bd1d35705ad425a89f69c0850e9f6ca82c473ebdcfb57a0884afb6730865b2`。原 `aa79e29` 包继续保留，两包非 Web 内容逐字节一致。安装与原签名升级待验。 [包内核对与复建](../../../docs/nana_next_experience/evidence/space-android-e47bab4b/README.md)
- Apple 复用原 Safari 安装入口、iOS/iPadOS 源码和既有 CI 模拟器证据。设备归档仍需原签名及真机资格。 [原 Apple 模拟器验证](https://github.com/xuni7-ui/nana-core/actions/runs/46809147465)

## 恢复开发

按页首固定源码和相应证据入口续办。Android 409 的 `e47bab4b` 配套包是未签名候选，沿用上节包内证据与复建入口。仓库另有已经验签的历史 `3255024` 调试包，其证书与更早测试包不同。获得原 `.dev` 签名使用资格与获准真机后，先比对设备上现有包名、签名指纹和版本码，再在保留现有数据的条件下验原地升级、安装运行和系统返回。iPhone/iPad 仍需对应的原签发与设备资格。 [历史包与验签边界](../../../docs/nana_next_experience/evidence/android-3255024-20261125/README.md)

独立维护的正式宿主、可信私网入口与操作者 mTLS 资格沿 B 当前维护交接。 [独立维护现场入口](https://github.com/xuni7-ui/nana-core/blob/dev/b-pr45-maintenance-handoff/packaging/portable/maintenance/HOST_REHEARSAL.md)

---

# 历史交接：真实开发 Core 接入

当前分支 `dev/nana-space-core-integration-v1-codex`，基线主线87f73d2与前端b403f60。已实现宿主网关、Core view/Inspector 投影、PROJECT 对话与不重发的 UNKNOWN 核验，具体操作和资格见 [LIVE_INTEGRATION](LIVE_INTEGRATION.md) 与 [STATUS](STATUS.md)。旧 V1 分支完整保留；以下为其交接历史。

# Nana Space V1 — 独立前端交接

当前：原续作计划中的前端修复和模拟验收已完成，80 项浏览器检查与 12 项单元测试通过。下一阶段若接真实 Core，应先读 STATUS.md 与 CORE_INTEGRATION.md；下方 WIP 是历史检查点。

## 获取源码

仓库：`https://github.com/xuni7-ui/nana-core`，分支：`dev/nana-space-v1-codex`。
前端位于 `apps/nana-space/`。请从远端检出此分支，不依赖原会话的 `/workspace` 路径。

```bash
git clone --branch dev/nana-space-v1-codex --single-branch https://github.com/xuni7-ui/nana-core.git
cd nana-core/apps/nana-space
npm ci
npm run dev
```

## 开发边界

本分支源于 `e1679b2010c2d49148c9b99b096b9947dfdba8ff`；不自动合并继续前进的 Precision 主线。
Nana Space 是 Surface / 三横轴的 Advanced 前端工作，不改变 Foundation 资格。
仅提交 `apps/nana-space/`。按用户最新要求，不占用 PROJECT_BRAIN 状态、任务、决策或变更账本；本目录的文档和 Git 记录承担前端交接记录。
Core、生产、私有数据库、真实社交/设备、模型凭据与付费调用均不在本交接范围。
One Subject / One authoritative Store / One SubjectLoop / One active lineage 不变。

## 初始交接检查点（历史 WIP，b4cda18）

十页、Demo 数据层、静态角色、Inspector V1 白名单导入、planned gateway 已实施。
之前实际检查：build PASS；指定 adapters 单元测试 12 PASS；五视口十页路由无横向溢出；desktop 交互 6/9 PASS。
这是中途检查点，不是最终完成或真实 Core 连接。最终状态以同目录 STATUS.md 和后续提交为准。
当时已知缺陷：导入吞错假成功、附件 URL 清理、输入 12000 与 adapter 8000 限制不同、搜索初始焦点、quiet 偏好未实际影响提示、npm test 误收 Playwright；流式测试定位重复。这些是初始检查点的历史缺陷，后续修复及最终验收见 STATUS.md。

## 原续作计划与验收依据

1. Inspector 拒绝无效快照时保留原快照、明确显示错误，不产生成功提示。
2. 修复附件 URL 创建释放，添加/移除/发送/卸载均正确；统一 8000 字并保留失败消息，UNKNOWN 不盲目重试。
3. 修复搜索焦点、Tab/ESC 与焦点恢复；quiet 实际控制非必要提示，首页分享/通知/时间统一依赖场景投影。
4. 认真检查手机触摸区域、横屏聊天、浅色主题、减少动画与 120% 缩放。
5. 分离 Vitest 和 Playwright，修复测试定位，补多附件/长消息/重试/UNKNOWN/场景取消/无效快照/身份检查。
6. 构建、单元与五视口浏览器验收；审查截图。模拟视口不能替代 Android 实机资格。
7. 更新 README、接入/资源/状态文档，按前端白名单扫描与指纹后提交、非强制推送本分支。

## 本次收尾改动

- 修复导入错误传播、同身份检查与清除后的迟到导入；拒绝导入不会替换旧快照。
- 附件 object URL 独立管理，StrictMode updater 无资源创建副作用；输入统一 8000 字；发送互斥、错误保留、UNKNOWN 不重试。
- 搜索与导航使用有标签原生 dialog、焦点锁定/恢复；文件选择器可键盘操作；跳转主内容不破坏 hash 路由。
- 安静偏好减少非必要提示与红点；分享卡/通知来自同一场景，quiet 不填造消息；日记和聊天日期对齐快照。
- 手机触摸区域、横屏/安全区和缩放、浅色标题对比度修复；按页面懒加载。局域网 HTTP 环境可能缺少 crypto.randomUUID，Demo 消息使用局部递增 ID 回退（不用于主体、认证或授权）。
- Vitest 与 Playwright 分离，浏览器测试使用生产构建；支持系统或 Playwright Chromium。
- 前端 source manifest 和 verify-source.py 可用于验证获取文件，不能证明运行态或主体资格。

## 正式接入限制

已有 Frontend/Provider/Perception 是 Python 应用契约，不是浏览器 HTTP API。
Inspector JSON 导入是本地静态快照，不是实时连接；不与 Demo 混合。
真实 Gateway/认证/聊天流/设备控制/Live2D/生产部署继续标记未接入。参见 CORE_INTEGRATION.md。

## 变更记录

- 初始开发检查点：收录已保存的全部前端源码与资源，使不同会话可以通过独立分支交接；未修改 Core 或共享主线状态。验证按上述实测范围记录，不将失败测试写成通过。
