# 群聊归因与关系作用域

[实测] S2/S3/S5/S6/S7 Advanced，基线 f91d9147。用现有 QQ 独立读回和原 Core 回环模型复现两处缺口。原 INTERPRET 没有发言、点名和引用的独立信息。补上信息后，又实证原群聊上下文把默认私聊联系人认作主要关系对象。

[实测] 使用原账号、绑定和群范围内的进程级代号。当前发言、同群近期引用和平台点名进入原 INTERPRET 与 RENDER。引用只匹配仍有原来源的近期输入，其他群的消息或已经撤回的消息保持未解析。待投递的群回复候选不进入群聊发言历史。模型请求和会话的持久记录中没有这些临时代号。没有追加平台读回或模型往返，没有真实外发。

[实测] 模型会话的关系投影在身份尚未确认的群中不采用默认私聊关系、私聊回忆及受众表达偏好。受控场景中，私聊仍可见既有主要联系人，群聊保持原主体身份和同一份性格倾向。原 C 对群陌生发言的熟悉度保持未知，原权限与投递验证沿用。

## 源码复用判断

- [文档] ConvoKit 的 Utterance 分开保存 speaker、conversation 和 reply_to。Conversation 检查引用和缺失节点。此处采用独立字段及缺证保留，沿原会话窗口使用。 [Utterance 源码](https://github.com/CornellNLP/ConvoKit/blob/91a1df0143668d8e0017f932f97ac878e53b91fa/convokit/model/utterance.py) · [Conversation 源码](https://github.com/CornellNLP/ConvoKit/blob/91a1df0143668d8e0017f932f97ac878e53b91fa/convokit/model/conversation.py)
- [文档] Graphiti EntityEdge 为关系边绑定 episodes、valid_at、invalid_at。Nana 已有按领域、来源、有效期、反例与修复投影的 relationship_influence，可继续作为同一人的事实依据。亲近、信任、照顾、互动尺度和修复各自保留证据。 [Graphiti 源码](https://github.com/getzep/graphiti/blob/343a7bb1fa950946a3c43ebbdf5bffeb00ff843e/graphiti_core/edges.py)
- [文档] Rasa Policy 从 tracker 判断下一步动作。这里继续把观察和语义假设交给 INTERPRET，选择和叙事处置由原 C 负责。候选措辞经原授权、回执与核验确定后果。 [Rasa 源码](https://github.com/RasaHQ/rasa/blob/c4069568b4fe2adb5d5a1e55d17ce8cb9dda27fc/rasa/core/policies/policy.py)
- [文档] Letta 0.10.0 的 Memory 以标签和长度预算编排 Block。Nana 已有完整请求预算与性格、关系、私念、可验证经历的投影。继续按当前会话有界选择、按用途隔离。 [Letta 源码](https://github.com/letta-ai/letta/blob/0.10.0/letta/schemas/memory.py)

本批只采用这些设计思路，没有引入外部依赖。后续用原身份映射、事件和来源加强话题恢复与关系重新判断。验收优先比较相同输入下不同已有经历和关系证据对原 C 选择的影响，再用未见场景和可独立确认的结果交给原 G。多人跨日语义、真实模型自然度、Token 实账、真实平台、真人和生产仍待。

[实测] 原群聊读回、平台运行、同主体侧车路径、私聊隔离、C 关系选择、交流策略和 HTTP 生成接续相关 129 项通过。两个新增反例保留原输出。 [归因基线](attribution-baseline.txt) · [关系基线](relationship-baseline.txt) · [定向回归](regression.txt)

[实测] 固定 a83b8035 便携 Core 共 313 文件，实际离线安装及预检通过。CPython 3.12.14、SQLite 3.53.1。两项群聊测试从安装模块通过。另复验原 C 的受控场景，主体愿望通过原关系判断改变重启后的选择，照顾倾向仍保留。当前只有 Core 便携制品新增，Web/APK 与独立 sidecar 未重建。 [构建](build.json) · [预检](preflight.json) · [安装群聊](installed.txt) · [原 C 关系选择](relational-c.txt)
