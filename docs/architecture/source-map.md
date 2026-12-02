# 核心架构与源码地图

输入经接入层归一化后递交给现有 Runtime。SubjectLoop 在同一 ContinuityStore 中读写主体状态，原调度器负责时机，模型提供可选的认知候选。ActionKernel 使用现有权限、隐私及预算执行和核验。Nana Space 展示同一主体的投影，NanaLink 负责平台账号、事件与原回执。

| 域 | 主要实现 |
|---|---|
| S1 主体与身份 | [身份](../../src/nana_core/continuity/identity.py) · [Store](../../src/nana_core/continuity/store.py) |
| S2 记忆与经历 | [记忆](../../src/nana_core/continuity/memory.py) · [记录及来源](../../src/nana_core/continuity/records.py) |
| S3 动机、情感与关系 | [主体策略](../../src/nana_core/continuity/subject/policy.py) · [关系](../../src/nana_core/continuity/relationships.py) |
| S4 持续运行 | [Runtime](../../src/nana_core/presence/runtime.py) · [生活应用](../../src/nana_core/life/application.py) |
| S5 世界、感知与认知 | [世界循环](../../src/nana_core/continuity/world_loop/) · [上下文](../../src/nana_core/continuity/context.py) · [模型路由](../../src/nana_core/continuity/provider_routing.py) |
| S6 判断与规划 | [SubjectLoop](../../src/nana_core/continuity/subject/loop.py) · [规划](../../src/nana_core/continuity/open_agency/planning.py) |
| S7 行动与核验 | [ActionKernel](../../src/nana_core/actions.py) · [CapabilityPort](../../src/nana_core/ports.py) |
| S8 学习与跨域成长 | [学习](../../src/nana_core/continuity/open_agency/learning.py) · [原方法复验](../../src/nana_core/continuity/world_loop/learning.py) |
| S9 自扩展 | [扩展协调](../../src/nana_core/continuity/world_loop/extension.py) · [技能验证](../../src/nana_core/continuity/open_agency/skill_runner.py) |
| S10 谱系与深层演化 | [主体迁移](../../src/nana_core/continuity/portable.py) · [元学习](../../src/nana_core/continuity/open_life/meta_learning.py) |

入口代码包括 [Core CLI](../../src/nana_core/life/__main__.py)、[BFF](../../src/nana_core/life/live_api/)、[NanaLink SDK](../../src/nana_core/nanalink/sdk.py) 与 [Nana Space](../../apps/nana-space/README.md)。Core 关闭平台和模型后可独立运行。物理存储、部署状态及真实体验按交付验收。[冻结总纲](../../PROJECT_BRAIN/00_MASTER_FRAMEWORK.md) · [63 条标准](../../PROJECT_BRAIN/01_CAPABILITY_MATRIX.md) · [当前状态](../../PROJECT_BRAIN/09_STATE.md)

受控开发的准备契约位于 [integration](../../src/nana_core/integration/)，复用 Core 的权限机制。工程预检的旧模块导入仍可使用。

```sh
python3 -m tools.nana_quality.source_index --domain S8
python3 -m tools.nana_quality.source_index --module nana_core.continuity.open_agency.learning
```
